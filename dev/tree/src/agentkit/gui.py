"""7.92, the owner: "maybe we can make a actual setup window rather than having the setup run in a command window?"

The setup window: the same setup (cli.run), with its questions asked in a window instead of the console. Setup runs in
a worker thread; every question it asks (wizard.Prompter's choice, multi, yesno, text, number) goes to the window
through a queue and waits for the answer, and everything it prints goes to the window's log. The window is plain
tkinter (standard library). Where tkinter cannot start (a Python without it, no display), run() returns None and setup
asks in the console as before.

9.0: the UE AgentKit app shows the same window as a page of its own window (SetupWindow's parent and on_close), and
runs setup as a program of its own for it (--pipe-ui, run_pipe): its questions, lines and end come as one JSON line
each on its output, the answers as one JSON line each on its input. A setup that fails or hangs never takes the app
with it, and each run starts from a fresh setup.
"""

import json

import os
import queue
import sys
import threading

from agentkit import util, wizard

BG, PANEL, CARD, LINE = "#16181d", "#1d2027", "#252932", "#323744"
TEXT, DIM, FAINT, ACCENT, AMBER, GREEN = "#e8eaf0", "#9aa1b2", "#6b7285", "#5aa9ff", "#f2b84b", "#4cc38a"
CANCEL = object()


class Cancelled(KeyboardInterrupt):
    """The human closed the window or pressed Cancel while setup waited for an answer."""


class QueueStream(object):
    """setup's console output, line by line, to the window."""

    def __init__(self, out):
        self.out, self.buf = out, ""

    def write(self, text):
        self.buf += str(text)
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self.out.put(("line", line))
        return len(text)

    def flush(self):
        pass                        # a part line waits for its line end

    def isatty(self):
        return False


class GuiPrompter(wizard.Prompter):
    """wizard.Prompter whose questions are answered in the window."""

    def __init__(self, console, out):
        wizard.Prompter.__init__(self, console, interactive=True, terminal=True)
        self.out = out

    def _ask(self, kind, question, **kw):
        reply = queue.Queue()
        self.out.put(("ask", kind, question, kw, reply))
        answer = reply.get()
        if answer is CANCEL:
            raise Cancelled()
        return answer

    def yesno(self, question, default=True):
        return bool(self._ask("yesno", question, default=bool(default)))

    def choice(self, question, options, default):
        keys = list(options)
        answer = self._ask("choice", question, options=[(k, options[k]) for k in keys],
                           default=default if default in keys else (keys[0] if keys else None))
        return answer if answer in keys else default

    def multi(self, question, options, defaults):
        keys = list(options)
        answer = self._ask("multi", question, options=[(k, options[k]) for k in keys],
                           default=[k for k in keys if k in (defaults or [])])
        return [k for k in keys if k in (answer or [])]

    def text(self, question, default=""):
        answer = self._ask("text", question, default=default or "")
        return answer if answer else default

    def number(self, question, default, low, high):
        while True:
            answer = self._ask("number", question, default=str(default), low=low, high=high)
            if not answer:
                return default
            if str(answer).isdigit() and low <= int(answer) <= high:
                return int(answer)

    def _input(self, prompt):
        return self._ask("text", prompt.strip().rstrip(":"), default="")


def wanted(args, argv, interactive):
    """Whether setup opens its window: --gui; or, with no options at all, started from the Windows launcher
    (double-click or `ue_agentkit_setup.cmd` in a terminal), in a terminal a person can answer. Never with --console,
    --yes, UAK_NO_GUI set, or any other option (scripts and the tests keep the console)."""
    if getattr(args, "console", False) or getattr(args, "yes", False) or getattr(args, "detect", False) \
            or os.environ.get("UAK_NO_GUI", "").strip() not in ("", "0"):
        return False
    if getattr(args, "gui", False):
        return True
    return not argv and interactive and os.environ.get("UAK_FROM_CMD") == "1"


def _console_window(show):
    """Windows: hide the console window behind the setup window (and show it again when the window could not open or
    setup failed, so its words can be read). Only a console setup opened itself (double-click: UAK_PAUSE), never a
    terminal the person had open. Elsewhere nothing."""
    if not util.IS_WINDOWS or os.environ.get("UAK_PAUSE") != "1":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 5 if show else 0)
    except Exception:  # noqa: BLE001 - the console just stays
        pass


def screen_scale(root):
    """7.93: the screen's own scaling on Windows (1.0 at 100 percent, 2.0 at 200), in quarters from 1 to 3; 1.0
    elsewhere (a Mac draws in points, X11 has no such setting). UAK_SCREEN_SCALE stands in for it (the tests)."""
    forced = os.environ.get("UAK_SCREEN_SCALE", "").strip()
    if forced:
        try:
            return min(3.0, max(1.0, round(float(forced) * 4) / 4.0))
        except ValueError:
            pass
    if not util.IS_WINDOWS:
        return 1.0
    try:
        dpi = float(root.winfo_fpixels("1i"))
    except Exception:  # noqa: BLE001
        dpi = 96.0
    return min(3.0, max(1.0, round(dpi / 96.0 * 4) / 4.0))


class ThinBar(object):
    """9.2, the owner: "make the home screen more aesthetically pleasing, right now the scroll and project window are
    contrasting the rest of the apps design". A scroll bar drawn in the window's own colours: a thin rounded handle
    on the page's colour, lighter under the pointer, nothing at all while everything fits. It speaks the same words as
    Tk's scroll bar (`command`, `set`), so a Text, a Canvas or a list takes it as it takes one."""

    def __init__(self, tk, parent, command, bg, k=1.0, handle=None, hot=None):
        self.tk, self.command, self.k = tk, command, k
        self.handle_c = handle or LINE
        self.hot_c = hot or DIM
        self.first, self.last, self.hot, self.drag = 0.0, 1.0, False, None
        self.canvas = tk.Canvas(parent, bg=bg, width=max(8, int(round(10 * k))), highlightthickness=0, bd=0)
        c = self.canvas
        c.bind("<Configure>", lambda e: self.draw())
        c.bind("<Enter>", lambda e: self._lit(True))
        c.bind("<Leave>", lambda e: self._lit(False))
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._move)
        c.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        c.bind("<MouseWheel>", lambda e: self.command("scroll", -1 if e.delta > 0 else 1, "units"))
        c.bind("<Button-4>", lambda e: self.command("scroll", -1, "units"))
        c.bind("<Button-5>", lambda e: self.command("scroll", 1, "units"))

    def pack(self, **kw):
        self.canvas.pack(**kw)

    def place(self, **kw):
        self.canvas.place(**kw)

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self.draw()

    def needed(self):
        return self.first > 0.0005 or self.last < 0.9995

    def _box(self):
        c = self.canvas
        h = max(1, c.winfo_height())
        pad = 3 * self.k
        room = max(1.0, h - 2 * pad)
        y0 = pad + room * self.first
        y1 = pad + room * self.last
        if y1 - y0 < 24 * self.k:             # a handle never shorter than a fingertip
            mid = (y0 + y1) / 2.0
            y0, y1 = max(pad, mid - 12 * self.k), min(h - pad, mid + 12 * self.k)
        return y0, y1, room, pad

    def draw(self):
        c = self.canvas
        try:
            c.delete("all")
            w = max(1, c.winfo_width())
        except self.tk.TclError:
            return
        if not self.needed():
            return
        y0, y1, _room, _pad = self._box()
        lw = max(3, int(round((6 if self.hot else 4) * self.k)))
        x = w / 2.0
        c.create_line(x, y0 + lw / 2.0, x, y1 - lw / 2.0, width=lw, capstyle="round",
                      fill=self.hot_c if (self.hot or self.drag is not None) else self.handle_c)

    def _lit(self, on):
        self.hot = on
        self.draw()

    def _press(self, e):
        if not self.needed():
            return
        y0, y1, _room, _pad = self._box()
        if y0 <= e.y <= y1:
            self.drag = (e.y, self.first)
        else:
            self.command("scroll", -1 if e.y < y0 else 1, "pages")

    def _move(self, e):
        if self.drag is None:
            return
        _y0, _y1, room, _pad = self._box()
        y, first = self.drag
        self.command("moveto", max(0.0, min(1.0, first + (e.y - y) / room)))


class SetupWindow(object):
    """The window: a header, the question (or the end) in the middle, setup's log below."""

    def __init__(self, tk, root, title, parent=None, on_close=None, close_words="Close"):
        """parent: the frame to build in (9.0: a page of the app), else the window root itself; on_close: what
        closing does instead of destroying root (the app goes back to its list of projects)."""
        self.tk, self.root = tk, root
        self.parent, self.on_close, self.close_words = parent, on_close, close_words
        self.out = queue.Queue()
        self.reply = None
        self.vars = []
        self.code = None
        self.busy = True
        self.open_in = ""
        self.asked = None
        self.closing = False
        self.headings = []          # (heading, where it starts in the log), in order
        self.last_words = ""        # the last answer, in words
        box_of = parent if parent is not None else root
        if parent is None:
            root.title(title)
            root.configure(bg=BG)
        # 7.93, the owner: "The window size comes in 1/2 as big as it should": on Windows the window asks for sharp
        # text and then gets the screen's real pixels, so on a screen set to 200 percent 860x720 pixels were half
        # as large as other windows (its text, in points, was not). Every size in pixels is multiplied by the
        # screen's scaling (k); the window never gets larger than the screen
        self.k = screen_scale(root)
        if parent is None:
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            root.geometry("%dx%d" % (min(int(860 * self.k), int(sw * 0.92)), min(int(720 * self.k), int(sh * 0.88))))
            root.minsize(min(int(640 * self.k), int(sw * 0.9)), min(int(520 * self.k), int(sh * 0.85)))
            root.protocol("WM_DELETE_WINDOW", lambda: self.close(window=True))
        fam = "Segoe UI" if util.IS_WINDOWS else ("Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans")
        self.f_title = (fam, 15, "bold")
        self.f_q = (fam, 12, "bold")
        self.f = (fam, 10)
        self.f_small = (fam, 9)
        self.f_log = ("Consolas" if util.IS_WINDOWS else "Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono", 9)
        head = tk.Frame(box_of, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text=title, bg=PANEL, fg=TEXT, font=self.f_title, anchor="w").pack(side="left", padx=16, pady=10)
        self.state = tk.Label(head, text="Looking at your project...", bg=PANEL, fg=DIM, font=self.f, anchor="e")
        self.state.pack(side="right", padx=16)
        self.mid = tk.Frame(box_of, bg=BG)
        self.mid.pack(fill="both", expand=False, padx=16, pady=(12, 6))
        foot = tk.Frame(box_of, bg=BG)
        foot.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        tk.Label(foot, text="What setup does", bg=BG, fg=FAINT, font=self.f_small, anchor="w").pack(fill="x")
        box = tk.Frame(foot, bg=LINE, bd=0)
        box.pack(fill="both", expand=True)
        self.log = tk.Text(box, bg=PANEL, fg=DIM, font=self.f_log, bd=0, highlightthickness=0, wrap="word",
                           padx=10, pady=8, height=10, insertwidth=0)
        bar = ThinBar(tk, box, self.log.yview, PANEL, self.k)       # 9.2: in the window's colours
        self.log.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y", padx=(0, 1), pady=1)
        self.log.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        self.log.tag_configure("warn", foreground=AMBER)
        self.log.tag_configure("head", foreground=TEXT, font=(self.f_log[0], self.f_log[1], "bold"))
        self.log.tag_configure("answer", foreground=ACCENT)
        self.log.configure(state="disabled")
        self._waiting()

    # -- the middle part --------------------------------------------------------------------------------------------
    def _clear(self):
        for child in self.mid.winfo_children():
            child.destroy()
        self.vars = []

    def _options(self, count):
        """Where a question's options go. More than 8 (the list of coding agents has 22) scroll in a box of their
        own, so the Next button stays in sight."""
        tk = self.tk
        if count <= 8:
            box = tk.Frame(self.mid, bg=BG)
            box.pack(fill="x")
            return box
        outer = tk.Frame(self.mid, bg=BG)
        outer.pack(fill="x")
        canvas = tk.Canvas(outer, bg=BG, highlightthickness=0, bd=0, height=int(320 * self.k))
        bar = ThinBar(tk, outer, canvas.yview, BG, self.k)          # 9.2: in the window's colours
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="x", expand=True)
        box = tk.Frame(canvas, bg=BG)
        item = canvas.create_window(0, 0, window=box, anchor="nw")

        def scroll_wheel(e):
            canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
            return "break"

        def scroll_dir(step):
            def _h(_e):
                canvas.yview_scroll(step, "units")
                return "break"
            return _h

        def bind_scroll(w):
            if getattr(w, "_uak_scroll", False):
                return
            w._uak_scroll = True
            w.bind("<MouseWheel>", scroll_wheel)
            w.bind("<Button-4>", scroll_dir(-1))
            w.bind("<Button-5>", scroll_dir(1))

        def bind_tree(root_w):
            bind_scroll(root_w)
            for child in root_w.winfo_children():
                bind_tree(child)

        def on_box_cfg(_e):
            canvas.configure(scrollregion=canvas.bbox("all"))
            bind_tree(box)

        bind_scroll(outer)
        bind_scroll(canvas)
        bind_scroll(box)
        box.bind("<Configure>", on_box_cfg)
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(item, width=e.width))
        return box

    def _waiting(self):
        self._clear()
        self.tk.Label(self.mid, text="Working... the next question comes here.", bg=BG, fg=DIM, font=self.f,
                      anchor="w").pack(fill="x", pady=8)

    def _buttons(self, ok_text="Next", ok=None, cancel=True):
        tk = self.tk
        row = tk.Frame(self.mid, bg=BG)
        row.pack(fill="x", pady=(12, 0))
        b = tk.Button(row, text=ok_text, command=ok, bg=ACCENT, fg="#0b1220", activebackground="#7cbcff", bd=0,
                      font=(self.f[0], 10, "bold"), padx=18, pady=5, cursor="hand2")
        b.pack(side="right")
        if cancel:
            tk.Button(row, text="Cancel", command=self.close, bg=CARD, fg=TEXT, activebackground=LINE, bd=0,
                      font=self.f, padx=14, pady=5, cursor="hand2").pack(side="right", padx=8)
        self._on_return(ok)
        return b

    def ask(self, kind, question, kw, reply):
        """Show one question; its answer goes to `reply`."""
        tk = self.tk
        self._clear()
        self.reply = reply
        self.asked = (kind, question, kw)
        self.state.configure(text="Waiting for your answer", fg=AMBER)
        tk.Label(self.mid, text=question, bg=BG, fg=TEXT, font=self.f_q, anchor="w", justify="left",
                 wraplength=int(760 * self.k)).pack(fill="x", pady=(0, 8))
        if kind == "choice":
            var = tk.StringVar(value=kw.get("default") or "")
            opts = kw.get("options") or []
            box = self._options(len(opts))
            for key, label in opts:
                tk.Radiobutton(box, text=label, value=key, variable=var, bg=BG, fg=TEXT, selectcolor=CARD,
                               activebackground=BG, activeforeground=TEXT, font=self.f, anchor="w", justify="left",
                               wraplength=int(740 * self.k), highlightthickness=0, bd=0).pack(fill="x", pady=1)
            self._buttons(ok=lambda: self.answer(var.get()))
        elif kind == "multi":
            picks = []
            opts = kw.get("options") or []
            box = self._options(len(opts))
            cols = 2 if len(opts) > 8 else 1
            for i, (key, label) in enumerate(opts):
                var = tk.BooleanVar(value=key in (kw.get("default") or []))
                picks.append((key, var))
                tk.Checkbutton(box, text=label, variable=var, bg=BG, fg=TEXT, selectcolor=CARD, activebackground=BG,
                               activeforeground=TEXT, font=self.f, anchor="w", justify="left",
                               wraplength=int(740 * self.k) // cols - 20, highlightthickness=0, bd=0).grid(
                    row=i // cols, column=i % cols, sticky="w", padx=(0, 16), pady=1)
            self._buttons(ok=lambda: self.answer([k for k, v in picks if v.get()]))
        elif kind == "yesno":
            row = tk.Frame(self.mid, bg=BG)
            row.pack(fill="x", pady=(8, 0))
            for value, label in ((True, "Yes"), (False, "No")):
                default = value == bool(kw.get("default"))
                tk.Button(row, text=label, command=lambda v=value: self.answer(v), bd=0, cursor="hand2",
                          bg=ACCENT if default else CARD, fg="#0b1220" if default else TEXT, padx=22, pady=5,
                          font=(self.f[0], 10, "bold" if default else "normal")).pack(side="left", padx=(0, 8))
            tk.Button(row, text="Cancel", command=self.close, bg=CARD, fg=TEXT, bd=0, font=self.f, padx=14, pady=5,
                      cursor="hand2").pack(side="right")
            self._on_return(lambda: self.answer(bool(kw.get("default"))))
        else:                       # text or number
            var = tk.StringVar(value=kw.get("default") or "")
            row = tk.Frame(self.mid, bg=BG)
            row.pack(fill="x")
            entry = tk.Entry(row, textvariable=var, bg=CARD, fg=TEXT, insertbackground=TEXT, bd=0, font=self.f,
                             highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT)
            entry.pack(side="left", fill="x", expand=True, ipady=4)
            if kind == "text" and any(w in question.lower() for w in ("folder", "path", "root", ".uproject")):
                tk.Button(row, text="Browse...", command=lambda: self._browse(var), bg=CARD, fg=TEXT, bd=0,
                          font=self.f, padx=12, pady=3, cursor="hand2").pack(side="left", padx=(8, 0))
            entry.focus_set()
            self._buttons(ok=lambda: self.answer(var.get().strip()))

    def _browse(self, var):
        try:
            from tkinter import filedialog
            path = filedialog.askdirectory(parent=self.root, initialdir=var.get() or os.getcwd())
        except Exception:  # noqa: BLE001
            path = ""
        if path:
            var.set(os.path.normpath(path))

    def said(self, value):
        """The question and the answer in words, for the log."""
        kind, question, kw = self.asked or ("", "", {})
        labels = dict(kw.get("options") or [])
        if kind == "yesno":
            words = "Yes" if value else "No"
        elif kind == "choice":
            words = labels.get(value, value)
        elif kind == "multi":
            words = ", ".join(labels.get(k, k).split("  -  ")[0] for k in value) or "none"
        else:
            words = value or "%s (kept)" % (kw.get("default") or "nothing")
        self.last_words = words
        return "%s  ->  %s" % (question, words)

    def answer(self, value):
        reply, self.reply = self.reply, None
        self.root.unbind("<Return>")
        if reply is not None:
            self.line(self.said(value), tag="answer")
            self.state.configure(text="Working...", fg=DIM)
            self._waiting()
            reply.put(value)

    # -- the log and the end ----------------------------------------------------------------------------------------
    def line(self, text, tag=""):
        self.log.configure(state="normal")
        stripped = text.strip()
        tag = tag or ("warn" if stripped.startswith("!") or stripped.startswith("Warning") else "")
        if stripped and set(stripped) == {"-"}:
            # the line under a heading: the heading above it is bold, and noted for the end
            start = self.log.index("end-2l linestart")
            self.log.tag_add("head", start, "end-2l lineend")
            self.headings.append((self.log.get(start, "end-2l lineend").strip(), start))
        else:
            self.log.insert("end", text + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")
        if stripped.startswith("Open your agent in:"):
            self.open_in = stripped.split(":", 1)[1].strip()

    def done(self, code):
        tk = self.tk
        self.busy, self.code = False, code
        if self.closing:            # closed while files were written: they are, so it goes now
            self.finish()
            return
        self._clear()
        last = self.headings[-1][0] if self.headings else ""
        if code == 0 and last == "Done":
            ok, state, words = True, "Finished", "Setup is finished."
        elif code == 0 and self.last_words == "Quit":
            ok, state, words = True, "Finished", "Nothing was changed."
        elif code == 0 and last == "Doctor":
            ok, state, words = True, "Finished", "The health check is done: what it found is below."
        elif code == 0:
            # setup ended with steps for the person (step 1 of a switch to local files, a conflict, ...): say so, and
            # show that part of the text from its start
            ok, state, words = False, "Your turn", ("Setup needs you to do something before it can finish. Read the "
                                                    "steps below (from \"%s\"), do them, then run setup again." % last)
            if self.headings:
                start = self.headings[-1][1]
                self.log.yview(start)
                self.root.after(150, lambda: self.log.yview(start))     # again once the window is laid out anew
        elif code == 130:
            ok, state, words = False, "Cancelled", "Setup was cancelled; nothing more was changed."
        else:
            ok, state, words = False, "Stopped", "Setup stopped: see what it says below."
        self.state.configure(text=state, fg=GREEN if ok else AMBER)
        tk.Label(self.mid, text=words, bg=BG, fg=GREEN if ok else AMBER, font=self.f_q, anchor="w", justify="left",
                 wraplength=int(760 * self.k)).pack(fill="x")
        if ok and last == "Done" and self.open_in:
            tk.Label(self.mid, text="Open your agent in this folder:\n" + self.open_in, bg=BG, fg=TEXT, font=self.f,
                     anchor="w", justify="left", wraplength=int(760 * self.k)).pack(fill="x", pady=(6, 0))
        row = tk.Frame(self.mid, bg=BG)
        row.pack(fill="x", pady=(12, 0))
        tk.Button(row, text=self.close_words, command=self.finish, bg=ACCENT, fg="#0b1220", bd=0, padx=18, pady=5,
                  font=(self.f[0], 10, "bold"), cursor="hand2").pack(side="right")
        if ok and self.open_in and util.IS_WINDOWS:
            tk.Button(row, text="Open the folder", command=lambda: self.opener(self.open_in), bg=CARD, fg=TEXT,
                      bd=0, padx=14, pady=5, font=self.f, cursor="hand2").pack(side="right", padx=8)
        self._on_return(self.finish)

    # 9.4: in the app the page may not be the one shown (an agent's start brings its project's tab forward): Enter
    # answers only a question that is on the screen (`shown`); and a folder is opened the app's way (`opener`: a
    # program of its own, never a Windows call inside a Tk event)
    shown = staticmethod(lambda: True)
    opener = staticmethod(lambda path: os.startfile(path))

    def _on_return(self, what):
        self.root.bind("<Return>", lambda e: what() if self.shown() else None)

    def finish(self):
        """The end: the window closes (9.0: the app's page goes back to the list of projects)."""
        try:
            self.root.unbind("<Return>")
        except Exception:  # noqa: BLE001
            pass
        if self.on_close is not None:
            self.on_close(self.code)
        else:
            self.root.destroy()

    def close(self, window=False):
        """Cancel, or the window's close button (window=True): while setup waits for an answer, it stops there
        (nothing more is changed), and the close button then closes the window too; while it writes files it
        finishes them first; at the end the window closes."""
        if not self.busy:
            self.finish()
            return
        if self.reply is not None:
            self.closing = bool(window)
            self.reply.put(CANCEL)
            self.reply = None
            return
        self.closing = True
        self.state.configure(text="Writing files: the window closes when they are written", fg=AMBER)

    def pump(self):
        """Every 40 ms: setup's lines into the log, its next question into the middle, its end."""
        try:
            while True:
                item = self.out.get_nowait()
                if item[0] == "line":
                    self.line(item[1])
                elif item[0] == "ask":
                    self.ask(*item[1:])
                elif item[0] == "done":
                    self.done(item[1])
        except queue.Empty:
            pass
        except Exception as exc:  # noqa: BLE001 - 9.4: one line or question that goes wrong never stops the rest
            try:
                sys.stderr.write("setup window: %s: %s\n" % (type(exc).__name__, exc))
            except Exception:  # noqa: BLE001
                pass
        if not getattr(self, "stopped", False):
            try:
                self.root.after(40, self.pump)
            except Exception:  # noqa: BLE001 - the window is gone
                pass


def run(args, script_path, title):
    """Run setup in its window. Returns setup's exit code, or None when the window cannot be opened (then setup asks
    in the console)."""
    try:
        import tkinter as tk
        if util.IS_WINDOWS:
            try:            # sharp text on screens with scaling (as the overlay)
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:  # noqa: BLE001
                pass
        root = tk.Tk()
    except Exception:  # noqa: BLE001 - no tkinter, no display: the console it is
        return None
    win = SetupWindow(tk, root, title)
    console = util.Console(QueueStream(win.out), quiet=getattr(args, "quiet", False))
    prompter = GuiPrompter(console, win.out)
    result = {"code": 1}

    def work():
        from agentkit import cli
        code = 1
        try:
            code = cli.run(args, console, prompter, script_path)
        except (KeyboardInterrupt, EOFError):
            console.say("")
            console.say("Cancelled; nothing further was changed.")
            code = 130
        except Exception as exc:  # noqa: BLE001 - shown in the window, not lost with a hidden console
            import traceback
            console.say("Setup stopped with an error: %s: %s" % (type(exc).__name__, exc))
            for line in traceback.format_exc().splitlines()[-12:]:
                console.say("  " + line)
            code = 1
        finally:                    # whatever ends setup, the window hears of it (it never waits for nothing)
            result["code"] = code
            win.out.put(("done", code))

    thread = threading.Thread(target=work, daemon=True)
    _console_window(False)
    thread.start()
    root.after(40, win.pump)
    try:
        root.mainloop()
    finally:
        if win.busy:
            _console_window(True)
    if win.busy:                    # the window was closed while files were written: let them finish
        thread.join(120)
    return result["code"] if win.code is None else win.code


# -- 9.0: setup as a program of its own for the app ----------------------------------------------------------------
class PipeLines(object):
    """setup's output (the console, print, warnings) as JSON lines {"t": "line", "text": ...} on the protocol."""

    def __init__(self, proto):
        self.proto, self.buf = proto, ""

    def write(self, text):
        self.buf += str(text)
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            send(self.proto, {"t": "line", "text": line})
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


def send(proto, doc):
    try:
        proto.write(json.dumps(doc) + "\n")
        proto.flush()
    except (OSError, ValueError):
        pass


class PipePrompter(GuiPrompter):
    """wizard.Prompter whose questions go out as {"t": "ask", "kind", "question", "kw"} and whose answers come in
    as {"answer": ...} (or {"cancel": true}), one JSON line each."""

    def __init__(self, console, proto, answers):
        GuiPrompter.__init__(self, console, None)
        self.proto, self.answers = proto, answers

    def _ask(self, kind, question, **kw):
        send(self.proto, {"t": "ask", "kind": kind, "question": question, "kw": kw})
        line = self.answers.readline()
        try:
            doc = json.loads(line) if line else {"cancel": True}
        except ValueError:
            doc = {"cancel": True}
        if not isinstance(doc, dict) or doc.get("cancel"):
            raise Cancelled()
        return doc.get("answer")


def run_pipe(args, script_path):
    """--pipe-ui: setup for the app (see the module's text). The protocol has file descriptors of its own: the
    program's own input and output go to nothing, so a program setup starts can neither read an answer nor put a
    stray line into the protocol."""
    proto = os.fdopen(os.dup(1), "w", encoding="utf-8")
    answers = os.fdopen(os.dup(0), "r", encoding="utf-8")
    nul = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        try:
            os.dup2(nul, fd)
        except OSError:
            pass
    lines = PipeLines(proto)
    sys.stdout = sys.stderr = lines
    console = util.Console(lines, quiet=getattr(args, "quiet", False))
    prompter = PipePrompter(console, proto, answers)
    code = 1
    try:
        from agentkit import cli
        code = cli.run(args, console, prompter, script_path)
    except (KeyboardInterrupt, EOFError):
        console.say("")
        console.say("Cancelled; nothing further was changed.")
        code = 130
    except Exception as exc:  # noqa: BLE001 - shown in the app, never lost
        import traceback
        console.say("Setup stopped with an error: %s: %s" % (type(exc).__name__, exc))
        for line in traceback.format_exc().splitlines()[-12:]:
            console.say("  " + line)
        code = 1
    finally:
        send(proto, {"t": "done", "code": code})
    return code
