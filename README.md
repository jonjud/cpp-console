# C++ Console

A lightweight Windows desktop C++ editor and runner for learning and gameplay-programming practice.

## Current features

- Dark desktop editor built with Python + Tkinter
- Basic C++ syntax coloring and line numbers
- Four-space Tab indentation and Shift+Tab dedentation
- Smart auto indentation (4 spaces; increases after `{` and dedents after `}`)
- Find / Replace with case-insensitive search, next / previous navigation, and replace all
- Keyboard shortcuts for file operations, search, undo / redo, run, and stop
- Expanded C++ syntax highlighting for keywords, types, functions, built-ins, strings, comments, numbers, and preprocessor directives
- Selectable C++17, C++20, and C++23 language standards
- Create and open C++ projects with a Project Explorer
- Create files and folders, rename items, delete closed items, and refresh the Project Explorer
- Use the Explorer context menu or its action buttons for project file operations
- Open multiple source/header files in independent editor tabs
- Track unsaved changes per tab and save the active file or all open files
- Close individual tabs with `×` or `Ctrl + W`, with Save / Discard / Cancel protection
- Automatically select the adjacent tab after closing; create a blank editor when the final tab closes
- Preserve open documents when switching tabs and prompt before discarding modified workspace files
- Organize project files under `src/` and `include/`
- Compile all `.cpp` translation units in a project with shared header include paths
- Save project language-standard, source/include directories, compiler executable, and additional compiler flags in `cppconsole.json`
- Configure per-project build settings through the Project Settings dialog
- Open and save individual C++ source/header files
- Bundled GCC and GDB (MinGW-w64 via MSYS2 UCRT64)
- GDB/MI debugger controls: Build & Debug, Continue, Interrupt, Stop Debugging, Step Into, Step Over, and Step Out
- Source breakpoints toggled from the editor gutter, including before launch and while paused
- GDB-confirmed breakpoint state and source-line highlighting when execution pauses
- Offline C++17 / C++20 / C++23 compilation and execution
- Compiler diagnostics and program output; click a diagnostic to open its source file and jump to the reported line/column
- Line-based standard input through the terminal panel
- Stop a running program
- GitHub Actions workflow that packages the app and compiler together

## Run the packaged application

1. Download the `CppConsole-Windows-Offline` artifact from the latest successful GitHub Actions run.
2. Extract the ZIP file.
3. Keep the `compiler` folder beside `CppConsole.exe`.
4. Run `CppConsole.exe`.

No separate GCC installation, PATH setup, or internet connection is required after downloading and extracting the package.

## Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl + N` | New file |
| `Ctrl + O` | Open file |
| `Ctrl + S` | Save |
| `Ctrl + Shift + S` | Save As |
| `Ctrl + W` | Close active tab (prompts if modified) |
| `Ctrl + F` | Find |
| `Ctrl + H` | Find and Replace |
| `Ctrl + Z` / `Ctrl + Y` | Undo / Redo |
| `F5` / `Shift + F5` | Run / Stop |

Search is case-insensitive and supports next / previous match, replace one, and replace all.

## Debugger

1. Open a source file or C++ project.
2. Click the narrow gutter beside a line number to toggle a source breakpoint. Breakpoints are retained per open tab.
3. Select **Build & Debug** to compile with debug symbols and launch the bundled GDB. Saved breakpoints are applied before the program starts.
4. When execution pauses, use **Step Into**, **Step Over**, or **Step Out** to navigate source execution. The current source line is highlighted.
5. Use **Continue** to resume, **Interrupt** to pause a running program, and **Stop Debugging** to end the session.

Breakpoints can also be added or removed while the debuggee is paused. The editor only treats a breakpoint as active after GDB confirms it. Locals/watches, conditional breakpoints, and debugger stdin redirection remain future work.

## Run from source

Requirements:

- Windows 10/11
- Python 3.10+ with Tkinter
- GCC `g++` on PATH, or a bundled compiler at `compiler/bin/g++.exe`

Launch:

```powershell
python main.py
```

## Build the Windows offline package

The recommended build is performed by GitHub Actions:

1. Open the repository's **Actions** tab.
2. Select **Build Windows Offline IDE**.
3. Click **Run workflow**.
4. Download the `CppConsole-Windows-Offline` artifact after the run succeeds.

The workflow builds the Tkinter application and bundles the MSYS2 UCRT64 GCC toolchain into the same distribution folder.

## Project workspace layout

A project created by C++ Console uses this structure:

```text
MyGame/
├── cppconsole.json
├── src/
│   ├── main.cpp
│   └── gameplay.cpp
├── include/
│   └── gameplay.hpp
└── build/
    └── program.exe
```

The Project Explorer opens source and header files on double-click. Right-click an item or use the Explorer action buttons to create files/folders, rename, delete, and refresh. Deletion is blocked while files inside the selected item are open, protecting unsaved editor content. Run compiles every
`.cpp`, `.cc`, and `.cxx` file under `src/`, adds the project root and `include/`
to the header search path, then runs the resulting executable from the project directory.
The selected C++ standard and build configuration are stored in `cppconsole.json`. Open **Project Settings** to choose the source directory, include directory, an optional project-specific GCC/Clang executable, and additional compiler flags. Paths can be relative to the project folder or absolute. Existing projects automatically receive defaults for settings they do not yet define.

## Repository layout

```text
cpp-console/
├── .github/
│   └── workflows/
│       └── build-windows.yml
├── main.py
├── debugger.py
├── test_debugger.py
├── docs/
│   └── debugger-design.md
├── requirements.txt
├── .gitignore
└── README.md
```

## MVP limitations

- Windows x64 package
- Project builds compile all `.cpp`, `.cc`, and `.cxx` files under the configured `src/` folder
- Header files are included from the project's `include/` folder; no CMake or external build-system support yet
- C++17, C++20, and C++23 (selectable in the editor)
- Standard input is line-based
- No locals/watches, conditional breakpoints, or debugger stdin redirection yet
- No CMake integration or code completion yet
- Syntax highlighting is lightweight and regex-based; it is not a full language server
- The bundled compiler is a toolchain, not a sandbox: programs run with the current user's permissions

## Third-party software and licenses

The Windows package redistributes GCC and components from the MSYS2 UCRT64 environment. Their license texts are included under `compiler/share/licenses` where provided by the packages. Review the included notices before redistributing the package. GCC and its runtime components may have additional source-code and corresponding-source obligations under their respective licenses.

## Safety

This application runs native executables compiled from the code you provide. Only run code you trust. It is not a sandbox and does not isolate programs from your computer.

## Roadmap

- [x] Desktop editor and terminal
- [x] Compile / Run / Stop
- [x] Basic syntax coloring and line numbers
- [x] Bundle GCC with the Windows distribution
- [x] Offline build workflow
- [x] Multi-file projects and Project Explorer
- [x] Project Explorer file/folder create, rename, delete, and refresh operations
- [x] C++ standard selector (17 / 20 / 23)
- [x] Project settings for source/include directories, compiler path, and additional compiler flags
- [x] Clickable compiler diagnostics with source-file and line navigation
- [x] Multi-tab editor with per-tab document state
- [x] Unsaved-change indicators and Save All
- [x] Close-tab workflow and per-tab save/discard prompts
- [x] Basic smart auto indentation
- [x] Four-space Tab indentation and Shift+Tab dedentation
- [x] Find / replace
- [x] Keyboard shortcuts
- [x] Expanded syntax highlighting
- [x] Bundle GDB and launch basic debug sessions
- [x] Debugger session controls (Continue / Interrupt / Stop)
- [x] Source breakpoints and Step Into / Step Over / Step Out
- [ ] Locals, watches, and conditional breakpoints
