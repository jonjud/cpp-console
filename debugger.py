"""Small, asynchronous GDB/MI process wrapper for C++ Console."""

import json
import os
import re
import subprocess
import threading


def parse_mi_state(line):
    """Return a normalized debugger state for a GDB/MI async record."""
    line = line.strip()
    if line.startswith("*running"):
        return "Running"
    if line.startswith("*stopped"):
        reason = re.search(r'reason="([^"]+)"', line)
        value = reason.group(1) if reason else ""
        if value.startswith("exited"):
            return "Exited"
        return "Paused"
    if line.startswith("=thread-group-exited"):
        return "Exited"
    return None


def parse_mi_breakpoint(line):
    """Return the GDB breakpoint number from a successful MI insertion record."""
    match = re.search(r'\\bbkpt=\\{[^}]*\\bnumber="([^"]+)"', line)
    return match.group(1) if match else None


def decode_mi_stream(line):
    """Decode a GDB/MI console or inferior stream record."""
    match = re.match(r'^[~@&]"(.*)"$', line.strip())
    if not match:
        return None
    encoded = '"' + match.group(1) + '"'
    try:
        return json.loads(encoded)
    except (ValueError, json.JSONDecodeError):
        return match.group(1)


class GDBSession:
    """Own one GDB process and translate MI output into queue events."""

    def __init__(self, debugger_path, executable, cwd, env, events):
        self.debugger_path = debugger_path
        self.executable = executable
        self.cwd = cwd
        self.env = env
        self.events = events
        self.process = None
        self._write_lock = threading.Lock()
        self._reader = None
        self._stopping = False

    def _emit(self, kind, value):
        self.events.put((kind, value))

    def _write(self, command):
        process = self.process
        if not process or process.poll() is not None or not process.stdin:
            return False
        with self._write_lock:
            try:
                process.stdin.write(command + "\n")
                process.stdin.flush()
                return True
            except (BrokenPipeError, OSError):
                return False

    def start(self):
        if self._stopping:
            self._emit("debugger_exited", None)
            return
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.process = subprocess.Popen(
            [self.debugger_path, "--interpreter=mi2", "--quiet", self.executable],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=self.cwd,
            env=self.env,
            creationflags=flags,
        )
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()
        self._write("-gdb-set mi-async on")
        self._write("-exec-run")

    def _read_output(self):
        process = self.process
        try:
            for raw_line in process.stdout:
                line = raw_line.rstrip("\r\n")
                state = parse_mi_state(line)
                stream = decode_mi_stream(line)
                if stream is not None:
                    if stream:
                        self._emit("debug_output", stream)
                elif state:
                    if state == "Exited":
                        if not self._stopping:
                            self._write("-gdb-exit")
                    else:
                        self._emit("debug_state", state)
                elif line.startswith("^error"):
                    self._emit("debug_output", line + "\n")
                    if not self._stopping:
                        self._emit("debug_state", "Error")
                        self._write("-gdb-exit")
                elif line and not line.startswith("(gdb)"):
                    self._emit("debug_output", line + "\n")
        except (OSError, ValueError) as error:
            self._emit("debug_output", f"\n[Debugger I/O error] {error}\n")
        finally:
            try:
                process.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=1.0)
            self._emit("debugger_exited", None)

    def send_command(self, command):
        """Send a GDB/MI command and return whether it was written."""
        return self._write(command)

    def insert_breakpoint(self, source_path, line):
        """Insert a source breakpoint; GDB returns its breakpoint number."""
        if int(line) < 1:
            raise ValueError("Breakpoint line must be a positive integer.")
        location = f"{os.path.abspath(source_path)}:{int(line)}"
        return self._write("-break-insert " + json.dumps(location))

    def delete_breakpoint(self, breakpoint_number):
        """Delete a GDB breakpoint by its confirmed numeric identifier."""
        number = str(breakpoint_number)
        if not number.isdigit():
            raise ValueError("Breakpoint number must be numeric.")
        return self._write(f"-break-delete {number}")

    def step_into(self):
        return self._write("-exec-step")

    def step_over(self):
        return self._write("-exec-next")

    def step_out(self):
        return self._write("-exec-finish")

    def continue_execution(self):
        return self._write("-exec-continue")

    def interrupt(self):
        return self._write("-exec-interrupt")

    def stop(self, wait=True):
        self._stopping = True
        process = self.process
        if not process or process.poll() is not None:
            return
        # Abort the inferior before exiting GDB so the debuggee is not orphaned.
        self._write("-exec-abort")
        self._write("-gdb-exit")
        if not wait:
            return
        try:
            process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1.0)
