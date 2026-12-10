"""Small, asynchronous GDB/MI process wrapper for C++ Console."""

import json
import os
import re
import subprocess
import threading


def interrupt_decision(state, pending=False):
    """Return whether an interrupt should be sent now, queued, or ignored."""
    if pending:
        return "pending"
    if state == "Starting":
        return "queue"
    if state == "Running":
        return "send"
    return "unavailable"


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
    match = re.search(r'\bbkpt=\{[^}]*\bnumber="([^"]+)"', line)
    return match.group(1) if match else None


def parse_mi_result(line):
    """Parse a tokenized GDB/MI command result record."""
    match = re.match(r"^(\d+)\^(done|error|running)(?:,(.*))?$", line.strip())
    if not match:
        return None
    payload = match.group(3) or ""
    breakpoint = parse_mi_breakpoint("^done," + payload) if match.group(2) == "done" else None
    return {"token": int(match.group(1)), "result": match.group(2),
            "breakpoint_number": breakpoint, "payload": payload}


def parse_mi_stop_location(line):
    """Extract the source file and line from a GDB/MI *stopped frame."""
    if not line.startswith("*stopped"):
        return None
    # Search the whole stop record: frame arguments may contain nested MI tuples.
    file_match = re.search(r'\bfullname="((?:\\.|[^"])*)"', line)
    if not file_match:
        file_match = re.search(r'\bfile="((?:\\.|[^"])*)"', line)
    line_match = re.search(r'\bline="(\d+)"', line)
    if not file_match or not line_match:
        return None
    try:
        path = json.loads('"' + file_match.group(1) + '"')
    except (ValueError, json.JSONDecodeError):
        path = file_match.group(1)
    return {"path": os.path.abspath(path), "line": int(line_match.group(1))}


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
        self._next_token = 1
        self._pending_commands = {}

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

    def start(self, breakpoints=None, separate_console=None):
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
        self._send_command("-gdb-set mi-async on", "setup")
        # On native Windows GDB, the inferior can use its own console.
        # GDB's stdin/stdout are reserved for the MI protocol and cannot
        # safely double as the C++ program's std::cin/std::cout streams.
        if separate_console is None:
            separate_console = os.name == "nt"
        if os.name == "nt" and separate_console:
            self._send_command("-gdb-set new-console on", "setup_inferior_console")
        for source_path, line in (breakpoints or []):
            self.insert_breakpoint(source_path, line)
        self._send_command("-exec-run", "run")

    def _read_output(self):
        process = self.process
        try:
            for raw_line in process.stdout:
                line = raw_line.rstrip("\r\n")
                result = parse_mi_result(line)
                if result:
                    pending = self._pending_commands.pop(result["token"], None)
                    self._emit("debugger_response", {
                        "command": pending or {},
                        "result": result["result"],
                        "breakpoint_number": result["breakpoint_number"],
                        "payload": result["payload"],
                    })
                    if result["result"] == "error":
                        self._emit("debug_output", "[GDB] " + result["payload"] + "\n")
                    continue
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
                        location = parse_mi_stop_location(line)
                        if location:
                            self._emit("debug_location", location)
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

    def _send_command(self, command, purpose, metadata=None):
        """Send a tokenized MI command and correlate its eventual result."""
        process = self.process
        if not process or process.poll() is not None or not process.stdin:
            return False
        with self._write_lock:
            token = self._next_token
            self._next_token += 1
            self._pending_commands[token] = {
                "purpose": purpose,
                **(metadata or {}),
            }
            try:
                process.stdin.write(f"{token}{command}\n")
                process.stdin.flush()
                return token
            except (BrokenPipeError, OSError):
                self._pending_commands.pop(token, None)
                return False

    def send_command(self, command):
        """Send a GDB/MI command and return whether it was written."""
        return self._send_command(command, "generic")

    def insert_breakpoint(self, source_path, line):
        """Insert a source breakpoint and report GDB's confirmed number."""
        line = int(line)
        if line < 1:
            raise ValueError("Breakpoint line must be a positive integer.")
        source_path = os.path.abspath(source_path)
        location = f"{source_path}:{line}"
        return self._send_command(
            "-break-insert " + json.dumps(location),
            "breakpoint_insert", {"source_path": source_path, "line": line}
        )

    def delete_breakpoint(self, breakpoint_number, source_path=None, line=None):
        """Delete a GDB breakpoint by its confirmed numeric identifier."""
        number = str(breakpoint_number)
        if not number.isdigit():
            raise ValueError("Breakpoint number must be numeric.")
        return self._send_command(
            f"-break-delete {number}", "breakpoint_delete",
            {"source_path": source_path, "line": line, "breakpoint_number": number}
        )

    def step_into(self):
        return self._send_command("-exec-step", "step_into")

    def step_over(self):
        return self._send_command("-exec-next", "step_over")

    def step_out(self):
        return self._send_command("-exec-finish", "step_out")

    def continue_execution(self):
        return self._send_command("-exec-continue", "continue")

    def interrupt(self):
        # Interrupt every thread in the inferior, not only GDB's selected thread.
        return self._send_command("-exec-interrupt --all", "interrupt")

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
