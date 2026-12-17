"""Sync dialog (desktop).

Lets the user configure the private sync repo (owner/repo or full
GitHub URL) and a personal access token (fine-grained, Contents
read/write on the private repo), test the connection, and run a
sync (pull remote, merge with local, push). After a sync the
``on_synced`` callback (if given) is called with the merge report.
"""

import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

from .app_core import BG, DANGER, FONT_FAMILY, FONT_SEMIBOLD, MUTED, SURFACE, TEXT
from . import sync
from .sync_api import GitHubAPIError, GitHubClient


class SyncDialog(tk.Toplevel):
    """Configure and run the cross-device sync."""

    def __init__(self, parent, on_synced=None):
        super().__init__(parent)
        self.title("Sync with Android")
        self.configure(bg=BG)
        self.transient(parent)
        self.resizable(False, False)
        self.on_synced = on_synced
        self.result = None  # dict when the user presses Sync now
        self._saved_config = sync.load_sync_config()

        body = ttk.Frame(self, padding=(20, 16))
        body.pack(fill="both", expand=True)

        bold = tkfont.Font(family=FONT_SEMIBOLD, size=9)
        self._bold = bold

        ttk.Label(body, text="Private sync repository (GitHub)", font=bold).pack(anchor="w")
        ttk.Label(
            body, text="A private repo, e.g. https://github.com/MREnriza/jobtrackerprivate.git",
            background=SURFACE, foreground=MUTED, font=(FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(2, 8))

        self.repo_var = tk.StringVar(value=self._saved_config.get("repo", "MREnriza/jobtrackerprivate"))
        ttk.Label(body, text="Repository").pack(anchor="w")
        repo_entry = ttk.Entry(body, textvariable=self.repo_var, width=46)
        repo_entry.pack(anchor="w", pady=(2, 0))

        ttk.Label(body, text="Personal access token").pack(anchor="w", pady=(10, 2))
        # Prefilled (masked) so saving never wipes a stored token; a blank
        # field keeps the saved one.
        self.token_var = tk.StringVar(value=self._saved_config.get("token", ""))
        token_entry = ttk.Entry(body, textvariable=self.token_var, width=46, show="*")
        token_entry.pack(anchor="w", pady=(2, 0))
        ttk.Label(
            body, text="Leave empty to keep the saved token.",
            background=SURFACE, foreground=MUTED, font=(FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(2, 0))

        self.status = tk.Label(body, text="", bg=SURFACE, fg=MUTED, font=(FONT_FAMILY, 8), anchor="w")
        self.status.pack(anchor="w", pady=(8, 0))

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Save settings", command=self._save, style="Ghost.TButton").pack(side="left")
        ttk.Button(buttons, text="Test connection", command=self._test, style="Ghost.TButton").pack(side="left", padx=(6, 0))
        sync_btn = ttk.Button(buttons, text="Sync now", command=self._sync, style="Accent.TButton")
        sync_btn.pack(side="right")
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right", padx=(6, 0))

        self.bind("<Escape>", lambda e: self.destroy())

        # Centre over the parent and make modal.
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

    def _config(self):
        return sync.effective_sync_config(
            self.repo_var.get(), self.token_var.get(), self._saved_config)

    def _save(self):
        config = self._config()
        sync.save_sync_config(config)
        self._saved_config = config
        self._set_status("Settings saved.", MUTED)

    def _test(self):
        config = self._config()
        try:
            client = GitHubClient(config["repo"], config["token"])
            files = client.list_files()
            names = ", ".join(files) if files else "(none yet)"
            self._set_status(f"Connected. Repo files: {names}", MUTED)
        except (ValueError, GitHubAPIError, RuntimeError) as exc:
            self._set_status(f"Connection failed: {exc}", "error")

    def _sync(self):
        config = self._config()
        sync.save_sync_config(config)
        self._saved_config = config
        try:
            report = sync.sync_once()
        except Exception as exc:
            self._set_status(f"Sync failed: {exc}", "error")
            return
        self.result = report
        self._set_status(self._summarize(report), MUTED)
        if self.on_synced is not None:
            self.on_synced(report)

    def _summarize(self, report):
        parts = []
        if report.get("job_conflicts"):
            parts.append(f"{len(report['job_conflicts'])} job conflict(s)")
        if report.get("person_conflict"):
            parts.append("person conflict")
        if report.get("ai_conflict"):
            parts.append("AI settings conflict")
        if report.get("cv_conflict"):
            parts.append("CV conflict")
        if not parts:
            return "Sync complete (no conflicts)."
        return "Sync complete with " + ", ".join(parts) + " (local won)."

    def _set_status(self, text, fg=MUTED):
        if fg == "error":
            fg = DANGER
        self.status.configure(text=text, foreground=fg)
