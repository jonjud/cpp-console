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
    interrupt_responses = 0
    interrupt_cycles = 0
    paused_cycles = 0
    interrupt_in_flight = False
    console_setup_acknowledged = os.name != "nt"
    try:
        session.start()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                kind, value = events.get(timeout=0.2)
            except queue.Empty:
                continue

            if kind == "debug_state":
                states.append(value)
                if value == "Running" and interrupt_cycles < 2 and not interrupt_in_flight:
                    if not session.interrupt():
                        raise AssertionError("Could not send -exec-interrupt --all to GDB")
                    interrupt_cycles += 1
                    interrupt_in_flight = True
                elif value == "Paused" and interrupt_in_flight:
                    paused_cycles += 1
                    interrupt_in_flight = False
                    if paused_cycles == 1:
                        if not session.continue_execution():
                            raise AssertionError("Could not continue after first interrupt")
                elif value in ("Exited", "Error"):
                    raise AssertionError(f"Inferior unexpectedly entered {value}: {states!r}")
            elif kind == "debugger_response":
                command = value.get("command") or {}
                if command.get("purpose") == "interrupt":
                    if value.get("result") != "done":
                        raise AssertionError(f"GDB rejected interrupt request: {value!r}")
                    interrupt_responses += 1
                elif command.get("purpose") == "setup_inferior_console":
                    if value.get("result") != "done":
                        raise AssertionError(f"GDB rejected separate inferior console: {value!r}")
                    console_setup_acknowledged = True
            elif kind == "debug_output":
                if "error" in value.lower():
                    raise AssertionError(f"GDB reported an error: {value!r}")

            if paused_cycles == 2 and interrupt_responses == 2 and console_setup_acknowledged:
                break

        if interrupt_cycles != 2 or paused_cycles != 2:
            raise AssertionError(
                f"Repeated interrupt test incomplete: cycles={interrupt_cycles}, "
                f"paused={paused_cycles}, states={states!r}"
            )
        if interrupt_responses != 2:
            raise AssertionError(f"GDB acknowledged {interrupt_responses}/2 interrupt commands")
        if not console_setup_acknowledged:
            raise AssertionError("GDB did not acknowledge separate inferior console setup")
        print("GDB/MI repeated interrupts and separate inferior console setup passed.")
    finally:
        session.stop()


if __name__ == "__main__":
    main()
