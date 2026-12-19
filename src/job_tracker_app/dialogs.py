"""Shared modal dialog helpers for the GUI tabs.

``show_error`` replaces ``tkinter.messagebox.showerror`` so every error
popup in the app offers a **Copy error** button that puts the exact
message text on the clipboard (handy for reporting a failure, where
retyping a long URL/error would be error-prone).
"""
import tkinter as tk
from tkinter import ttk

from .app_core import BORDER, DANGER, FONT_FAMILY, FONT_SEMIBOLD, SURFACE, TEXT


def show_error(title, message, parent=None):
    """Show a modal error dialog with Copy error / OK buttons.

    Blocks (via ``wait_window``) until the user dismisses it with OK,
    the dialog's close button, Return, or Escape — mirroring
    ``messagebox.showerror`` semantics for callers.
    """
    text = str(message)
    # If the parent itself currently holds the grab (e.g. an error shown
    # from inside the modal Import dialog), restore it afterwards:
    # grabbing this dialog steals it, and destroying this dialog would
    # otherwise leave the parent non-modal.
    parent_had_grab = False
    if parent is not None:
        try:
            grab = parent.tk.call("grab", "current")
            # tk.call may return the window as a 1-tuple; normalise first.
            if isinstance(grab, (list, tuple)):
                grab = grab[0] if grab else ""
            parent_had_grab = bool(grab) and str(grab) == str(parent)
        except tk.TclError:
            parent_had_grab = False
    dialog = tk.Toplevel(parent)
    dialog.title(title)
    dialog.configure(bg=SURFACE)
    dialog.resizable(False, False)
    if parent is not None:
        dialog.transient(parent)

    # Fluent dialog surface: white layer, 24px content padding, a red error
    # glyph beside the message, a hairline divider, then the command row.
    body = tk.Frame(dialog, bg=SURFACE, padx=24, pady=20)
    body.pack(fill="both", expand=True)

    message_row = tk.Frame(body, bg=SURFACE)
    message_row.pack(fill="x")

    # Filled red circle with a white "!" (a Canvas, because a Tk label has
    # no rounded icon shape).
    icon = tk.Canvas(message_row, width=20, height=20, bg=SURFACE,
                    highlightthickness=0, bd=0)
    icon.create_oval(1, 1, 19, 19, fill=DANGER, outline="")
    icon.create_text(10, 10, text="!", fill="#FFFFFF", font=(FONT_SEMIBOLD, 10))
    icon.pack(side="left", anchor="n", padx=(0, 12))

    tk.Label(
        message_row, text=text, bg=SURFACE, fg=TEXT, justify="left", anchor="w",
        font=(FONT_FAMILY, 10), wraplength=520,
    ).pack(side="left", fill="x", expand=True)

    tk.Frame(body, bg=BORDER, height=1).pack(fill="x", pady=(18, 14))

    buttons = tk.Frame(body, bg=SURFACE)
    buttons.pack(fill="x")

    def close():
        try:
            dialog.destroy()
        except tk.TclError:
            pass

    def copy_error():
        try:
            dialog.clipboard_clear()
            dialog.clipboard_append(text)
            dialog.update()
        except tk.TclError:
            return
        copy_button.configure(text="Copied!")
        try:
            dialog.after(1500, lambda: copy_button.winfo_exists()
                         and copy_button.configure(text="Copy error"))
        except tk.TclError:
            pass

    copy_button = ttk.Button(
        buttons, text="Copy error", command=copy_error, style="Ghost.TButton")
    copy_button.pack(side="left")
    ok_button = ttk.Button(
        buttons, text="OK", command=close, style="Accent.TButton")
    ok_button.pack(side="right")

    dialog.bind("<Escape>", lambda e: close())
    dialog.bind("<Return>", lambda e: close())

    # Centre over the parent window (or the screen) and make modal.
    dialog.update_idletasks()
    if parent is not None:
        try:
            x = parent.winfo_rootx() + (parent.winfo_width() - dialog.winfo_width()) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - dialog.winfo_height()) // 2
        except tk.TclError:
            x = y = 0
    else:
        x = (dialog.winfo_screenwidth() - dialog.winfo_width()) // 2
        y = (dialog.winfo_screenheight() - dialog.winfo_height()) // 2
    dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    try:
        dialog.wait_visibility()
        dialog.grab_set()
    except tk.TclError:
        pass
    try:
        ok_button.focus_set()
    except tk.TclError:
        pass
    try:
        dialog.wait_window()
    except tk.TclError:
        pass  # already dismissed
    if parent_had_grab:
        try:
            parent.grab_set()
        except tk.TclError:
            pass
