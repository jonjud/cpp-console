"""Windows CI integration test for GDB breakpoints and source stepping."""

import argparse
import os
import queue
import time

from debugger import GDBSession


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--debugger", required=True)
    parser.add_argument("--executable", required=True)
    parser.add_argument("--source", required=True)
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
    output = []
    locations = []
    breakpoint_confirmed = False
    exited = False
    actions = {7: "step_into", 3: "step_over", 4: "step_out", 8: "continue"}
    try:
        session.start(breakpoints=[(args.source, 7)])
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                kind, value = events.get(timeout=0.25)
            except queue.Empty:
                continue
            if kind == "debug_state":
                states.append(value)
            elif kind == "debugger_response":
                command = value.get("command") or {}
                if command.get("purpose") == "breakpoint_insert":
                    breakpoint_confirmed = (
                        value.get("result") == "done"
                        and bool(value.get("breakpoint_number"))
                    )
                    if not breakpoint_confirmed:
                        raise AssertionError(f"GDB rejected source breakpoint: {value!r}")
            elif kind == "debug_location":
                line = value["line"]
                locations.append(line)
                action = actions.get(line)
                if action == "step_into":
                    if not session.step_into():
                        raise AssertionError("Could not send Step Into")
                elif action == "step_over":
                    if not session.step_over():
                        raise AssertionError("Could not send Step Over")
                elif action == "step_out":
                    if not session.step_out():
                        raise AssertionError("Could not send Step Out")
                elif action == "continue":
                    if not session.continue_execution():
                        raise AssertionError("Could not continue after Step Out")
            elif kind == "debug_output":
                output.append(value)
            elif kind == "debugger_exited":
                exited = True
                break

        if not exited:
            raise AssertionError("GDB/MI stepping session did not exit within 30 seconds")
        if not breakpoint_confirmed:
            raise AssertionError("GDB did not confirm the source breakpoint")
        expected = [7, 3, 4, 8]
        if locations[:4] != expected:
            raise AssertionError(f"Expected breakpoint/step locations {expected}, got {locations!r}")
        if "Running" not in states or states.count("Paused") < 4:
            raise AssertionError(f"Expected Running and four Paused states, got {states!r}")
        if "42" not in "".join(output):
            raise AssertionError(f"Expected inferior output was not captured: {output!r}")
        if session.process.returncode != 0:
            raise AssertionError(f"GDB exited with code {session.process.returncode}")
        print("GDB confirmed a source breakpoint, completed Step Into/Over/Out, captured output, and exited.")
    finally:
        session.stop()


if __name__ == "__main__":
    main()
