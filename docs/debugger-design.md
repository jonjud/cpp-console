# Debugger UI and Session Design

Status: Implemented baseline for v0.5-dev (M05-02 and M05-03)

## 1. Goals

- Add a debugger workflow without changing the existing Run / Stop workflow.
- Use the portable GDB executable bundled beside the compiler.
- Keep the Tkinter interface responsive while build and debugger operations run.
- Establish explicit session states before adding stepping, breakpoints, or variable inspection.

## 2. UI layout

Add a compact Debug toolbar alongside the existing execution controls:

| Control | Purpose |
|---|---|
| Build & Debug | Save open files, build with debug symbols, and start GDB |
| Continue | Resume execution after a stop or breakpoint |
| Interrupt | Send an interrupt to a running debuggee |
| Stop Debugging | End the GDB session and terminate the debuggee |
| Source gutter | Toggle a source breakpoint on the clicked line |
| Step Into / Over / Out | Execute one source step, over a call, or return from the current function |

Use the existing output panel initially. Prefix or tag debugger protocol/status messages so they are visually distinguishable from the debuggee's stdout/stderr. Keep the existing status bar as the single-line session-state indicator.

The editor gutter displays saved breakpoints and a current execution-line marker. GDB/MI command responses are correlated with command tokens so the UI only treats a breakpoint as active after GDB confirms insertion.

## 3. Session state model

| State | Meaning | Build & Debug | Continue | Interrupt | Stop |
|---|---|---:|---:|---:|---:|
| Idle | No debugger session exists | Enabled | Disabled | Disabled | Disabled |
| Building | Saving/compiling the target | Disabled | Disabled | Disabled | Disabled |
| Starting | GDB is launching and configuring the target | Disabled | Disabled | Disabled | Enabled |
| Running | Debuggee is executing | Disabled | Disabled | Enabled | Enabled |
| Paused | Debuggee is stopped and can be resumed | Disabled | Enabled | Disabled | Enabled |
| Exited | Debuggee ended; session is being finalized or can be restarted | Enabled | Disabled | Disabled | Disabled |
| Error | Build or debugger startup failed; cleanup is complete | Enabled | Disabled | Disabled | Disabled |

Allowed transitions:

- Idle -> Building -> Starting -> Running
- Building -> Error
- Starting -> Error
- Running -> Paused (interrupt or breakpoint)
- Paused -> Running (continue)
- Running or Paused -> Exited (debuggee exits)
- Any active state -> Exited (Stop Debugging / application shutdown)
- Exited or Error -> Building (start a new debug session)

State changes must be centralized in one method so button enablement, status text, and cleanup behavior cannot drift apart.

## 4. Process and threading architecture

- Keep the normal-run process field and code path independent from debugger session state.
- Introduce a dedicated debugger-session object to own the GDB process, target executable, and session lifecycle.
- Resolve GDB from the bundled toolchain: derive the compiler root from the selected bundled g++.exe, then locate bin/gdb.exe. Do not rely on PATH.
- Run build and GDB I/O outside the Tkinter main thread.
- Send worker results to the UI through the application's thread-safe event queue; only the main thread may update widgets.
- Use GDB's machine interface (MI) for structured command/result parsing. Tokenized command responses are correlated with pending commands; async stop records provide source locations for editor navigation.
- Stop Debugging must terminate the debugger and ensure the debuggee is not left running. Application shutdown must perform the same cleanup.

## 5. Build behavior

- For a project, save all open tabs, then compile the configured source directory using the existing include paths and additional compiler flags.
- For a single-file workspace, compile a snapshot of the active editor buffer in the temporary build directory, matching the existing Run workflow.
- Use the existing compiler selection and C++ standard in both modes.
- Use a debug configuration with -g and -O0.
- Preserve existing compiler diagnostics and source navigation behavior.

## 6. Error handling

- Missing bundled GDB: show a clear error and return to Error/Idle without affecting Run.
- Build failure: display compiler diagnostics and do not launch GDB.
- GDB startup failure or unexpected process exit: report the error, clean up, and restore controls.
- Stop requested during startup: cancel or terminate the startup sequence safely.
- Never block the UI waiting for a process to exit.

## 7. Test strategy

- Unit-test GDB path resolution for bundled and non-bundled compiler configurations.
- Unit-test debug build command construction for single-file and project builds.
- Unit-test legal and illegal session state transitions.
- Add a Windows CI smoke test that launches bundled GDB against a tiny debug-symbol program.
- Manually verify the packaged GUI on Windows; CI success alone does not verify interactive controls or process cleanup.

## 8. Deferred

- Locals, watches, call stack, and variable inspection UI.
- Conditional breakpoints and expression evaluation.
- Debugger stdin redirection and richer terminal integration.
- Breakpoint persistence across application restarts (currently retained per open tab only).