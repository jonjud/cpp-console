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
    initial_breakpoint = None
    initial_breakpoint_confirmed = False
    paused_breakpoint_inserted = False
    paused_breakpoint_deleted = False
    initial_breakpoint_deleted = False
    delete_results = 0
    paused_edits_started = False
    exited = False
    actions = {3: "step_over", 4: "step_out", 7: "step_over", 8: "continue"}
    try:
        # Keep this test's inferior on GDB's MI streams so stdout can be asserted.
        # The separate Windows console path is covered by verify_gdb_interrupt.py.
        session.start(breakpoints=[(args.source, 7)], separate_console=False)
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
                purpose = command.get("purpose")
                line = command.get("line")
                if purpose == "breakpoint_insert":
                    number = value.get("breakpoint_number")
                    if value.get("result") != "done" or not number:
                        raise AssertionError(f"GDB rejected source breakpoint: {value!r}")
                    if line == 7:
                        initial_breakpoint = number
                        initial_breakpoint_confirmed = True
                    elif line == 8:
                        paused_breakpoint_inserted = True
                        if not session.delete_breakpoint(number, args.source, 8):
                            raise AssertionError("Could not send paused breakpoint removal")
                elif purpose == "breakpoint_delete":
                    if value.get("result") != "done":
                        raise AssertionError(f"GDB rejected breakpoint removal: {value!r}")
                    delete_results += 1
                    if line == 7:
                        initial_breakpoint_deleted = True
                    elif line == 8:
                        paused_breakpoint_deleted = True
            elif kind == "debug_location":
                line = value["line"]
                locations.append(line)
                if line == 7 and not paused_edits_started:
                    paused_edits_started = True
                    if not initial_breakpoint:
                        raise AssertionError("Initial breakpoint was not confirmed before first stop")
                    if not session.delete_breakpoint(initial_breakpoint, args.source, 7):
                        raise AssertionError("Could not send initial breakpoint removal")
                    if not session.insert_breakpoint(args.source, 8):
                        raise AssertionError("Could not add a breakpoint while paused")
                    if not session.step_into():
                        raise AssertionError("Could not send Step Into")
                    continue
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
        if not initial_breakpoint_confirmed:
            raise AssertionError("GDB did not confirm the initial source breakpoint")
        if (not paused_breakpoint_inserted or not paused_breakpoint_deleted
                or not initial_breakpoint_deleted or delete_results < 2):
            raise AssertionError("GDB did not confirm breakpoint insertion and removal while paused")
        expected = [7, 3, 4, 7, 8]
        if locations[:len(expected)] != expected:
            raise AssertionError(f"Expected breakpoint/step locations {expected}, got {locations!r}")
        if "Running" not in states or states.count("Paused") < 5:
            raise AssertionError(f"Expected Running and four Paused states, got {states!r}")
        if "42" not in "".join(output):
            raise AssertionError(f"Expected inferior output was not captured: {output!r}")
        if session.process.returncode != 0:
            raise AssertionError(f"GDB exited with code {session.process.returncode}")
        print("GDB confirmed startup and paused breakpoints, removal, Step Into/Over/Out, output, and clean exit.")
    finally:
        session.stop()


if __name__ == "__main__":
    main()
