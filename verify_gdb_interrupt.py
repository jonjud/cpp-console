"""Windows CI integration test for interrupting a running GDB inferior."""

import argparse
import os
import queue
import time

from debugger import GDBSession


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--debugger", required=True)
    parser.add_argument("--executable", required=True)
    args = parser.parse_args()

    events = queue.Queue()
    env = os.environ.copy()
    env["PATH"] = os.path.dirname(args.debugger) + os.pathsep + env.get("PATH", "")
    session = GDBSession(
        args.debugger,
        args.executable,
        os.path.dirname(args.executable),
        env,
        events,
    )
    states = []
    interrupt_response = None
    interrupt_sent = False
    paused_after_interrupt = False
    try:
        session.start()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                kind, value = events.get(timeout=0.2)
            except queue.Empty:
                continue

            if kind == "debug_state":
                states.append(value)
                if value == "Running" and not interrupt_sent:
                    if not session.interrupt():
                        raise AssertionError("Could not send -exec-interrupt to GDB")
                    interrupt_sent = True
                elif value == "Paused" and interrupt_sent:
                    paused_after_interrupt = True
                    break
                elif value in ("Exited", "Error"):
                    raise AssertionError(f"Inferior unexpectedly entered {value}: {states!r}")
            elif kind == "debugger_response":
                command = value.get("command") or {}
                if command.get("purpose") == "interrupt":
                    interrupt_response = value
                    if value.get("result") != "done":
                        raise AssertionError(f"GDB rejected interrupt request: {value!r}")
            elif kind == "debug_output":
                if "error" in value.lower():
                    raise AssertionError(f"GDB reported an error: {value!r}")

        if not interrupt_sent:
            raise AssertionError(f"GDB never reported Running: {states!r}")
        if not paused_after_interrupt:
            raise AssertionError(f"Inferior did not pause after interrupt: {states!r}")
        if not interrupt_response:
            raise AssertionError("GDB did not acknowledge the interrupt command")
        print("GDB/MI interrupt successfully stopped a running inferior.")
    finally:
        session.stop()


if __name__ == "__main__":
    main()
