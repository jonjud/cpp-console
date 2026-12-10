import json
import os
import queue
import re
import shutil
import shlex
import subprocess
import sys
import tempfile
import threading
import tkinter as tk

from debugger import GDBSession, interrupt_decision
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

APP_NAME = "C++ Console"
BG = "#14151a"
SURFACE = "#1b1c22"
SURFACE_RAISED = "#202129"
BORDER = "#2a2c35"
TEXT = "#e8e6e1"
MUTED = "#8a8d98"
ACCENT = "#c9a96e"
EDITOR_BG = "#17181e"
SYNTAX = {"keyword":"#c6a6cf","type":"#9eafc8","builtin":"#c9b58a","preprocessor":"#9eae9a","string":"#b7b99a","comment":"#737985","number":"#c99d83","function":"#a8bcae"}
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
    """Tkinter C++ editor with line numbers, smart indentation, and syntax coloring."""

    KEYWORDS = set("""
        alignas alignof and and_eq asm auto bitand bitor bool break case catch
        char char8_t char16_t char32_t class compl concept const consteval constexpr
        constinit const_cast continue co_await co_return co_yield decltype default
        delete do double dynamic_cast else enum explicit export extern false float
        for friend goto if inline int long mutable namespace new noexcept not not_eq
        nullptr operator or or_eq private protected public register
        reinterpret_cast requires return short signed sizeof static static_assert
        static_cast struct switch template this thread_local throw true try typedef
        typeid typename union unsigned using virtual void volatile wchar_t while
        xor xor_eq
    """.split())
    TYPE_WORDS = set("""
        size_t ptrdiff_t string wstring vector array map unordered_map set
        unordered_set pair tuple optional variant unique_ptr shared_ptr weak_ptr
        istream ostream ifstream ofstream stringstream exception
    """.split())
    BUILTINS = {"std", "cout", "cin", "cerr", "clog", "endl", "printf", "scanf"}
    TOKEN_PATTERN = re.compile(
        r"(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)"
        r"""|(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""
        r"|(?P<preprocessor>^[ \t]*#[ \t]*[A-Za-z_][A-Za-z_0-9]*)"
        r"|(?P<number>\b(?:0[xX][0-9A-Fa-f']+|0[bB][01']+|\d[\d']*(?:\.\d*)?(?:[eE][+-]?\d+)?)[uUlLfF]*\b)"
        r"|(?P<identifier>\b[A-Za-z_][A-Za-z_0-9]*\b)",
        re.MULTILINE
    )

    def __init__(self, master, on_change=None, on_breakpoint=None):
        super().__init__(master, bg=BG)
        self.on_change = on_change
        self.on_breakpoint = on_breakpoint
        self.breakpoints = set()
        self.current_line = None
        self._loading = False
        self.line_numbers = tk.Canvas(self, width=48, bg=EDITOR_BG, highlightthickness=0)
        self.line_numbers.pack(side="left", fill="y")
        self.text = tk.Text(
            self, wrap="none", undo=True, font=("Consolas", 11),
            bg=EDITOR_BG, fg=TEXT, insertbackground=ACCENT,
            selectbackground="#514632", selectforeground=TEXT,
            relief="flat", padx=14, pady=14,
            tabs=("36",), borderwidth=0,  # approximately four Consolas 11pt character cells
        )
        self.text.pack(side="left", fill="both", expand=True)
        ybar = ttk.Scrollbar(self, orient="vertical", command=self._scroll_y)
        ybar.pack(side="right", fill="y")
        self._vbar = ybar
        self.text.configure(yscrollcommand=self._on_scroll)
        for token, color in SYNTAX.items():
            self.text.tag_configure(token, foreground=color)
        self.text.tag_configure("search_match", background="#393329", foreground=TEXT)
        self.text.tag_configure("search_current", background=ACCENT, foreground=BG)
        self.text.tag_configure("diagnostic_line", background="#49352f")
        self.text.tag_configure("debug_current_line", background="#293a33")
        self.line_numbers.bind("<Button-1>", self._on_gutter_click)
        self.text.bind("<KeyRelease>", self._changed)
        self.text.bind("<<Modified>>", self._on_modified)
        self.text.bind("<Return>", self._handle_return)
        self.text.bind("<Tab>", self._handle_tab)
        self.text.bind("<Shift-Tab>", self._handle_shift_tab)
        self.text.bind("<MouseWheel>", self._changed)
        self.text.bind("<Configure>", self._changed)
        self._redraw_lines()

    def _on_modified(self, _event=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            if not self._loading and self.on_change:
                self.on_change(self)

    def set_content(self, content):
        self._loading = True
        try:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", content)
            self.text.edit_modified(False)
        finally:
            self._loading = False
        self._changed()

    def _scroll_y(self, *args):
        self.text.yview(*args)
        self._redraw_lines()

    def _on_scroll(self, first, last):
        self._redraw_lines()
        self.master.after_idle(lambda: None)
        if hasattr(self, "_vbar"):
            self._vbar.set(first, last)

    def _on_gutter_click(self, event):
        if event.x > 14 or not self.on_breakpoint:
            return
        try:
            line = int(self.text.index(f"@0,{event.y}").split(".")[0])
        except (tk.TclError, ValueError):
            return
        self.on_breakpoint(self, line)

    def set_breakpoints(self, lines):
        self.breakpoints = set(int(line) for line in lines)
        self._redraw_lines()

    def set_current_line(self, line=None):
        self.text.tag_remove("debug_current_line", "1.0", "end")
        self.current_line = int(line) if line else None
        if self.current_line:
            start = f"{self.current_line}.0"
            self.text.tag_add("debug_current_line", start, f"{start} lineend")
            self.text.see(start)
        self._redraw_lines()

    def _handle_return(self, _event=None):
        """Insert a newline and carry indentation forward, increasing after an opening brace."""
        cursor = self.text.index("insert")
        line_start = self.text.index(f"{cursor} linestart")
        before_cursor = self.text.get(line_start, cursor)
        leading = re.match(r"[ \t]*", before_cursor).group(0)

        indentation = leading
        code_before_cursor = before_cursor.rstrip()
        if code_before_cursor.endswith("{"):
            indentation += "    "
        elif code_before_cursor.lstrip().startswith("}"):
            indentation = indentation[:-4] if indentation.endswith("    ") else indentation

        self.text.insert("insert", "\n" + indentation)
        self._changed()
        return "break"

    def _handle_tab(self, _event=None):
        """Insert one four-space indentation unit instead of a wide literal tab."""
        self.text.insert("insert", "    ")
        self._changed()
        return "break"

    def _handle_shift_tab(self, _event=None):
        """Remove one indentation unit from the current line."""
        line_start = self.text.index("insert linestart")
        leading = self.text.get(line_start, f"{line_start} lineend")
        if leading.startswith("    "):
            self.text.delete(line_start, f"{line_start}+4c")
        elif leading.startswith("\t"):
            self.text.delete(line_start, f"{line_start}+1c")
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
            line_number = int(line)
            if line_number in self.breakpoints:
                self.line_numbers.create_oval(5, y + 5, 13, y + 13,
                                              fill=ACCENT, outline="")
            if line_number == self.current_line:
                self.line_numbers.create_polygon(15, y + 3, 23, y + 8, 15, y + 13,
                                                 fill="#8fc5a5", outline="")
            self.line_numbers.create_text(
                43, y, anchor="ne", text=line, fill=MUTED,
                font=("Consolas", 10)
            )
            index = self.text.index(f"{index}+1line")
            if self.text.compare(index, ">", "end-1c"):
                break

    def _highlight(self):
        source = self.text.get("1.0", "end-1c")
        for tag in ("keyword", "type", "builtin", "preprocessor", "string",
                    "comment", "number", "function"):
            self.text.tag_remove(tag, "1.0", "end")

        # Tokenize once so strings and comments take precedence over identifiers.
        for match in self.TOKEN_PATTERN.finditer(source):
            kind = match.lastgroup
            token = match.group(0)
            tag = kind
            if kind == "identifier":
                if token in self.KEYWORDS:
                    tag = "keyword"
                elif token in self.TYPE_WORDS:
                    tag = "type"
                elif token in self.BUILTINS:
                    tag = "builtin"
                elif re.match(r"\s*\(", source[match.end():]):
                    tag = "function"
                else:
                    continue
            start = f"1.0+{match.start()}c"
            end = f"1.0+{match.end()}c"
            self.text.tag_add(tag, start, end)

    def find_matches(self, query):
        self.text.tag_remove("search_match", "1.0", "end")
        self.text.tag_remove("search_current", "1.0", "end")
        if not query:
            return []
        matches = []
        start = "1.0"
        while True:
            pos = self.text.search(query, start, stopindex="end-1c", nocase=True)
            if not pos:
                break
            end = f"{pos}+{len(query)}c"
            matches.append((pos, end))
            self.text.tag_add("search_match", pos, end)
            start = end
        return matches

    def focus_match(self, start, end):
        self.text.tag_remove("search_current", "1.0", "end")
        self.text.tag_add("search_current", start, end)
        self.text.mark_set("insert", end)
        self.text.see(start)

    def clear_diagnostic(self):
        self.text.tag_remove("diagnostic_line", "1.0", "end")

    def go_to_line(self, line, column=1):
        line = max(1, min(int(line), int(self.text.index("end-1c").split(".")[0])))
        column = max(1, int(column or 1))
        self.clear_diagnostic()
        start = f"{line}.0"
        end = f"{line}.0 lineend"
        self.text.tag_add("diagnostic_line", start, end)
        target = f"{line}.{column - 1}"
        self.text.mark_set("insert", target)
        self.text.see(target)
        self.text.focus_set()


class FindReplaceDialog(tk.Toplevel):
    """Find and replace dialog with case-insensitive, wrap-around navigation."""

    def __init__(self, app, replace_mode=False):
        super().__init__(app.root)
        self.app = app
        self.editor = app.editor
        self.title("Find and Replace" if replace_mode else "Find")
        self.resizable(False, False)
        self.transient(app.root)
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.configure(bg=BG)
        frame = ttk.Frame(self, padding=18, style="Dialog.TFrame")
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Find").grid(row=0, column=0, sticky="w", pady=4)
        self.find_var = tk.StringVar()
        self.find_entry = ttk.Entry(frame, textvariable=self.find_var, width=32)
        self.find_entry.grid(row=0, column=1, columnspan=3, sticky="ew", pady=4)
        ttk.Label(frame, text="Replace").grid(row=1, column=0, sticky="w", pady=4)
        self.replace_var = tk.StringVar()
        self.replace_entry = ttk.Entry(frame, textvariable=self.replace_var, width=32)
        self.replace_entry.grid(row=1, column=1, columnspan=3, sticky="ew", pady=4)
        if not replace_mode:
            self.replace_entry.configure(state="disabled")

        self.status_var = tk.StringVar()
        ttk.Label(frame, textvariable=self.status_var).grid(
            row=2, column=0, columnspan=4, sticky="w", pady=6
        )
        ttk.Button(frame, text="Previous", command=lambda: self.navigate(-1)).grid(row=3, column=0, padx=2)
        ttk.Button(frame, text="Next", command=lambda: self.navigate(1)).grid(row=3, column=1, padx=2)
        self.replace_button = ttk.Button(frame, text="Replace", command=self.replace_one)
        self.replace_button.grid(row=3, column=2, padx=2)
        self.replace_all_button = ttk.Button(frame, text="Replace All", command=self.replace_all)
        self.replace_all_button.grid(row=3, column=3, padx=2)
        if not replace_mode:
            self.replace_button.configure(state="disabled")
            self.replace_all_button.configure(state="disabled")
        self.find_var.trace_add("write", self.refresh)
        self.find_entry.bind("<Return>", lambda _e: self.navigate(1))
        self.find_entry.bind("<Shift-Return>", lambda _e: self.navigate(-1))
        self.bind("<Escape>", lambda _e: self.close())
        self.find_entry.focus_set()
        self.refresh()

    def refresh(self, *_args):
        self.matches = self.editor.find_matches(self.find_var.get())
        self.status_var.set(f"{len(self.matches)} match(es)")

    def navigate(self, direction):
        if not self.find_var.get():
            return
        self.matches = self.editor.find_matches(self.find_var.get())
        if not self.matches:
            self.status_var.set("No matches")
            return
        cursor = self.editor.text.index("insert")
        if direction > 0:
            candidates = [i for i, (start, _end) in enumerate(self.matches)
                          if self.editor.text.compare(start, ">", cursor)]
            index = candidates[0] if candidates else 0
        else:
            candidates = [i for i, (start, _end) in enumerate(self.matches)
                          if self.editor.text.compare(start, "<", cursor)]
            index = candidates[-1] if candidates else len(self.matches) - 1
        start, end = self.matches[index]
        self.editor.focus_match(start, end)
        self.status_var.set(f"{index + 1} of {len(self.matches)} match(es)")

    def replace_one(self):
        query = self.find_var.get()
        if not query:
            return
        self.matches = self.editor.find_matches(query)
        if not self.matches:
            self.status_var.set("No matches")
            return
        cursor = self.editor.text.index("insert")
        target = next(
            ((start, end) for start, end in self.matches
             if self.editor.text.compare(start, ">=", cursor)),
            self.matches[0]
        )
        start, end = target
        self.editor.text.delete(start, end)
        self.editor.text.insert(start, self.replace_var.get())
        self.editor.text.mark_set("insert", f"{start}+{len(self.replace_var.get())}c")
        self.editor._changed()
        self.refresh()
        self.navigate(1)

    def replace_all(self):
        query = self.find_var.get()
        if not query:
            return
        matches = self.editor.find_matches(query)
        for start, end in reversed(matches):
            self.editor.text.delete(start, end)
            self.editor.text.insert(start, self.replace_var.get())
        self.editor._changed()
        self.status_var.set(f"Replaced {len(matches)} occurrence(s)")
        self.refresh()

    def close(self):
        self.editor.text.tag_remove("search_match", "1.0", "end")
        self.editor.text.tag_remove("search_current", "1.0", "end")
        self.app.find_dialog = None
        self.destroy()


class CppConsole:
    DIAGNOSTIC_PATTERN = re.compile(
        r"^(?P<path>.+?):(?P<line>\d+)(?::(?P<column>\d+))?:\s*"
        r"(?P<severity>fatal error|error|warning|note):"
    )

    def __init__(self, root):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("1320x820")
        self.root.minsize(980, 640)
        self.root.configure(bg=BG)
        self.project_root = None
        self.project_config = {}
        self.tree_paths = {}
        self.events = queue.Queue()
        self.compiler = self.find_compiler()
        self.process = None
        self._stdin_lock = threading.Lock()
        self._run_starting = False
        self._pending_stdin = []
        self.debugger = None
        self._debug_session_ref = None
        self._debug_cancel_event = threading.Event()
        self._closing = False
        self.debug_state = "Idle"
        self.tabs = {}
        self._active_tab = None
        self.current_file = None
        self.find_dialog = None
        self.diagnostics = {}
        self._compile_source_map = {}
        self._debug_tab_sources = {}
        self._debug_breakpoint_ids = {}
        self._debug_breakpoint_pending = set()
        self._interrupt_pending = False
        self._interrupt_command_sent = False
        self.cpp_standard = tk.StringVar(value="c++17")
        self.temp_dir = tempfile.mkdtemp(prefix="cpp_console_")
        self._build_ui()
        self._bind_shortcuts()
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

    def _dispatch_shortcut(self, callback):
        callback()
        return "break"

    @staticmethod
    def _shortcut_letter_from_event(event):
        """Resolve physical letter keys across English and non-English layouts."""
        # Tk reports a virtual key on some Windows builds and a scan code on
        # others. Accept both so Ctrl+S remains Ctrl+S under Thai layouts.
        virtual_keys = {
            78: "N", 79: "O", 70: "F", 72: "H",
            90: "Z", 89: "Y", 87: "W", 83: "S",
        }
        scan_codes = {
            16: "Q", 17: "W", 18: "E", 19: "R", 20: "T",
            21: "Y", 22: "U", 23: "I", 24: "O", 25: "P",
            30: "A", 31: "S", 32: "D", 33: "F", 34: "G",
            35: "H", 36: "J", 37: "K", 38: "L",
            44: "Z", 45: "X", 46: "C", 47: "V", 48: "B",
            49: "N", 50: "M",
        }
        keycode = getattr(event, "keycode", None)
        if keycode in virtual_keys:
            return virtual_keys[keycode]
        if keycode in scan_codes:
            return scan_codes[keycode]
        keysym_num = getattr(event, "keysym_num", 0)
        if isinstance(keysym_num, int) and 65 <= keysym_num <= 90:
            return chr(keysym_num)
        keysym = getattr(event, "keysym", "")
        if isinstance(keysym, str) and len(keysym) == 1 and keysym.isascii() and keysym.isalpha():
            return keysym.upper()
        return None

    def _bind_shortcuts(self):
        # Bind shortcuts globally so they work regardless of which widget has focus.
        # Use Windows virtual key codes for letter shortcuts: Tk keysym matching can
        # fail when the active keyboard layout is not English (for example, Thai).
        self.root.bind_all("<Control-KeyPress>", self._on_control_keypress, add="+")
        self.root.bind_all("<F5>", lambda _event: self._dispatch_shortcut(self.run_code), add="+")
        self.root.bind_all("<Shift-F5>", lambda _event: self._dispatch_shortcut(self.stop_code), add="+")

    def _on_control_keypress(self, event):
        shortcuts = {
            "N": self.new_file,
            "O": self.open_file,
            "F": lambda: self.show_find(False),
            "H": lambda: self.show_find(True),
            "Z": self._undo,
            "Y": self._redo,
            "W": self.close_active_tab,
        }
        letter = self._shortcut_letter_from_event(event)
        if letter == "S":
            callback = self.save_as if event.state & 0x0001 else self.save_file
        else:
            callback = shortcuts.get(letter)
        if callback is None:
            return None
        return self._dispatch_shortcut(callback)

    @property
    def editor(self):
        tab = self.tabs.get(self._active_tab)
        return tab["editor"] if tab else None

    @property
    def current_file(self):
        tab = self.tabs.get(self._active_tab)
        return tab["path"] if tab else None

    @current_file.setter
    def current_file(self, path):
        tab = self.tabs.get(self._active_tab)
        if tab:
            tab["path"] = path

    def _tab_display_name(self, path, fallback="Untitled.cpp"):
        if not path:
            return fallback
        absolute = os.path.abspath(path)
        if self.project_root and absolute.startswith(self.project_root + os.sep):
            return os.path.relpath(absolute, self.project_root)
        return os.path.basename(path)

    def _refresh_tab_title(self, tab_id):
        tab = self.tabs.get(tab_id)
        if not tab:
            return
        name = self._tab_display_name(tab["path"], tab["title"])
        marker = "● " if tab["dirty"] else ""
        self.editor_notebook.tab(tab_id, text=marker + name + "  ×")

    def _on_editor_changed(self, editor):
        editor.clear_diagnostic()
        for tab_id, tab in self.tabs.items():
            if tab["editor"] is editor:
                tab["dirty"] = True
                self._refresh_tab_title(tab_id)
                if tab_id == self._active_tab:
                    self.status.set("Modified — " + self._tab_display_name(tab["path"], tab["title"]))
                return

    def _on_tab_changed(self, _event=None):
        selected = self.editor_notebook.select()
        if not selected or selected not in self.tabs:
            return
        self._active_tab = selected
        tab = self.tabs[selected]
        self.filename_label.config(text=self._tab_display_name(tab["path"], tab["title"]))
        if self.find_dialog and self.find_dialog.winfo_exists():
            self.find_dialog.editor = tab["editor"]
        self.status.set("Editing " + self._tab_display_name(tab["path"], tab["title"]))

    def _new_tab(self, path=None, content="", title=None):
        frame = tk.Frame(self.editor_notebook, bg=SURFACE)
        editor = CodeEditor(frame, on_change=self._on_editor_changed,
                            on_breakpoint=self._toggle_breakpoint)
        editor.pack(fill="both", expand=True)
        editor.set_content(content)
        tab_id = str(frame)
        self.tabs[tab_id] = {
            "frame": frame,
            "editor": editor,
            "path": os.path.abspath(path) if path else None,
            "title": title or (os.path.basename(path) if path else "Untitled.cpp"),
            "dirty": False,
            "breakpoints": set(),
        }
        self.editor_notebook.add(frame, text=self._tab_display_name(path, title or "Untitled.cpp"))
        self.editor_notebook.select(frame)
        self._active_tab = tab_id
        self._refresh_tab_title(tab_id)
        self.filename_label.config(text=self._tab_display_name(path, title or "Untitled.cpp"))
        return tab_id

    def _on_tab_close_click(self, event):
        """Close a tab when the user clicks the trailing × area of its tab label."""
        try:
            tab_index = self.editor_notebook.index(f"@{event.x},{event.y}")
            bounds = self.editor_notebook.bbox(tab_index)
            if not bounds:
                return
            x, _y, width, _height = bounds
            if event.x >= x + width - 24:
                tab_id = self.editor_notebook.tabs()[tab_index]
                self.close_tab(tab_id)
                return "break"
        except (tk.TclError, IndexError):
            return
        return None

    def close_active_tab(self):
        if self._active_tab:
            self.close_tab(self._active_tab)
        return "break"

    def close_tab(self, tab_id):
        """Close one document, protecting unsaved edits from accidental loss."""
        tab = self.tabs.get(tab_id)
        if not tab:
            return False

        tab_index = self.editor_notebook.index(tab_id)
        if tab["dirty"]:
            choice = messagebox.askyesnocancel(
                "Unsaved changes",
                f"Save changes to {self._tab_display_name(tab['path'], tab['title'])} before closing?"
            )
            if choice is None:
                return False
            if choice and not self._save_tab(tab_id, save_as_if_needed=True):
                return False

        self.editor_notebook.forget(tab_id)
        tab["frame"].destroy()
        del self.tabs[tab_id]

        if not self.tabs:
            self._active_tab = None
            self._new_tab(content="", title="Untitled.cpp")
        else:
            remaining = self.editor_notebook.tabs()
            next_index = min(tab_index, len(remaining) - 1)
            self.editor_notebook.select(remaining[next_index])
            self._active_tab = remaining[next_index]
            self._on_tab_changed()

        if self.find_dialog and self.find_dialog.winfo_exists():
            active = self.editor
            if active:
                self.find_dialog.editor = active
            else:
                self.find_dialog.close()
        self.status.set("Closed tab")
        return True

    def _find_tab_for_path(self, path):
        if not path:
            return None
        target = os.path.normcase(os.path.abspath(path))
        for tab_id, tab in self.tabs.items():
            if tab["path"] and os.path.normcase(os.path.abspath(tab["path"])) == target:
                return tab_id
        return None

    def _save_tab(self, tab_id, save_as_if_needed=False):
        tab = self.tabs.get(tab_id)
        if not tab:
            return False
        path = tab["path"]
        if not path and not save_as_if_needed:
            return False
        if not path:
            path = filedialog.asksaveasfilename(
                defaultextension=".cpp",
                filetypes=[("C++ source/header", "*.cpp *.cc *.cxx *.h *.hpp *.hh"),
                           ("All files", "*.*")]
            )
            if not path:
                return False
            tab["path"] = os.path.abspath(path)
        try:
            with open(tab["path"], "w", encoding="utf-8", newline="\n") as file:
                file.write(tab["editor"].text.get("1.0", "end-1c"))
            tab["dirty"] = False
            tab["editor"].text.edit_modified(False)
            self._refresh_tab_title(tab_id)
            if tab_id == self._active_tab:
                self.filename_label.config(text=self._tab_display_name(tab["path"], tab["title"]))
            if self.project_root and os.path.abspath(tab["path"]).startswith(self.project_root + os.sep):
                self.refresh_project_tree()
            self.status.set("Saved " + tab["path"])
            return True
        except OSError as error:
            messagebox.showerror("Save failed", str(error))
            return False

    def save_all_tabs(self):
        for tab_id, tab in list(self.tabs.items()):
            if tab["dirty"]:
                if not self._save_tab(tab_id, save_as_if_needed=True):
                    return False
        return True

    def _undo(self, _event=None):
        try:
            self.editor.text.edit_undo()
        except tk.TclError:
            pass
        return "break"

    def _redo(self, _event=None):
        try:
            self.editor.text.edit_redo()
        except tk.TclError:
            pass
        return "break"

    def show_find(self, replace_mode=False):
        if self.find_dialog and self.find_dialog.winfo_exists():
            self.find_dialog.lift()
            if replace_mode:
                self.find_dialog.replace_entry.configure(state="normal")
                self.find_dialog.replace_button.configure(state="normal")
                self.find_dialog.replace_all_button.configure(state="normal")
                self.find_dialog.replace_entry.focus_set()
            else:
                self.find_dialog.find_entry.focus_set()
            return
        self.find_dialog = FindReplaceDialog(self, replace_mode)

    def _standard_changed(self, _event=None):
        if self.project_root:
            self._write_project_config()
        self.status.set(f"C++ standard set to {self.cpp_standard.get()}")

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 9), background=BG, foreground=TEXT)
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED)
        style.configure("TButton", background=BG, foreground=TEXT, borderwidth=0, padding=(12, 8), relief="flat", focusthickness=0)
        style.map("TButton", background=[("active", SURFACE_RAISED), ("pressed", SURFACE)], foreground=[("disabled", "#555862"), ("active", TEXT)])
        style.configure("Run.TButton", background=ACCENT, foreground=BG, padding=(15, 8), borderwidth=0, font=("Segoe UI", 9))
        style.map("Run.TButton", background=[("active", "#d6b982"), ("pressed", "#b8955a")], foreground=[("active", BG)])
        style.configure("TEntry", fieldbackground=SURFACE, foreground=TEXT, insertcolor=ACCENT, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, padding=8, relief="flat")
        style.map("TEntry", bordercolor=[("focus", ACCENT)])
        style.configure("TCombobox", fieldbackground=SURFACE, background=SURFACE, foreground=TEXT, arrowcolor=MUTED, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, padding=6, relief="flat")
        style.map("TCombobox", fieldbackground=[("readonly", SURFACE)], foreground=[("readonly", TEXT)], bordercolor=[("focus", ACCENT)])
        style.configure("Vertical.TScrollbar", background=SURFACE, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED, width=7, relief="flat")
        style.configure("Horizontal.TScrollbar", background=SURFACE, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED, width=7, relief="flat")
        style.configure("TPanedwindow", background=BG, sashwidth=5, sashrelief="flat")
        style.configure("Dialog.TFrame", background=BG)
        style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE,
                        foreground=TEXT, borderwidth=0, rowheight=27,
                        font=("Segoe UI", 9))
        style.map("Treeview", background=[("selected", "#393329")],
                  foreground=[("selected", TEXT)])
        style.configure("Treeview.Heading", background=BG, foreground=MUTED,
                        relief="flat", font=("Segoe UI", 8))
        style.configure("TNotebook", background=SURFACE, borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background=BG, foreground=MUTED,
                        padding=(14, 8), borderwidth=0, font=("Segoe UI", 9))
        style.map("TNotebook.Tab",
                  background=[("selected", EDITOR_BG), ("active", SURFACE_RAISED)],
                  foreground=[("selected", TEXT), ("active", TEXT)])

        header = ttk.Frame(self.root, padding=(20, 16, 20, 10))
        header.pack(fill="x")
        ttk.Label(header, text="C++ CONSOLE", font=("Segoe UI", 10)).pack(side="left")
        self.compiler_status = ttk.Label(header, text=self.compiler_text(), style="Muted.TLabel")
        self.compiler_status.pack(side="right")
        ttk.Label(header, text="STANDARD", style="Muted.TLabel").pack(side="right", padx=(18, 8))
        self.standard_selector = ttk.Combobox(header, textvariable=self.cpp_standard, values=("c++17", "c++20", "c++23"), state="readonly", width=8)
        self.standard_selector.pack(side="right")
        self.standard_selector.bind("<<ComboboxSelected>>", self._standard_changed)

        toolbar = ttk.Frame(self.root, padding=(16, 2, 16, 10))
        toolbar.pack(fill="x")
        workspace_group = ttk.Frame(toolbar)
        workspace_group.pack(side="left", fill="x", expand=True)
        ttk.Label(workspace_group, text="WORKSPACE", style="Muted.TLabel",
                  font=("Segoe UI", 8)).pack(anchor="w", pady=(0, 5))
        workspace_actions = ttk.Frame(workspace_group)
        workspace_actions.pack(anchor="w")
        for label, command in [("New Project", self.create_project), ("Open Project", self.open_project),
                               ("New File", self.new_project_file), ("New", self.new_file),
                               ("Open", self.open_file), ("Save", self.save_file), ("Save As", self.save_as),
                               ("Save All", self.save_all_tabs), ("Project Settings", self.open_project_settings),
                               ("Close Tab", self.close_active_tab)]:
            ttk.Button(workspace_actions, text=label, command=command).pack(side="left", padx=(0, 4))
        execution_group = ttk.Frame(toolbar)
        execution_group.pack(side="right", padx=(12, 0))
        ttk.Label(execution_group, text="EXECUTION", style="Muted.TLabel",
                  font=("Segoe UI", 8)).pack(anchor="e", pady=(0, 5))
        execution_actions = ttk.Frame(execution_group)
        execution_actions.pack(anchor="e")
        ttk.Button(execution_actions, text="Stop", command=self.stop_code).pack(side="right")
        ttk.Button(execution_actions, text="Run", style="Run.TButton",
                   command=self.run_code).pack(side="right", padx=(0, 6))

        debug_toolbar = tk.Frame(self.root, bg=SURFACE, padx=14, pady=8,
                                 highlightthickness=1, highlightbackground=BORDER)
        debug_toolbar.pack(fill="x", padx=16, pady=(0, 10))
        tk.Label(debug_toolbar, text="DEBUG", bg=SURFACE, fg=MUTED,
                 font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 12))
        self.debug_build_button = ttk.Button(debug_toolbar, text="Build & Debug",
                                             style="Run.TButton", command=self.build_and_debug)
        self.debug_build_button.pack(side="left", padx=(0, 5))
        self.debug_continue_button = ttk.Button(debug_toolbar, text="Continue",
                                                 command=self.continue_debug, state="disabled")
        self.debug_continue_button.pack(side="left", padx=(0, 5))
        self.debug_interrupt_button = ttk.Button(debug_toolbar, text="Interrupt",
                                                 command=self.interrupt_debug, state="disabled")
        self.debug_interrupt_button.pack(side="left", padx=(0, 5))
        self.debug_step_into_button = ttk.Button(debug_toolbar, text="Step Into",
                                                 command=lambda: self.step_debug("step_into"), state="disabled")
        self.debug_step_into_button.pack(side="left", padx=(0, 5))
        self.debug_step_over_button = ttk.Button(debug_toolbar, text="Step Over",
                                                 command=lambda: self.step_debug("step_over"), state="disabled")
        self.debug_step_over_button.pack(side="left", padx=(0, 5))
        self.debug_step_out_button = ttk.Button(debug_toolbar, text="Step Out",
                                                command=lambda: self.step_debug("step_out"), state="disabled")
        self.debug_step_out_button.pack(side="left", padx=(0, 5))
        self.debug_stop_button = ttk.Button(debug_toolbar, text="Stop Debugging",
                                            command=self.stop_debugging, state="disabled")
        self.debug_stop_button.pack(side="left", padx=(8, 5))
        self.debug_state_label = tk.Label(
            debug_toolbar, text="IDLE", bg=SURFACE, fg=MUTED,
            font=("Segoe UI", 8, "bold"), padx=12, pady=5
        )
        self.debug_state_label.pack(side="right")

        split = ttk.Panedwindow(self.root, orient="horizontal")
        split.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        project_frame = tk.Frame(split, bg=SURFACE, padx=10, pady=12, highlightthickness=1, highlightbackground=BORDER)
        tk.Label(project_frame, text="PROJECT", bg=SURFACE, fg=MUTED,
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(0, 9))
        self.project_tree = ttk.Treeview(project_frame, show="tree", selectmode="browse")
        self.project_tree.pack(fill="both", expand=True)
        self.project_tree.bind("<Double-1>", self._on_project_tree_open)
        self.project_tree.bind("<Button-3>", self._show_project_context_menu)
        self.project_name_label = tk.Label(project_frame, text="No project", bg=SURFACE,
                                           fg=MUTED, font=("Segoe UI", 8))
        project_actions = tk.Frame(project_frame, bg=SURFACE)
        project_actions.pack(fill="x", pady=(8, 0))
        for label, command in (("+ File", self.new_project_file), ("+ Folder", self.new_project_folder),
                               ("Rename", self.rename_project_item), ("Delete", self.delete_project_item),
                               ("Refresh", self.refresh_project_tree)):
            ttk.Button(project_actions, text=label, command=command, padding=(5, 5)).pack(
                side="left", fill="x", expand=True, padx=(0, 3))
        self.project_name_label.pack(anchor="w", pady=(8, 0))
        split.add(project_frame, weight=1)
        work_area = ttk.Panedwindow(split, orient="vertical")
        split.add(work_area, weight=4)
        editor_frame = tk.Frame(work_area, bg=SURFACE, padx=15, pady=13, highlightthickness=1, highlightbackground=BORDER)
        editor_top = tk.Frame(editor_frame, bg=SURFACE)
        editor_top.pack(fill="x", pady=(0, 10))
        tk.Label(editor_top, text="SOURCE", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).pack(side="left")
        self.filename_label = tk.Label(editor_top, text="Untitled.cpp", bg=SURFACE, fg=MUTED, font=("Segoe UI", 9))
        self.filename_label.pack(side="right")
        self.editor_notebook = ttk.Notebook(editor_frame)
        self.editor_notebook.pack(fill="both", expand=True)
        self.editor_notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.editor_notebook.bind("<Button-1>", self._on_tab_close_click, add="+")
        self._new_tab(content=STARTER_CODE, title="Untitled.cpp")
        work_area.add(editor_frame, weight=4)

        terminal_frame = tk.Frame(work_area, bg=SURFACE, padx=15, pady=13, highlightthickness=1, highlightbackground=BORDER)
        terminal_top = tk.Frame(terminal_frame, bg=SURFACE)
        terminal_top.pack(fill="x", pady=(0, 9))
        tk.Label(terminal_top, text="OUTPUT", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).pack(side="left")
        ttk.Button(terminal_top, text="Clear", command=self.clear_output).pack(side="right")
        output_frame = tk.Frame(terminal_frame, bg=EDITOR_BG)
        output_frame.pack(fill="both", expand=True)
        self.output = tk.Text(output_frame, height=9, state="disabled", wrap="word",
                              font=("Consolas", 10), bg=EDITOR_BG, fg=TEXT,
                              insertbackground=ACCENT, relief="flat", padx=12,
                              pady=10, borderwidth=0)
        output_scroll = ttk.Scrollbar(output_frame, orient="vertical",
                                      command=self.output.yview)
        self.output.configure(yscrollcommand=output_scroll.set)
        self.output.tag_configure("diagnostic", underline=True)
        self.output.pack(side="left", fill="both", expand=True)
        output_scroll.pack(side="right", fill="y")
        input_row = tk.Frame(terminal_frame, bg=SURFACE)
        input_row.pack(fill="x", pady=(9, 0))
        self.stdin_label = tk.Label(input_row, text="INPUT (RUN)", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8))
        self.stdin_label.pack(side="left", padx=(0, 10))
        self.stdin_entry = ttk.Entry(input_row)
        self.stdin_entry.pack(side="left", fill="x", expand=True)
        self.stdin_entry.bind("<Return>", self.send_input)
        ttk.Button(input_row, text="Send", command=self.send_input).pack(side="left", padx=(8, 0))
        work_area.add(terminal_frame, weight=2)

        self.status = tk.StringVar(value="Ready")
        status_bar = tk.Frame(self.root, bg=BG, padx=20, pady=7)
        status_bar.pack(fill="x")
        tk.Frame(status_bar, bg=BORDER, height=1).pack(fill="x", pady=(0, 7))
        tk.Label(status_bar, textvariable=self.status, anchor="w", bg=BG, fg=MUTED, font=("Segoe UI", 8)).pack(fill="x")

        if not self.compiler:
            self.write_output("[Setup] No C++ compiler detected. Install MinGW-w64 (g++) or LLVM (clang++) and add its bin directory to PATH.\n")

    def create_project(self):
        parent = filedialog.askdirectory(title="Choose a location for the new project")
        if not parent:
            return
        name = simpledialog.askstring("New Project", "Project name:")
        if not name or not name.strip():
            return
        name = name.strip()
        root = os.path.join(parent, name)
        try:
            os.makedirs(os.path.join(root, "src"), exist_ok=True)
            os.makedirs(os.path.join(root, "include"), exist_ok=True)
            main_path = os.path.join(root, "src", "main.cpp")
            if not os.path.exists(main_path):
                with open(main_path, "w", encoding="utf-8") as file:
                    file.write(STARTER_CODE)
            if not self._confirm_workspace_change():
                return
            self.project_root = root
            self.project_config = self.default_project_config(name)
            self._write_project_config()
            self._refresh_compiler()
            self._close_all_tabs_without_prompt()
            self._load_file(main_path)
            self.refresh_project_tree()
            self.project_name_label.config(text=name)
            self.status.set("Created project: " + name)
        except OSError as error:
            messagebox.showerror("Project creation failed", str(error))

    def open_project(self):
        root = filedialog.askdirectory(title="Open C++ project folder")
        if not root:
            return
        if not self._confirm_workspace_change():
            return
        self._close_all_tabs_without_prompt()
        self.project_root = os.path.abspath(root)
        config_path = os.path.join(root, "cppconsole.json")
        try:
            if os.path.isfile(config_path):
                with open(config_path, "r", encoding="utf-8") as file:
                    loaded_config = json.load(file)
                if not isinstance(loaded_config, dict):
                    raise ValueError("Project settings must be a JSON object.")
                self.project_config = self.default_project_config(os.path.basename(root))
                self.project_config.update(loaded_config)
            else:
                self.project_config = self.default_project_config(os.path.basename(root))
            self._normalize_project_config()
            self.cpp_standard.set(self.project_config["standard"])
            self._refresh_compiler()
            self._write_project_config()
            self.project_name_label.config(text=self.project_config.get("name", os.path.basename(root)))
            self.refresh_project_tree()
            source_dir = self._project_directory("source_dir")
            candidates = []
            if source_dir and os.path.isdir(source_dir):
                for folder, _dirs, files in os.walk(source_dir):
                    candidates.extend(os.path.join(folder, n) for n in files
                                      if n.lower().endswith((".cpp", ".cc", ".cxx")))
            if candidates:
                self._load_file(sorted(candidates)[0])
            else:
                self._new_tab(content="", title="No source file selected")
            self.status.set("Opened project: " + root)
        except (OSError, ValueError) as error:
            messagebox.showerror("Open project failed", str(error))

    @staticmethod
    def default_project_config(name):
        return {"name": name, "standard": "c++17", "source_dir": "src",
                "include_dir": "include", "compiler": "", "compiler_flags": ""}

    def _normalize_project_config(self):
        defaults = self.default_project_config(
            self.project_config.get("name", os.path.basename(self.project_root or "Project")))
        for key, value in defaults.items():
            self.project_config.setdefault(key, value)
        if self.project_config.get("standard") not in ("c++17", "c++20", "c++23"):
            self.project_config["standard"] = "c++17"
        for key in ("source_dir", "include_dir", "compiler", "compiler_flags"):
            value = self.project_config.get(key, "")
            self.project_config[key] = value.strip() if isinstance(value, str) else ""

    def _write_project_config(self):
        if not self.project_root:
            return
        self.project_config["standard"] = self.cpp_standard.get()
        with open(os.path.join(self.project_root, "cppconsole.json"), "w", encoding="utf-8") as file:
            json.dump(self.project_config, file, indent=4)

    def _refresh_compiler(self):
        configured = self.project_config.get("compiler", "").strip() if self.project_root else ""
        if configured:
            candidate = configured if os.path.isabs(configured) else os.path.join(self.project_root, configured)
            self.compiler = os.path.abspath(candidate) if os.path.isfile(candidate) else None
        else:
            self.compiler = self.find_compiler()
        if hasattr(self, "compiler_status"):
            self.compiler_status.config(text=self.compiler_text())

    def _project_directory(self, setting):
        value = self.project_config.get(setting, "")
        if not value:
            return None
        return os.path.abspath(value if os.path.isabs(value) else os.path.join(self.project_root, value))

    @staticmethod
    def parse_compiler_flags(flags, windows=None):
        if windows is None:
            windows = os.name == "nt"
        # POSIX-style tokenization removes grouping quotes while preserving
        # backslashes in quoted Windows paths (e.g. "C:\\Program Files\\SDK").
        return shlex.split(flags, posix=True)

    def open_project_settings(self):
        if not self.project_root:
            messagebox.showinfo("No project", "Create or open a project first.")
            return
        ProjectSettingsDialog(self)

    def refresh_project_tree(self):
        self.project_tree.delete(*self.project_tree.get_children())
        self.tree_paths = {}
        if not self.project_root:
            return
        root_node = self.project_tree.insert("", "end",
            text=self.project_config.get("name", os.path.basename(self.project_root)), open=True)
        self.tree_paths[root_node] = self.project_root
        ignored = {"build", ".git", "__pycache__"}
        for name in sorted(os.listdir(self.project_root), key=str.casefold):
            if name == "cppconsole.json" or name in ignored or name.startswith("."):
                continue
            path = os.path.join(self.project_root, name)
            node = self.project_tree.insert(root_node, "end", text=name,
                                            open=os.path.isdir(path))
            self.tree_paths[node] = path
            if os.path.isdir(path):
                self._populate_project_tree(node, path)

    def _populate_project_tree(self, parent, folder):
        ignored = {"build", ".git", "__pycache__"}
        for name in sorted(os.listdir(folder), key=str.casefold):
            if name in ignored or name.startswith("."):
                continue
            path = os.path.join(folder, name)
            node = self.project_tree.insert(parent, "end", text=name,
                                            open=os.path.isdir(path))
            self.tree_paths[node] = path
            if os.path.isdir(path):
                self._populate_project_tree(node, path)

    def _selected_project_path(self):
        selection = self.project_tree.selection()
        return self.tree_paths.get(selection[0]) if selection else self.project_root

    def _is_inside_project(self, path):
        if not self.project_root:
            return False
        try:
            root = os.path.normcase(os.path.abspath(self.project_root))
            target = os.path.normcase(os.path.abspath(path))
            return os.path.commonpath([target, root]) == root
        except ValueError:
            return False

    def _project_target_directory(self):
        selected = self._selected_project_path()
        if selected and os.path.isdir(selected):
            return selected
        if selected:
            return os.path.dirname(selected)
        return self.project_root

    def new_project_folder(self):
        if not self.project_root:
            messagebox.showinfo("No project", "Create or open a project first.")
            return
        parent = self._project_target_directory()
        name = simpledialog.askstring("New Folder", "Folder name:")
        if not name:
            return
        name = name.strip()
        if not name or name in (".", "..") or os.path.basename(name) != name:
            messagebox.showwarning("Invalid folder name", "Enter a folder name without a path.")
            return
        path = os.path.join(parent, name)
        if os.path.exists(path):
            messagebox.showwarning("Already exists", "A file or folder with that name already exists.")
            return
        try:
            os.makedirs(path)
            self.refresh_project_tree()
            self.status.set("Created folder " + path)
        except OSError as error:
            messagebox.showerror("Create folder failed", str(error))

    def rename_project_item(self):
        if not self.project_root:
            messagebox.showinfo("No project", "Create or open a project first.")
            return
        old_path = self._selected_project_path()
        if not old_path or os.path.abspath(old_path) == self.project_root:
            messagebox.showinfo("Rename", "Select a file or folder inside the project.")
            return
        old_name = os.path.basename(old_path)
        new_name = simpledialog.askstring("Rename", "New name:", initialvalue=old_name)
        if not new_name:
            return
        new_name = new_name.strip()
        if not new_name or new_name in (".", "..") or os.path.basename(new_name) != new_name:
            messagebox.showwarning("Invalid name", "Enter a name without a path.")
            return
        new_path = os.path.join(os.path.dirname(old_path), new_name)
        if os.path.normcase(new_path) == os.path.normcase(old_path):
            return
        if os.path.exists(new_path):
            messagebox.showwarning("Already exists", "A file or folder with that name already exists.")
            return
        try:
            os.rename(old_path, new_path)
            for tab in self.tabs.values():
                tab_path = tab.get("path")
                if tab_path and self._is_path_inside(tab_path, old_path):
                    relative = os.path.relpath(tab_path, old_path)
                    tab["path"] = new_path if relative == "." else os.path.join(new_path, relative)
            self.refresh_project_tree()
            self._refresh_all_tab_titles()
            self.status.set("Renamed to " + new_name)
        except OSError as error:
            messagebox.showerror("Rename failed", str(error))

    @staticmethod
    def _is_path_inside(path, parent):
        try:
            return os.path.commonpath([os.path.abspath(path), os.path.abspath(parent)]) == os.path.abspath(parent)
        except ValueError:
            return False

    def _refresh_all_tab_titles(self):
        for tab_id in self.tabs:
            self._refresh_tab_title(tab_id)
        if self._active_tab in self.tabs:
            tab = self.tabs[self._active_tab]
            self.filename_label.config(text=self._tab_display_name(tab["path"], tab["title"]))

    def delete_project_item(self):
        if not self.project_root:
            messagebox.showinfo("No project", "Create or open a project first.")
            return
        path = self._selected_project_path()
        if not path or os.path.abspath(path) == self.project_root:
            messagebox.showinfo("Delete", "Select a file or folder inside the project.")
            return
        if not self._is_inside_project(path):
            messagebox.showwarning("Delete", "The selected item is outside this project.")
            return
        affected = [tab for tab in self.tabs.values()
                    if tab.get("path") and self._is_path_inside(tab["path"], path)]
        if affected:
            messagebox.showwarning(
                "Item is open",
                "Close the file(s) inside this item before deleting it. This protects unsaved editor content."
            )
            return
        label = os.path.basename(path)
        if not messagebox.askyesno("Delete", f"Delete '{label}'? This cannot be undone."):
            return
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            self.refresh_project_tree()
            self.status.set("Deleted " + label)
        except OSError as error:
            messagebox.showerror("Delete failed", str(error))

    def _show_project_context_menu(self, event):
        if not self.project_root:
            return
        item = self.project_tree.identify_row(event.y)
        if item:
            self.project_tree.selection_set(item)
            self.project_tree.focus(item)
        menu = tk.Menu(self.root, tearoff=False, bg=SURFACE, fg=TEXT,
                       activebackground=SURFACE_RAISED, activeforeground=TEXT)
        menu.add_command(label="New File", command=self.new_project_file)
        menu.add_command(label="New Folder", command=self.new_project_folder)
        menu.add_separator()
        menu.add_command(label="Rename", command=self.rename_project_item,
                         state="normal" if item else "disabled")
        menu.add_command(label="Delete", command=self.delete_project_item,
                         state="normal" if item else "disabled")
        menu.add_separator()
        menu.add_command(label="Refresh", command=self.refresh_project_tree)
        menu.tk_popup(event.x_root, event.y_root)


    def _on_project_tree_open(self, _event=None):
        selection = self.project_tree.selection()
        if not selection:
            return
        path = self.tree_paths.get(selection[0])
        if path and os.path.isfile(path) and path.lower().endswith(
                (".cpp", ".cc", ".cxx", ".h", ".hpp", ".hh")):
            self._load_file(path)

    def _confirm_workspace_change(self):
        dirty_tabs = [tab for tab in self.tabs.values() if tab["dirty"]]
        if not dirty_tabs:
            return True
        choice = messagebox.askyesnocancel(
            "Unsaved changes",
            f"{len(dirty_tabs)} file(s) have unsaved changes. Save all before switching workspace?"
        )
        if choice is None:
            return False
        if choice:
            return self.save_all_tabs()
        return True

    def _close_all_tabs_without_prompt(self):
        for tab_id, tab in list(self.tabs.items()):
            try:
                self.editor_notebook.forget(tab_id)
                tab["frame"].destroy()
            except tk.TclError:
                pass
        self.tabs.clear()
        self._active_tab = None

    def _load_file(self, path):
        try:
            absolute = os.path.abspath(path)
            existing = self._find_tab_for_path(absolute)
            if existing:
                self.editor_notebook.select(existing)
                self._active_tab = existing
                self._on_tab_changed()
                return
            with open(absolute, "r", encoding="utf-8") as file:
                data = file.read()
            self._new_tab(path=absolute, content=data)
            self.status.set("Opened " + absolute)
        except OSError as error:
            messagebox.showerror("Open failed", str(error))

    def new_project_file(self):
        if not self.project_root:
            messagebox.showinfo("No project", "Create or open a project first.")
            return
        initial_dir = self._project_target_directory() or os.path.join(self.project_root, "src")
        path = filedialog.asksaveasfilename(title="Create project source/header",
            initialdir=initial_dir, defaultextension=".cpp",
            filetypes=[("C++ source", "*.cpp *.cc *.cxx"), ("C++ header", "*.h *.hpp *.hh")])
        if not path:
            return
        path = os.path.abspath(path)
        if not self._is_inside_project(path):
            messagebox.showwarning("Project files", "Create files inside the project folder.")
            return
        if os.path.exists(path):
            messagebox.showwarning("File exists", "That file already exists.")
            return
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as file:
                file.write("// " + os.path.basename(path) + "\n")
            self.refresh_project_tree()
            self._load_file(path)
        except OSError as error:
            messagebox.showerror("Create file failed", str(error))

    def compiler_text(self):
        return f"Compiler: {os.path.basename(self.compiler)}" if self.compiler else "Compiler: not found"

    @classmethod
    def parse_diagnostic_line(cls, line):
        match = cls.DIAGNOSTIC_PATTERN.match(line.rstrip("\r\n"))
        if not match:
            return None
        return {
            "path": match.group("path").strip(),
            "line": int(match.group("line")),
            "column": int(match.group("column") or 1),
            "severity": match.group("severity"),
        }

    def write_output(self, text):
        self.output.configure(state="normal")
        for chunk in text.splitlines(keepends=True):
            start = self.output.index("end-1c")
            self.output.insert("end", chunk)
            diagnostic = self.parse_diagnostic_line(chunk)
            if diagnostic:
                tag = f"diagnostic_{len(self.diagnostics)}"
                self.diagnostics[tag] = diagnostic
                end = self.output.index("end-1c")
                self.output.tag_add(tag, start, end)
                severity_color = "#e08a80" if "error" in diagnostic["severity"] else "#d6b86e"
                self.output.tag_configure(tag, foreground=severity_color, underline=True)
                self.output.tag_bind(
                    tag, "<Button-1>",
                    lambda _event, item=diagnostic: self._navigate_to_diagnostic(item)
                )
                self.output.tag_bind(tag, "<Enter>", lambda _event: self.output.configure(cursor="hand2"))
                self.output.tag_bind(tag, "<Leave>", lambda _event: self.output.configure(cursor=""))
        self.output.see("end")
        self.output.configure(state="disabled")

    def clear_output(self):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")
        self.diagnostics.clear()

    def _navigate_to_diagnostic(self, diagnostic):
        path = diagnostic["path"]
        if not os.path.isabs(path):
            base = self.project_root or os.getcwd()
            path = os.path.abspath(os.path.join(base, path))
        else:
            path = os.path.abspath(path)

        key = os.path.normcase(path)
        mapped_tab = self._compile_source_map.get(key)
        if mapped_tab and mapped_tab in self.tabs:
            self.editor_notebook.select(mapped_tab)
            self._on_tab_changed()
        elif os.path.isfile(path):
            self._load_file(path)
        else:
            messagebox.showwarning(
                "Source location unavailable",
                f"Could not find the source file for this diagnostic:\n{path}"
            )
            return "break"

        editor = self.editor
        if editor:
            editor.go_to_line(diagnostic["line"], diagnostic["column"])
            self.status.set(
                f"{diagnostic['severity'].capitalize()} at {os.path.basename(path)}:"
                f"{diagnostic['line']}:{diagnostic['column']}"
            )
        return "break"

    def new_file(self):
        self._new_tab(content=STARTER_CODE, title="Untitled.cpp")
        self.status.set("Created new file")

    def open_file(self):
        path = filedialog.askopenfilename(
            filetypes=[("C++ source/header", "*.cpp *.cc *.cxx *.h *.hpp *.hh"),
                       ("All files", "*.*")]
        )
        if not path:
            return
        if self.project_root and not os.path.abspath(path).startswith(self.project_root + os.sep):
            self.project_root = None
            self.project_config = {}
            self.compiler = self.find_compiler()
            self.compiler_status.config(text=self.compiler_text())
            self.project_name_label.config(text="No project")
            self.project_tree.delete(*self.project_tree.get_children())
            self.tree_paths.clear()
        self._load_file(path)

    def save_file(self):
        if not self._active_tab:
            return False
        return self._save_tab(self._active_tab, save_as_if_needed=True)

    def save_as(self):
        if not self._active_tab:
            return False
        tab = self.tabs[self._active_tab]
        path = filedialog.asksaveasfilename(
            defaultextension=".cpp",
            initialfile=os.path.basename(tab["path"]) if tab["path"] else tab["title"],
            filetypes=[("C++ source/header", "*.cpp *.cc *.cxx *.h *.hpp *.hh"),
                       ("All files", "*.*")]
        )
        if not path:
            return False
        tab["path"] = os.path.abspath(path)
        return self._save_tab(self._active_tab, save_as_if_needed=False)

    def _reset_interrupt_request(self):
        self._interrupt_pending = False
        self._interrupt_command_sent = False
        if hasattr(self, "debug_interrupt_button"):
            available = self.debug_state in ("Starting", "Running")
            self.debug_interrupt_button.configure(
                text="Interrupt",
                state="normal" if available else "disabled"
            )

    def _send_interrupt_command(self):
        if (not self.debugger or self.debug_state != "Running"
                or self._interrupt_command_sent):
            return False
        token = self.debugger.interrupt()
        if not token:
            self._reset_interrupt_request()
            self.write_output("[Debugger] Could not send interrupt command to GDB.\n")
            self.status.set("Debugger: interrupt failed")
            return False
        self._interrupt_command_sent = True
        self.debug_interrupt_button.configure(text="Interrupting…", state="disabled")
        self.status.set("Debugger: interrupt requested")
        return True

    def _set_debug_state(self, state):
        self.debug_state = state
        if hasattr(self, "stdin_label"):
            self.stdin_label.configure(
                text="INPUT (DEBUG CONSOLE)" if state in ("Starting", "Running", "Paused", "Stopping")
                else "INPUT (RUN)"
            )
        if state == "Running" and self._interrupt_pending and not self._interrupt_command_sent:
            self._send_interrupt_command()
        elif state in ("Paused", "Exited", "Error", "Idle", "Stopping"):
            self._reset_interrupt_request()

        active = state in ("Building", "Starting", "Running", "Paused", "Stopping")
        session_finishing = state == "Error" and self.debugger is not None
        self.debug_build_button.configure(
            state="disabled" if active or session_finishing else "normal"
        )
        self.debug_continue_button.configure(state="normal" if state == "Paused" else "disabled")
        for button in (self.debug_step_into_button, self.debug_step_over_button,
                       self.debug_step_out_button):
            button.configure(state="normal" if state == "Paused" else "disabled")
        interrupt_available = state in ("Starting", "Running") and not self._interrupt_pending
        self.debug_interrupt_button.configure(
            state="normal" if interrupt_available else "disabled",
            text="Interrupt" if not self._interrupt_pending else "Interrupting…"
        )
        self.debug_stop_button.configure(
            state="normal" if state in ("Starting", "Running", "Paused", "Stopping") else "disabled"
        )
        state_colors = {
            "Running": "#8fc5a5", "Paused": ACCENT, "Error": "#d98b83",
            "Exited": MUTED, "Idle": MUTED, "Building": "#9eafc8",
            "Starting": "#9eafc8", "Stopping": "#d6b982",
        }
        self.debug_state_label.configure(text=state.upper(), fg=state_colors.get(state, MUTED))
        self.status.set("Debugger: " + state)

    @staticmethod
    def _breakpoint_key(source_path, line):
        return (os.path.normcase(os.path.abspath(source_path)), int(line))

    def _toggle_breakpoint(self, editor, line):
        tab_id = next((key for key, tab in self.tabs.items()
                       if tab["editor"] is editor), None)
        if not tab_id:
            return
        if self.debug_state in ("Building", "Starting", "Running", "Stopping"):
            self.status.set("Pause or stop debugging before changing breakpoints")
            return
        tab = self.tabs[tab_id]
        lines = tab["breakpoints"]
        source_path = self._debug_tab_sources.get(tab_id)
        if self.debug_state == "Paused" and not source_path:
            self.status.set("This file is not part of the active debug target")
            return
        key = self._breakpoint_key(source_path, line) if source_path else None
        if line in lines:
            if self.debug_state == "Paused" and source_path:
                if key in self._debug_breakpoint_pending:
                    self.status.set("Breakpoint update is still pending")
                    return
                number = self._debug_breakpoint_ids.get(key)
                if number and self.debugger:
                    self._debug_breakpoint_pending.add(key)
                    if not self.debugger.delete_breakpoint(number, source_path, line):
                        self._debug_breakpoint_pending.discard(key)
                        self.write_output("[Debugger] Could not send breakpoint removal command.\n")
                    return
            lines.discard(line)
        else:
            lines.add(line)
            if self.debug_state == "Paused" and source_path and self.debugger:
                self._debug_breakpoint_pending.add(key)
                if not self.debugger.insert_breakpoint(source_path, line):
                    self._debug_breakpoint_pending.discard(key)
                    lines.discard(line)
                    self.write_output("[Debugger] Could not send breakpoint insertion command.\n")
        editor.set_breakpoints(lines)

    def step_debug(self, action):
        if not self.debugger or self.debug_state != "Paused":
            return
        method = getattr(self.debugger, action, None)
        if not method or not method():
            self.write_output("[Debugger] Could not send " + action.replace("_", " ") + " command.\n")
            self._set_debug_state("Error")

    def _navigate_to_debug_location(self, location):
        for tab in self.tabs.values():
            tab["editor"].set_current_line(None)
        path = os.path.abspath(location["path"])
        key = os.path.normcase(path)
        tab_id = self._compile_source_map.get(key) or self._find_tab_for_path(path)
        if tab_id and tab_id in self.tabs:
            self.editor_notebook.select(tab_id)
            self._on_tab_changed()
        elif os.path.isfile(path):
            self._load_file(path)
            tab_id = self._find_tab_for_path(path)
        if tab_id and tab_id in self.tabs:
            self.tabs[tab_id]["editor"].set_current_line(location["line"])
            self.status.set(f"Paused at {os.path.basename(path)}:{location['line']}")

    def _handle_debugger_response(self, response):
        command = response.get("command") or {}
        purpose = command.get("purpose")
        if purpose == "interrupt":
            if response.get("result") == "error":
                self._reset_interrupt_request()
                self.write_output("[Debugger] Interrupt request failed.\n")
                self.status.set("Debugger: interrupt failed")
            return
        source_path = command.get("source_path")
        line = command.get("line")
        if not source_path or line is None:
            if response.get("result") == "error":
                self.status.set("Debugger command failed")
            return
        key = self._breakpoint_key(source_path, line)
        tab_id = self._find_tab_for_path(source_path)
        if tab_id is None:
            tab_id = next((key_id for key_id, path in self._debug_tab_sources.items()
                           if self._breakpoint_key(path, line) == key), None)
        if purpose == "breakpoint_insert":
            self._debug_breakpoint_pending.discard(key)
            number = response.get("breakpoint_number")
            if response.get("result") == "done" and number:
                self._debug_breakpoint_ids[key] = number
            else:
                self._debug_breakpoint_ids.pop(key, None)
                if tab_id in self.tabs:
                    self.tabs[tab_id]["breakpoints"].discard(int(line))
                    self.tabs[tab_id]["editor"].set_breakpoints(self.tabs[tab_id]["breakpoints"])
                self.write_output(f"[Debugger] Breakpoint failed at {source_path}:{line}.\n")
        elif purpose == "breakpoint_delete":
            self._debug_breakpoint_pending.discard(key)
            if response.get("result") == "done":
                self._debug_breakpoint_ids.pop(key, None)
                if tab_id in self.tabs:
                    self.tabs[tab_id]["breakpoints"].discard(int(line))
                    self.tabs[tab_id]["editor"].set_breakpoints(self.tabs[tab_id]["breakpoints"])
            else:
                self.write_output(f"[Debugger] Could not remove breakpoint at {source_path}:{line}.\n")

    def build_and_debug(self):
        if self.process and self.process.poll() is None:
            messagebox.showinfo("Program running", "Stop the current program before starting a debug session.")
            return
        if self.debug_state in ("Building", "Starting", "Running", "Paused", "Stopping"):
            return
        self._refresh_compiler()
        if not self.compiler:
            messagebox.showerror("Compiler not found", "A C++ compiler is required to build a debug target.")
            return

        project_root = self.project_root
        is_project = bool(project_root)
        include_dir = self._project_directory("include_dir") if is_project else None
        if project_root:
            if not self.save_all_tabs():
                return
            source_dir = self._project_directory("source_dir")
            if not source_dir or not os.path.isdir(source_dir):
                messagebox.showerror("Source directory missing", "The configured source directory does not exist.")
                return
            sources = []
            for folder, _dirs, files in os.walk(source_dir):
                sources.extend(os.path.join(folder, name) for name in files
                               if name.lower().endswith((".cpp", ".cc", ".cxx")))
            sources.sort()
            if not sources:
                messagebox.showerror("No source files", "Add at least one .cpp file inside the configured source directory.")
                return
            build_dir = os.path.join(self.project_root, "build")
            os.makedirs(build_dir, exist_ok=True)
            executable = os.path.join(build_dir, "program.exe" if os.name == "nt" else "program")
            cwd = self.project_root
            project_flags = self.project_config.get("compiler_flags", "")
        else:
            if not self.editor:
                messagebox.showinfo("No source file", "Open or create a C++ source file first.")
                return
            sources = [os.path.join(self.temp_dir, "main.cpp")]
            with open(sources[0], "w", encoding="utf-8", newline="\n") as file:
                file.write(self.editor.text.get("1.0", "end-1c"))
            executable = os.path.join(self.temp_dir, "program.exe" if os.name == "nt" else "program")
            cwd = self.temp_dir
            project_flags = ""

        self._compile_source_map = {}
        self._debug_tab_sources = {}
        self._debug_breakpoint_ids = {}
        self._debug_breakpoint_pending = set()
        for source in sources:
            mapped_tab = self._find_tab_for_path(source) if project_root else self._active_tab
            key = os.path.normcase(os.path.abspath(source))
            self._compile_source_map[key] = mapped_tab
        if project_root:
            source_extensions = (".cpp", ".cc", ".cxx", ".h", ".hpp", ".hh")
            for tab_id, tab in self.tabs.items():
                path = tab.get("path")
                if path and self._is_inside_project(path) and path.lower().endswith(source_extensions):
                    self._debug_tab_sources[tab_id] = os.path.abspath(path)
        elif self._active_tab:
            self._debug_tab_sources[self._active_tab] = os.path.abspath(sources[0])
        initial_breakpoints = []
        for tab_id, source_path in self._debug_tab_sources.items():
            for line in sorted(self.tabs[tab_id]["breakpoints"]):
                initial_breakpoints.append((source_path, line))
                self._debug_breakpoint_pending.add(self._breakpoint_key(source_path, line))
        self.clear_output()
        self.write_output("[Debug] Building target with -g -O0...\n")
        self._debug_cancel_event.clear()
        self._set_debug_state("Building")
        args = (sources, executable, cwd, self.cpp_standard.get(), self.compiler,
                project_flags, self.compiler_environment(), project_root, include_dir,
                initial_breakpoints)
        threading.Thread(target=self._debug_build_worker, args=args, daemon=True).start()

    def _debug_build_worker(self, sources, executable, cwd, standard, compiler, project_flags, env,
                            project_root, include_dir, initial_breakpoints):
        session = None
        try:
            command = [compiler]
            compiler_root = os.path.dirname(os.path.dirname(compiler))
            if os.path.basename(compiler).lower() == "g++.exe":
                toolchain_include_dir = os.path.join(compiler_root, "include")
                command.extend(["-idirafter", toolchain_include_dir,
                                "-idirafter", os.path.join(toolchain_include_dir, "w32api")])
            if project_root:
                command.extend(["-I", project_root])
                if include_dir and os.path.isdir(include_dir):
                    command.extend(["-I", include_dir])
                command.extend(self.parse_compiler_flags(project_flags))
            command.extend(sources)
            command.extend([f"-std={standard}", "-O0", "-g", "-o", executable])
            self.events.put(("debug_output", "$ " + subprocess.list2cmdline(command) + "\n\n"))
            result = subprocess.run(
                command, cwd=cwd, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=60
            )
            if result.stdout:
                self.events.put(("debug_output", result.stdout))
            if result.stderr:
                self.events.put(("debug_output", result.stderr))
            if result.returncode:
                self.events.put(("debug_state", "Error"))
                return
            if self._debug_cancel_event.is_set() or self._closing:
                return

            compiler_bin = os.path.dirname(compiler)
            debugger_path = os.path.join(compiler_bin, "gdb.exe" if os.name == "nt" else "gdb")
            if not os.path.isfile(debugger_path):
                self.events.put(("debug_output", f"[Error] Bundled GDB not found: {debugger_path}\n"))
                self.events.put(("debug_state", "Error"))
                return

            session = GDBSession(debugger_path, executable, cwd, env, self.events)
            self._debug_session_ref = session
            if self._debug_cancel_event.is_set() or self._closing:
                session.stop()
                return
            self.events.put(("debugger_started", session))
            self.events.put(("debug_state", "Starting"))
            session.start(breakpoints=initial_breakpoints)
        except subprocess.TimeoutExpired:
            self.events.put(("debug_output", "[Error] Debug build timed out after 60 seconds.\n"))
            self.events.put(("debug_state", "Error"))
        except Exception as error:
            self.events.put(("debug_output", f"[Debugger error] {error}\n"))
            if session and session.process is None:
                session.stop()
                self.events.put(("debugger_exited", None))
            self.events.put(("debug_state", "Error"))

    def continue_debug(self):
        if self.debugger and self.debug_state == "Paused":
            if not self.debugger.continue_execution():
                self._set_debug_state("Error")

    def interrupt_debug(self):
        decision = interrupt_decision(self.debug_state, self._interrupt_pending)
        if decision == "queue":
            self._interrupt_pending = True
            self.debug_interrupt_button.configure(text="Interrupt queued…", state="disabled")
            self.status.set("Debugger: interrupt queued; waiting for target to start")
            return
        if decision == "send":
            self._interrupt_pending = True
            self._send_interrupt_command()

    def stop_debugging(self):
        if self.debugger and self.debug_state in ("Starting", "Running", "Paused", "Stopping"):
            session = self.debugger
            self._set_debug_state("Stopping")
            threading.Thread(target=session.stop, daemon=True).start()

    def run_code(self):
        if self.debug_state in ("Building", "Starting", "Running", "Paused", "Stopping"):
            messagebox.showinfo("Debugger active", "Stop the debug session before using Run.")
            return
        if self.process and self.process.poll() is None:
            messagebox.showinfo("Program running", "Stop the current program before starting another.")
            return
        self._refresh_compiler()
        if not self.compiler:
            messagebox.showerror(
                "Compiler not found",
                "Install MinGW-w64 (g++) or LLVM (clang++), add the compiler bin folder to PATH, "
                "then restart C++ Console."
            )
            return

        if self.project_root:
            if not self.save_all_tabs():
                return
            source_dir = self._project_directory("source_dir")
            if not source_dir or not os.path.isdir(source_dir):
                messagebox.showerror("Source directory missing", "The configured source directory does not exist.")
                return
            source_path = []
            for folder, _dirs, files in os.walk(source_dir):
                source_path.extend(os.path.join(folder, name) for name in files
                                   if name.lower().endswith((".cpp", ".cc", ".cxx")))
            if not source_path:
                messagebox.showerror("No source files", "Add at least one .cpp file inside the configured source directory.")
                return
            source_path.sort()
            build_dir = os.path.join(self.project_root, "build")
            os.makedirs(build_dir, exist_ok=True)
            executable = os.path.join(build_dir, "program.exe" if os.name == "nt" else "program")
            source_label = " ".join(os.path.relpath(path, self.project_root) for path in source_path)
        else:
            source_path = os.path.join(self.temp_dir, "main.cpp")
            executable = os.path.join(self.temp_dir, "program.exe" if os.name == "nt" else "program")
            with open(source_path, "w", encoding="utf-8", newline="\n") as file:
                file.write(self.editor.text.get("1.0", "end-1c"))
            source_label = "main.cpp"
        self._compile_source_map = {}
        if isinstance(source_path, list):
            for source in source_path:
                self._compile_source_map[os.path.normcase(os.path.abspath(source))] = None
        else:
            self._compile_source_map[os.path.normcase(os.path.abspath(source_path))] = self._active_tab
        self.clear_output()
        self.write_output(f"$ {os.path.basename(self.compiler)} {source_label} -std={self.cpp_standard.get()} -o program\n\n")
        self.status.set("Compiling…")
        selected_standard = self.cpp_standard.get()
        selected_compiler = self.compiler
        project_flags = self.project_config.get("compiler_flags", "") if self.project_root else ""
        with self._stdin_lock:
            self._run_starting = True
            self._pending_stdin.clear()
        threading.Thread(
            target=self._compile_and_run,
            args=(source_path, executable, selected_standard, selected_compiler, project_flags), daemon=True
        ).start()

    def _compile_and_run(self, source_path, executable, selected_standard, selected_compiler=None, project_flags=""):
        try:
            command = [selected_compiler or self.compiler]
            # A relocated MinGW toolchain may retain its original absolute
            # system-header search paths. Add the bundled headers explicitly.
            if os.path.basename(self.compiler).lower() == "g++.exe":
                compiler_root = os.path.dirname(os.path.dirname(self.compiler))
                include_dir = os.path.join(compiler_root, "include")
                command.extend(["-idirafter", include_dir,
                                "-idirafter", os.path.join(include_dir, "w32api")])
            if isinstance(source_path, list):
                include_dir = self._project_directory("include_dir")
                command.extend(["-I", self.project_root])
                if include_dir and os.path.isdir(include_dir):
                    command.extend(["-I", include_dir])
                try:
                    command.extend(self.parse_compiler_flags(project_flags))
                except ValueError as error:
                    raise ValueError(f"Invalid compiler flags: {error}")
                command.extend(source_path)
            else:
                command.append(source_path)
            command.extend([f"-std={selected_standard}", "-O0", "-g", "-o", executable])
            result = subprocess.run(
                command,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=45, env=self.compiler_environment(),
                cwd=self.project_root if isinstance(source_path, list) else None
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
                errors="replace", bufsize=0, env=self.compiler_environment(),
                # The IDE is windowed; don't open a separate Windows console
                # for every program launched from the Run button.
                creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
                cwd=self.project_root if isinstance(source_path, list) else None
            )
            with self._stdin_lock:
                self.process = process
                pending_input = list(self._pending_stdin)
                self._pending_stdin.clear()
                for pending_line in pending_input:
                    process.stdin.write(pending_line + "\n")
                if pending_input:
                    process.stdin.flush()

            # Read character-by-character instead of readline(). Prompts such as
            # "Enter a number: " have no newline, so readline() hides them until
            # the user enters input, making the program appear stuck.
            while True:
                char = process.stdout.read(1)
                if char == "":
                    break
                self.events.put(("output", char))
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
            with self._stdin_lock:
                self._run_starting = False
                self._pending_stdin.clear()
            self.events.put(("done", None))

    def send_input(self, _event=None):
        value = self.stdin_entry.get()
        self.stdin_entry.delete(0, "end")
        if self.debugger and self.debug_state in ("Starting", "Running", "Paused", "Stopping"):
            self.write_output(
                "[Input] Debug target input is handled in its separate Windows console window.\n"
            )
            return

        error = None
        queued = False
        process = None
        with self._stdin_lock:
            process = self.process
            if process and process.poll() is None and process.stdin:
                try:
                    process.stdin.write(value + "\n")
                    process.stdin.flush()
                except (BrokenPipeError, OSError):
                    error = "[System] The program is no longer accepting input.\n"
            elif self._run_starting:
                self._pending_stdin.append(value)
                queued = True
            else:
                error = "[System] No running program is waiting for input.\n"

        if error:
            self.write_output(error)
        elif queued or process:
            self.write_output(value + "\n")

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
                elif kind == "debugger_started":
                    self.debugger = value
                elif kind == "debug_output":
                    self.write_output(value)
                elif kind == "debugger_response":
                    self._handle_debugger_response(value)
                elif kind == "debug_location":
                    self._navigate_to_debug_location(value)
                elif kind == "debug_state":
                    self._set_debug_state(value)
                elif kind == "debugger_exited":
                    self._reset_interrupt_request()
                    self.debugger = None
                    self._debug_session_ref = None
                    self._debug_breakpoint_ids.clear()
                    self._debug_breakpoint_pending.clear()
                    for tab in self.tabs.values():
                        tab["editor"].set_current_line(None)
                    if self.debug_state == "Error":
                        self._set_debug_state("Error")
                    else:
                        self._set_debug_state("Exited")
        except queue.Empty:
            pass
        self.root.after(80, self._poll_events)

    def close(self):
        dirty_tabs = [tab for tab in self.tabs.values() if tab["dirty"]]
        if dirty_tabs:
            choice = messagebox.askyesnocancel(
                "Unsaved changes",
                f"{len(dirty_tabs)} file(s) have unsaved changes. Save all before exiting?"
            )
            if choice is None:
                return
            if choice and not self.save_all_tabs():
                return
        self._closing = True
        self._debug_cancel_event.set()
        if self.process and self.process.poll() is None:
            self.process.terminate()
        session = self._debug_session_ref or self.debugger
        if session:
            session.stop(wait=False)
        self.debugger = None
        self._debug_session_ref = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.root.destroy()


class ProjectSettingsDialog(tk.Toplevel):
    """Edit per-project compiler and build configuration."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Project Settings")
        self.resizable(False, False)
        self.transient(app.root)
        self.grab_set()
        self.configure(bg=BG)
        config = app.project_config
        frame = ttk.Frame(self, padding=18, style="Dialog.TFrame")
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        self.values = {
            "source_dir": tk.StringVar(value=config.get("source_dir", "src")),
            "include_dir": tk.StringVar(value=config.get("include_dir", "include")),
            "compiler": tk.StringVar(value=config.get("compiler", "")),
            "compiler_flags": tk.StringVar(value=config.get("compiler_flags", "")),
        }
        ttk.Label(frame, text="C++ Standard").grid(row=0, column=0, sticky="w", pady=5)
        self.standard = tk.StringVar(value=app.cpp_standard.get())
        ttk.Combobox(frame, textvariable=self.standard, values=("c++17", "c++20", "c++23"),
                     state="readonly", width=14).grid(row=0, column=1, sticky="w", pady=5)
        fields = [
            ("Source directory", "source_dir", "folder"),
            ("Include directory", "include_dir", "folder"),
            ("Compiler executable", "compiler", "file"),
            ("Additional flags", "compiler_flags", None),
        ]
        for row, (label, key, picker) in enumerate(fields, start=1):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=5, padx=(0, 12))
            ttk.Entry(frame, textvariable=self.values[key], width=48).grid(
                row=row, column=1, sticky="ew", pady=5)
            if picker:
                ttk.Button(frame, text="Browse…",
                           command=lambda k=key, p=picker: self._browse(k, p)).grid(
                               row=row, column=2, padx=(8, 0), pady=5)
        ttk.Label(frame, text="Paths may be relative to the project folder or absolute.",
                  style="Muted.TLabel").grid(row=5, column=0, columnspan=3, sticky="w", pady=(8, 2))
        ttk.Label(frame, text="Additional flags are passed to GCC/Clang as separate arguments.",
                  style="Muted.TLabel").grid(row=6, column=0, columnspan=3, sticky="w", pady=2)
        buttons = ttk.Frame(frame, style="Dialog.TFrame")
        buttons.grid(row=7, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Save Settings", command=self.save).pack(side="right")
        self.bind("<Escape>", lambda _event: self.destroy())

    def _browse(self, key, picker):
        if picker == "folder":
            selected = filedialog.askdirectory(parent=self, title="Choose directory",
                                               initialdir=self.app.project_root)
        else:
            selected = filedialog.askopenfilename(
                parent=self, title="Choose C++ compiler",
                filetypes=[("Compiler executable", "*.exe" if os.name == "nt" else "*"),
                           ("All files", "*.*")]
            )
        if not selected:
            return
        try:
            if os.path.commonpath([os.path.abspath(selected),
                                   os.path.abspath(self.app.project_root)]) == os.path.abspath(self.app.project_root):
                selected = os.path.relpath(selected, self.app.project_root)
        except ValueError:
            pass
        self.values[key].set(selected)

    def save(self):
        standard = self.standard.get()
        if standard not in ("c++17", "c++20", "c++23"):
            messagebox.showerror("Invalid settings", "Choose a supported C++ standard.", parent=self)
            return
        candidate = dict(self.app.project_config)
        candidate.update({key: value.get().strip() for key, value in self.values.items()})
        source_dir = candidate["source_dir"]
        resolved_source = source_dir if os.path.isabs(source_dir) else os.path.join(
            self.app.project_root, source_dir)
        if not source_dir or not os.path.isdir(resolved_source):
            messagebox.showerror("Invalid source directory",
                                 "The configured source directory must exist.", parent=self)
            return
        compiler = candidate["compiler"]
        if compiler:
            resolved_compiler = compiler if os.path.isabs(compiler) else os.path.join(
                self.app.project_root, compiler)
            if not os.path.isfile(resolved_compiler):
                messagebox.showerror("Invalid compiler",
                                     "The configured compiler executable does not exist.", parent=self)
                return
        self.app.project_config = candidate
        self.app.cpp_standard.set(standard)
        try:
            self.app._write_project_config()
        except OSError as error:
            messagebox.showerror("Save failed", str(error), parent=self)
            return
        self.app._refresh_compiler()
        self.app.refresh_project_tree()
        self.app.status.set("Project settings saved")
        self.destroy()


def main():
    root = tk.Tk()
    CppConsole(root)
    root.mainloop()


if __name__ == "__main__":
    main()
