# C++ Console

A lightweight Windows desktop C++ editor and runner for learning and gameplay-programming practice.

## Current features

- Dark desktop editor built with Python + Tkinter
- Basic C++ syntax coloring and line numbers
- Smart auto indentation (4 spaces; increases after `{` and dedents after `}`)
- Open and save C++ source files
- Bundled GCC (MinGW-w64 via MSYS2 UCRT64)
- Offline C++17 compilation and execution
- Compiler diagnostics and program output
- Line-based standard input through the terminal panel
- Stop a running program
- GitHub Actions workflow that packages the app and compiler together

## Run the packaged application

1. Download the `CppConsole-Windows-Offline` artifact from the latest successful GitHub Actions run.
2. Extract the ZIP file.
3. Keep the `compiler` folder beside `CppConsole.exe`.
4. Run `CppConsole.exe`.

No separate GCC installation, PATH setup, or internet connection is required after downloading and extracting the package.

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

## Project layout

```text
cpp-console/
├── .github/
│   └── workflows/
│       └── build-windows.yml
├── main.py
├── requirements.txt
├── .gitignore
└── README.md
```

## MVP limitations

- Windows x64 package
- Single-file compilation (one active `.cpp` file)
- C++17
- Standard input is line-based
- No debugger, CMake integration, multi-file workspace, or code completion yet
- Basic syntax coloring; not a full language server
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
- [ ] Multi-file projects
- [ ] Compiler path and standard settings
- [x] Basic smart auto indentation
- [ ] Find / replace
- [ ] Better editor navigation and shortcuts
- [ ] Debugger integration
