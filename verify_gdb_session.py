"""Windows CI smoke test for the asynchronous GDB/MI session wrapper."""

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
    output = []
    exited = False
    try:
        session.start()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                kind, value = events.get(timeout=0.25)
            except queue.Empty:
                continue
            if kind == "debug_state":
                states.append(value)
            elif kind == "debug_output":
                output.append(value)
            elif kind == "debugger_exited":
                exited = True
                break

        if not exited:
            raise AssertionError("GDB/MI session did not exit within 20 seconds")
        if "Running" not in states:
            raise AssertionError(f"GDB/MI did not report Running: {states!r}")
        if "42" not in "".join(output):
            raise AssertionError(f"Expected inferior output was not captured: {output!r}")
        if session.process.returncode != 0:
            raise AssertionError(f"GDB exited with code {session.process.returncode}")
        print("GDB/MI session started, captured inferior output, and exited successfully.")
    finally:
        session.stop()


if __name__ == "__main__":
    main()
