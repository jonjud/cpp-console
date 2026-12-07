# C++ Console

A lightweight Windows desktop C++ editor and runner for learning and gameplay-programming practice.

## Current features

- Dark desktop editor built with Python + Tkinter
- Basic C++ syntax coloring and line numbers
- Open and save C++ source files
- Compile using GCC (g++) or Clang (clang++)
- C++17 compilation
- Compiler diagnostics and program output
- Line-based standard input through the terminal panel
- Stop a running program
- GitHub Actions workflow to package a Windows executable

## Requirements

### To run from source

- Windows 10/11
- Python 3.10+ with Tkinter
- A C++ compiler available on PATH:
  - MinGW-w64 GCC (`g++`), recommended
  - or LLVM Clang (`clang++`)

Check that the compiler is available:

```powershell
g++ --version
```

### Launch

```powershell
python main.py
```

## Build the Windows EXE locally

```powershell
python -m pip install -r requirements.txt
pyinstaller --noconfirm --clean --onefile --windowed --name CppConsole main.py
```

The executable will be created at `dist/CppConsole.exe`.

## Download a built EXE from GitHub

1. Open the repository's **Actions** tab.
2. Select **Build Windows EXE**.
3. Run the workflow with **Run workflow**, or push a version tag such as `v0.1.0`.
4. Open the completed workflow run.
5. Download the `CppConsole-Windows` artifact.

The EXE bundles the Python application, but **does not bundle a C++ compiler**. Install MinGW-w64 or LLVM separately and make sure `g++.exe` or `clang++.exe` is on PATH.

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

- Single-file compilation (one active `.cpp` file)
- C++17
- Standard input is line-based
- No debugger, CMake integration, multi-file workspace, or code completion yet
- Basic syntax coloring; not a full language server

## Safety

This application runs native executables compiled from the code you provide. Only run code you trust. It is not a sandbox and does not isolate programs from your computer.

## Roadmap

- [x] Desktop editor and terminal
- [x] Compile / Run / Stop
- [x] Basic syntax coloring and line numbers
- [x] Windows EXE build workflow
- [ ] Multi-file projects
- [ ] Compiler path settings
- [ ] Better editor navigation and shortcuts
- [ ] Debugger integration
