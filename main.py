import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

APP_NAME = "C++ Console"
STARTER_CODE = """#include <iostream>
using namespace std;

int main() {
    cout << "Hello, C++!" << endl;

    int number;
    cout << "Enter a number: ";
    cin >> number;

    cout << "You entered: " << number << endl;
    return 0;
}
"""


class CodeEditor(tk.Frame):
    """Small Tkinter editor with line numbers and basic C++ syntax coloring."""

    KEYWORDS = {
        "alignas", "auto", "bool", "break", "case", "catch", "char", "class",
        "const", "constexpr", "continue", "default", "delete", "do", "double",
        "else", "enum", "explicit", "extern", "false", "float", "for", "friend",
        "if", "inline", "int", "long", "namespace", "new", "nullptr", "private",
        "protected", "public", "return", "short", "signed", "sizeof", "static",
        "struct", "switch", "template", "this", "throw", "true", "try", "typedef",
        "typename", "union", "unsigned", "using", "virtual", "void", "volatile",
        "while", "include", "define"
    }

    def __init__(self, master):
        super().__init__(master, bg="#171a21")
        self.line_numbers = tk.Canvas(self, width=48, bg="#171a21", highlightthickness=0)
        self.line_numbers.pack(side="left", fill="y")
        self.text = tk.Text(
            self, wrap="none", undo=True, font=("Consolas", 11),
            bg="#101319", fg="#e5e9f0", insertbackground="#ffffff",
            selectbackground="#34445f", relief="flat", padx=10, pady=10,
            tabs=("4c",), borderwidth=0
        )
        self.text.pack(side="left", fill="both", expand=True)
        ybar = ttk.Scrollbar(self, orient="vertical", command=self._scroll_y)
        ybar.pack(side="right", fill="y")
        self._vbar = ybar
        self.text.configure(yscrollcommand=self._on_scroll)
        self.text.tag_configure("keyword", foreground="#c792ea")
        self.text.tag_configure("string", foreground="#c3e88d")
        self.text.tag_configure("comment", foreground="#697586")
        self.text.tag_configure("number", foreground="#f78c6c")
        self.text.bind("<KeyRelease>", self._changed)
        self.text.bind("<Return>", self._handle_return)
        self.text.bind("<MouseWheel>", self._changed)
        self.text.bind("<Configure>", self._changed)
        self._redraw_lines()

    def _scroll_y(self, *args):
        self.text.yview(*args)
        self._redraw_lines()

    def _on_scroll(self, first, last):
        self._redraw_lines()
        self.master.after_idle(lambda: None)
        if hasattr(self, "_vbar"):
            self._vbar.set(first, last)

    def _handle_return(self, _event=None):
        """Insert a newline and carry indentation forward, increasing after an opening brace."""
        cursor = self.text.index("insert")
        line_start = self.text.index(f"{cursor} linestart")
        before_cursor = self.text.get(line_start, cursor)
        leading = re.match(r"[ \\t]*", before_cursor).group(0)

        indentation = leading
        code_before_cursor = before_cursor.rstrip()
        if code_before_cursor.endswith("{"):
            indentation += "    "
        elif code_before_cursor.lstrip().startswith("}"):
            indentation = indentation[:-4] if indentation.endswith("    ") else indentation

        self.text.insert("insert", "\\n" + indentation)
        self._changed()
        return "break"

    def _changed(self, _event=None):
        self._redraw_lines()
        self.after_idle(self._highlight)

    def _redraw_lines(self):
        self.line_numbers.delete("all")
        index = self.text.index("@0,0")
        while True:
            info = self.text.dlineinfo(index)
            if info is None:
                break
            y = info[1]
            line = index.split(".")[0]
            self.line_numbers.create_text(
                38, y, anchor="ne", text=line, fill="#687386",
                font=("Consolas", 10)
            )
            index = self.text.index(f"{index}+1line")
            if self.text.compare(index, ">", "end-1c"):
                break

    def _highlight(self):
        source = self.text.get("1.0", "end-1c")
        for tag in ("keyword", "string", "comment", "number"):
            self.text.tag_remove(tag, "1.0", "end")
        patterns = [
            ("comment", r"//[^\n]*|/\*[\s\S]*?\*/"),
            ("string", r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''),
            ("number", r"\b\d+(?:\.\d+)?\b"),
            ("keyword", r"\b(?:" + "|".join(sorted(self.KEYWORDS)) + r")\b"),
        ]
        for tag, pattern in patterns:
            for match in re.finditer(pattern, source):
                start = f"1.0+{match.start()}c"
                end = f"1.0+{match.end()}c"
                self.text.tag_add(tag, start, end)


class CppConsole:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("1120x780")
        self.root.minsize(820, 580)
        self.root.configure(bg="#171a21")
        self.events = queue.Queue()
        self.compiler = self.find_compiler()
        self.process = None
        self.current_file = None
        self.temp_dir = tempfile.mkdtemp(prefix="cpp_console_")
        self._build_ui()
        self.root.after(80, self._poll_events)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    @staticmethod
    def app_directory():
        if getattr(sys, "frozen", False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(__file__))

    @classmethod
    def find_compiler(cls):
        # Prefer the compiler shipped beside the application.
        bundled_gcc = os.path.join(cls.app_directory(), "compiler", "bin", "g++.exe")
        if os.path.isfile(bundled_gcc):
            return bundled_gcc
        return shutil.which("g++") or shutil.which("clang++")

    def compiler_environment(self):
        env = os.environ.copy()
        if self.compiler:
            compiler_bin = os.path.dirname(self.compiler)
            env["PATH"] = compiler_bin + os.pathsep + env.get("PATH", "")
        return env

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#171a21")
        style.configure("TLabel", background="#171a21", foreground="#e5e9f0")
        style.configure("TButton", padding=(10, 6))
        style.configure("TEntry", fieldbackground="#101319", foreground="#e5e9f0")

        header = ttk.Frame(self.root, padding=(14, 10))
        header.pack(fill="x")
        ttk.Label(header, text="C++ CONSOLE", font=("Segoe UI", 15, "bold")).pack(side="left")
        self.compiler_status = ttk.Label(header, text=self.compiler_text())
        self.compiler_status.pack(side="right")

        toolbar = ttk.Frame(self.root, padding=(12, 0, 12, 10))
        toolbar.pack(fill="x")
        for label, command in [
            ("New", self.new_file), ("Open", self.open_file),
            ("Save", self.save_file), ("Save As", self.save_as),
            ("▶ Run", self.run_code), ("■ Stop", self.stop_code)
        ]:
            ttk.Button(toolbar, text=label, command=command).pack(side="left", padx=(0, 6))

        split = ttk.Panedwindow(self.root, orient="vertical")
        split.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        editor_frame = tk.Frame(split, bg="#202630", padx=8, pady=8)
        editor_top = tk.Frame(editor_frame, bg="#202630")
        editor_top.pack(fill="x", pady=(0, 7))
        tk.Label(editor_top, text="SOURCE", bg="#202630", fg="#aab5c5",
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        self.filename_label = tk.Label(editor_top, text="Untitled.cpp", bg="#202630",
                                       fg="#8491a3", font=("Segoe UI", 9))
        self.filename_label.pack(side="right")
        self.editor = CodeEditor(editor_frame)
        self.editor.pack(fill="both", expand=True)
        self.editor.text.insert("1.0", STARTER_CODE)
        self.editor._highlight()
        split.add(editor_frame, weight=4)

        terminal_frame = tk.Frame(split, bg="#202630", padx=8, pady=8)
        terminal_top = tk.Frame(terminal_frame, bg="#202630")
        terminal_top.pack(fill="x", pady=(0, 6))
        tk.Label(terminal_top, text="OUTPUT / TERMINAL", bg="#202630", fg="#aab5c5",
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Button(terminal_top, text="Clear", command=self.clear_output).pack(side="right")
        self.output = ScrolledText(
            terminal_frame, height=10, state="disabled", wrap="word",
            font=("Consolas", 10), bg="#0d1015", fg="#d8dee9",
            insertbackground="#ffffff", relief="flat", padx=10, pady=8
        )
        self.output.pack(fill="both", expand=True)
        input_row = tk.Frame(terminal_frame, bg="#202630")
        input_row.pack(fill="x", pady=(8, 0))
        tk.Label(input_row, text="stdin >", bg="#202630", fg="#8491a3").pack(side="left", padx=(0, 8))
        self.stdin_entry = ttk.Entry(input_row)
        self.stdin_entry.pack(side="left", fill="x", expand=True)
        self.stdin_entry.bind("<Return>", self.send_input)
        ttk.Button(input_row, text="Send", command=self.send_input).pack(side="left", padx=(8, 0))
        split.add(terminal_frame, weight=2)

        self.status = tk.StringVar(value="Ready")
        tk.Label(self.root, textvariable=self.status, anchor="w", bg="#171a21",
                 fg="#8491a3", padx=14, pady=5).pack(fill="x")

        if not self.compiler:
            self.write_output(
                "[Setup] No C++ compiler detected. Install MinGW-w64 (g++) or LLVM (clang++) "
                "and add its bin directory to PATH.\n"
            )

    def compiler_text(self):
        return f"Compiler: {os.path.basename(self.compiler)}" if self.compiler else "Compiler: not found"

    def write_output(self, text):
        self.output.configure(state="normal")
        self.output.insert("end", text)
        self.output.see("end")
        self.output.configure(state="disabled")

    def clear_output(self):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")

    def new_file(self):
        if messagebox.askyesno("New file", "Replace the current editor contents? Save first if needed."):
            self.current_file = None
            self.filename_label.config(text="Untitled.cpp")
            self.editor.text.delete("1.0", "end")
            self.editor.text.insert("1.0", STARTER_CODE)
            self.editor._highlight()

    def open_file(self):
        path = filedialog.askopenfilename(
            filetypes=[("C++ source", "*.cpp *.cc *.cxx *.h *.hpp"), ("All files", "*.*")]
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as file:
                data = file.read()
            self.editor.text.delete("1.0", "end")
            self.editor.text.insert("1.0", data)
            self.editor._highlight()
            self.current_file = path
            self.filename_label.config(text=os.path.basename(path))
            self.status.set(f"Opened {path}")
        except OSError as error:
            messagebox.showerror("Open failed", str(error))

    def save_file(self):
        if not self.current_file:
            return self.save_as()
        try:
            with open(self.current_file, "w", encoding="utf-8", newline="\n") as file:
                file.write(self.editor.text.get("1.0", "end-1c"))
            self.status.set(f"Saved {self.current_file}")
            return True
        except OSError as error:
            messagebox.showerror("Save failed", str(error))
            return False

    def save_as(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".cpp",
            filetypes=[("C++ source", "*.cpp"), ("All files", "*.*")]
        )
        if not path:
            return False
        self.current_file = path
        self.filename_label.config(text=os.path.basename(path))
        return self.save_file()

    def run_code(self):
        if self.process and self.process.poll() is None:
            messagebox.showinfo("Program running", "Stop the current program before starting another.")
            return
        self.compiler = self.find_compiler()
        self.compiler_status.config(text=self.compiler_text())
        if not self.compiler:
            messagebox.showerror(
                "Compiler not found",
                "Install MinGW-w64 (g++) or LLVM (clang++), add the compiler bin folder to PATH, "
                "then restart C++ Console."
            )
            return

        source_path = os.path.join(self.temp_dir, "main.cpp")
        executable = os.path.join(self.temp_dir, "program.exe" if os.name == "nt" else "program")
        with open(source_path, "w", encoding="utf-8", newline="\n") as file:
            file.write(self.editor.text.get("1.0", "end-1c"))
        self.clear_output()
        self.write_output(f"$ {os.path.basename(self.compiler)} main.cpp -std=c++17 -o program\n\n")
        self.status.set("Compiling…")
        threading.Thread(
            target=self._compile_and_run, args=(source_path, executable), daemon=True
        ).start()

    def _compile_and_run(self, source_path, executable):
        try:
            command = [self.compiler]
            # A relocated MinGW toolchain may retain its original absolute
            # system-header search paths. Add the bundled headers explicitly.
            if os.path.basename(self.compiler).lower() == "g++.exe":
                compiler_root = os.path.dirname(os.path.dirname(self.compiler))
                include_dir = os.path.join(compiler_root, "include")
                command.extend(["-idirafter", include_dir,
                                "-idirafter", os.path.join(include_dir, "w32api")])
            command.extend([
                source_path, "-std=c++17", "-O0", "-g", "-o", executable
            ])
            result = subprocess.run(
                command,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=45, env=self.compiler_environment()
            )
            if result.stdout:
                self.events.put(("output", result.stdout))
            if result.stderr:
                self.events.put(("output", result.stderr))
            if result.returncode:
                self.events.put(("status", f"Build failed (exit code {result.returncode})"))
                return

            self.events.put(("output", "[Run] Program started. Send input using the stdin field.\n\n"))
            process = subprocess.Popen(
                [executable], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace", bufsize=1, env=self.compiler_environment()
            )
            self.process = process
            for line in iter(process.stdout.readline, ""):
                self.events.put(("output", line))
            code = process.wait()
            self.events.put(("output", f"\n[Process exited with code {code}]\n"))
            self.events.put(("status", f"Finished (exit code {code})"))
        except subprocess.TimeoutExpired:
            self.events.put(("output", "\n[Error] Compilation timed out after 45 seconds.\n"))
            self.events.put(("status", "Compilation timed out"))
        except Exception as error:
            self.events.put(("output", f"\n[Error] {error}\n"))
            self.events.put(("status", "Runtime error"))
        finally:
            self.events.put(("done", None))

    def send_input(self, _event=None):
        value = self.stdin_entry.get()
        self.stdin_entry.delete(0, "end")
        if self.process and self.process.poll() is None and self.process.stdin:
            try:
                self.process.stdin.write(value + "\n")
                self.process.stdin.flush()
                self.write_output(value + "\n")
            except (BrokenPipeError, OSError):
                self.write_output("[System] The program is no longer accepting input.\n")
        else:
            self.write_output("[System] No running program is waiting for input.\n")

    def stop_code(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.status.set("Stopping…")
        else:
            self.status.set("No program is running")

    def _poll_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "output":
                    self.write_output(value)
                elif kind == "status":
                    self.status.set(value)
        except queue.Empty:
            pass
        self.root.after(80, self._poll_events)

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.root.destroy()


def main():
    root = tk.Tk()
    CppConsole(root)
    root.mainloop()


if __name__ == "__main__":
    main()
