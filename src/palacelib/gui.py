"""The setup window.

Choosing where your memory lives is the one decision in this tool that someone
makes before they understand the tool, and a terminal prompt is a poor place to
make it: there is no folder picker, no way to see what is already there, and no
way to look at the whole decision at once before committing to it.

So this is a window. It ships with Python — tkinter is in the standard library
— because a setup screen that needs a dependency installed first is a setup
screen for people who already know how to install dependencies, and those are
not the people who need it.

**It is deliberately thin.** It gathers four answers and hands them to
``setup.plan_from_form``, which is the same function the terminal menu ends at.
It shows ``setup.describe`` before enabling the button, because that is the
last moment anyone can say no. It calls ``setup.apply_plan``. There is no
decision in this file — a window and a terminal that decided things differently
is how one of them quietly stops being tested.

``import tkinter`` happens inside the functions that need it, so that importing
the package on a machine with no display costs nothing and breaks nothing. A
headless server running ``palace check`` has no business failing because a
setup window exists somewhere in the package.

Stdlib only.
"""
from __future__ import annotations

from pathlib import Path

from . import profile as profile_mod, setup as setup_mod, targets as targets_mod

TITLE = "memory palace — setup"


class SetupWindow:
    """The form. Every control is reachable by name, so a test can see it."""

    def __init__(self, default_home: Path, found: list):
        import tkinter as tk
        from tkinter import ttk

        self.found = list(found)
        self._controls: dict = {}

        self.root = tk.Tk()
        self.root.title(TITLE)
        self.root.minsize(640, 0)
        frame = ttk.Frame(self.root, padding=16)
        frame.grid(sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        row = 0

        # --- what to do with a palace that already exists
        self.action = tk.StringVar(value="create")
        if self.found:
            ttk.Label(frame, text="A palace already exists:").grid(
                row=row, column=0, columnspan=3, sticky="w"); row += 1
            ttk.Label(frame, text=str(self.found[0]),
                      foreground="#8a5a2b").grid(
                row=row, column=0, columnspan=3, sticky="w", pady=(0, 6))
            row += 1
            self.action.set("adopt")
            for value, text in (
                    ("adopt", "Use it where it is"),
                    ("move", "Move it somewhere else"),
                    ("create", "Leave it alone and make a new one")):
                rb = ttk.Radiobutton(frame, text=text, value=value,
                                     variable=self.action,
                                     command=self._refresh)
                rb.grid(row=row, column=0, columnspan=3, sticky="w")
                self._controls[f"action:{value}"] = rb
                row += 1
            ttk.Separator(frame).grid(row=row, column=0, columnspan=3,
                                      sticky="ew", pady=10); row += 1

        # --- where
        self.home_label = ttk.Label(frame, text="Folder:")
        self.home_label.grid(row=row, column=0, sticky="w")
        self.home = tk.StringVar(value=str(default_home))
        entry = ttk.Entry(frame, textvariable=self.home)
        entry.grid(row=row, column=1, sticky="ew", padx=6)
        self._controls["home"] = entry
        browse = ttk.Button(frame, text="Browse…", command=self._browse)
        browse.grid(row=row, column=2)
        self._controls["browse"] = browse
        row += 1

        # --- dialect
        ttk.Label(frame, text="Language:").grid(row=row, column=0, sticky="w",
                                                pady=(8, 0))
        self.profile = tk.StringVar(value=profile_mod.DEFAULT_PROFILE)
        combo = ttk.Combobox(frame, textvariable=self.profile, state="readonly",
                             values=profile_mod.shipped())
        combo.grid(row=row, column=1, sticky="w", padx=6, pady=(8, 0))
        self._controls["profile"] = combo
        row += 1

        # --- agents
        ttk.Label(frame, text="Set up:").grid(row=row, column=0, sticky="nw",
                                              pady=(12, 0))
        self.wire: dict = {}
        col = ttk.Frame(frame)
        col.grid(row=row, column=1, columnspan=2, sticky="w", padx=6,
                 pady=(12, 0))
        for i, target in enumerate(targets_mod.all_targets()):
            here = target.detect()
            var = tk.BooleanVar(value=here)
            box = ttk.Checkbutton(
                col, variable=var,
                text=target.name if here else f"{target.name} (not installed)",
                state="normal" if here else "disabled")
            box.grid(row=i, column=0, sticky="w")
            self.wire[target.name] = var
            self._controls[f"wire:{target.name}"] = box
        row += 1

        # --- what will happen
        ttk.Separator(frame).grid(row=row, column=0, columnspan=3, sticky="ew",
                                  pady=12); row += 1
        self.summary = tk.StringVar(value="")
        summary = ttk.Label(frame, textvariable=self.summary, justify="left",
                            wraplength=600)
        summary.grid(row=row, column=0, columnspan=3, sticky="w")
        self._controls["summary"] = summary
        row += 1

        # --- buttons
        buttons = ttk.Frame(frame)
        buttons.grid(row=row, column=0, columnspan=3, sticky="e", pady=(16, 0))
        cancel = ttk.Button(buttons, text="Cancel", command=self._cancel)
        cancel.grid(row=0, column=0, padx=4)
        self._controls["cancel"] = cancel
        self.apply_button = ttk.Button(buttons, text="Set up",
                                       command=self._apply)
        self.apply_button.grid(row=0, column=1)
        self._controls["apply"] = self.apply_button

        self.result: setup_mod.Report | None = None
        self.home.trace_add("write", lambda *a: self._refresh())
        self.profile.trace_add("write", lambda *a: self._refresh())
        self._refresh()

    # ------------------------------------------------------------ for tests

    def control_names(self) -> list[str]:
        return sorted(self._controls)

    def agent_enabled(self, name: str) -> bool:
        return str(self._controls[f"wire:{name}"]["state"]) != "disabled"

    def form_values(self) -> dict:
        action = self.action.get()
        return {
            "home": self.home.get(),
            "profile": self.profile.get(),
            "action": action,
            "move_from": str(self.found[0]) if action == "move" and self.found
                         else None,
            "wire": [n for n, v in self.wire.items()
                     if v.get() and self.agent_enabled(n)],
        }

    def destroy(self) -> None:
        self.root.destroy()

    # ------------------------------------------------------------ behaviour

    def _browse(self) -> None:
        from tkinter import filedialog
        start = Path(self.home.get() or ".").expanduser()
        while not start.exists() and start != start.parent:
            start = start.parent
        chosen = filedialog.askdirectory(title="Where should the palace live?",
                                         initialdir=str(start))
        if chosen:
            self.home.set(chosen)

    def _refresh(self) -> None:
        """Keep the summary and the button honest about the current form.

        The button is disabled while the form cannot be honoured, and the
        reason is shown where the summary would be. Letting someone press it
        and then explaining in a dialog is strictly worse: it is the same
        sentence, arriving after the commitment instead of before it.
        """
        action = self.action.get()
        self.home_label.config(
            text="Move to:" if action == "move" else "Folder:")
        try:
            plan = setup_mod.plan_from_form(**self.form_values())
        except setup_mod.SetupError as e:
            self.summary.set(str(e))
            self.apply_button.state(["disabled"])
            return
        self.summary.set(setup_mod.describe(plan))
        self.apply_button.state(["!disabled"])

    def _apply(self) -> None:
        from tkinter import messagebox
        try:
            plan = setup_mod.plan_from_form(**self.form_values())
            self.result = setup_mod.apply_plan(plan)
        except Exception as e:                  # noqa: BLE001 — it is a dialog
            messagebox.showerror(TITLE, str(e))
            return
        body = "\n".join(f"• {line}" for line in self.result.done)
        if self.result.problems:
            body += "\n\nDid not finish:\n" + "\n".join(
                f"• {p}" for p in self.result.problems)
            body += ("\n\nThe palace itself is fine; `palace install` can "
                     "retry the rest.")
        messagebox.showinfo(TITLE, body)
        self.root.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.root.destroy()

    def show(self) -> setup_mod.Report | None:
        self.root.mainloop()
        return self.result


def run(default_home: Path, found: list) -> setup_mod.Report | None:
    """Open the window and wait. None means the person said no."""
    return SetupWindow(default_home, found).show()


def available() -> bool:
    """Whether a window can be opened here at all."""
    try:
        import tkinter
        root = tkinter.Tk()
        root.destroy()
        return True
    except Exception:
        return False
