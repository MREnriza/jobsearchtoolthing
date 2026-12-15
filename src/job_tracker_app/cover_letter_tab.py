"""Component 3 — Cover Letter Creation tab.

UI for the pipeline in ``app_core.generate_cover_letter_docx``. Card 1
("Your Details") holds the contact fields printed into the letterhead
(validated as you type, auto-saved to ``user_data/user_details.json``
once valid) plus the CV import/check (exactly one PDF in
``user_data/userCV/``, re-checked every 2 s). The tab also checks that
an AI API key is set (re-checkable any time via the refresh-icon button
next to "Open AI settings"), takes a job-posting URL, then runs generation on
a background thread — progress and result come back via a queue polled
with ``after`` — and offers to open the generated DOCX or its folder
in ``user_data/cover letters/``.
"""
import os
import queue
import shutil
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .app_core import (
    ACCENT,
    AI_CONFIG_FILE,
    APP_TITLE,
    BG,
    BORDER,
    COVER_LETTER_DIR,
    DANGER,
    DEFAULT_AI_CONFIG,
    MUTED,
    SUCCESS,
    SURFACE,
    SURFACE_ALT,
    TEXT,
    USER_CV_DIR,
    USER_DETAIL_FIELDS,
    cover_salutation,
    ensure_ai_config,
    ensure_cover_directories,
    extract_pdf_text,
    find_cv_files,
    generate_cover_letter_docx,
    normalize_user_details,
    read_ai_config,
    read_user_details,
    save_user_details,
    validate_user_details,
)

class CoverLetterTab(ttk.Frame):
    """Generate a cover-letter DOCX from your details/CV and a posting URL."""

    CV_WATCH_INTERVAL_MS = 2000

    def __init__(self, parent, root):
        super().__init__(parent)
        self.root = root

        self.url_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready.")
        self.busy = False
        self._cv_ready = False
        self._ai_ready = False
        self._ai_note = "AI settings are not ready."
        self._cv_signature = None
        self._last_docx = None
        self._progress_queue = queue.Queue()
        self._status_is_default = True
        self._details_save_job = None
        self._details_load_error = None
        self._api_key_tooltip = None
        self._api_key_tooltip_job = None

        # Contact details for the letterhead, loaded from
        # user_data/user_details.json; validation/saving lives in app_core.
        try:
            saved_details = read_user_details()
        except Exception as exc:  # e.g. corrupt JSON: start blank, surface it in the UI
            saved_details = {}
            self._details_load_error = str(exc)
        self.detail_vars = {
            key: tk.StringVar(value=saved_details.get(key, ""))
            for key, _label in USER_DETAIL_FIELDS
        }
        self._detail_entries = {}

        self._make_fonts()
        self._build_ui()
        self.refresh()
        self.bind("<Destroy>", self._cancel_details_save_on_destroy, add="+")
        self.after(self.CV_WATCH_INTERVAL_MS, self._watch_cv_folder)

    def _cancel_details_save_on_destroy(self, event):
        if event.widget is self and self._details_save_job is not None:
            try:
                self.after_cancel(self._details_save_job)
            except tk.TclError:
                pass
            self._details_save_job = None

    def _make_fonts(self):
        base = tkfont.nametofont("TkDefaultFont")
        self._title_font = base.copy()
        self._title_font.configure(size=12, weight="bold")
        self._section_font = base.copy()
        self._section_font.configure(size=10, weight="bold")
        self._body_font = base.copy()
        self._body_font.configure(size=9)
        self._small_font = base.copy()
        self._small_font.configure(size=8)

    def _card(self, parent, title, subtitle=None):
        # A grooved group box on the silver face. The returned body's
        # _header_frame attribute holds the title row, so callers can place
        # actions next to the title (see step 3 in _build_ui).
        card = tk.Frame(
            parent,
            bg=SURFACE,
            relief="groove",
            bd=2,
            padx=12,
            pady=10,
        )
        card.pack(fill="x", pady=(0, 10))
        header = tk.Frame(card, bg=SURFACE)
        header.pack(fill="x")
        tk.Label(header, text=title, font=self._section_font, bg=SURFACE, fg=TEXT).pack(side="left")
        if subtitle:
            tk.Label(
                card,
                text=subtitle,
                font=self._small_font,
                bg=SURFACE,
                fg=MUTED,
                justify="left",
                anchor="w",
            ).pack(fill="x", anchor="w", pady=(3, 0))
        body = tk.Frame(card, bg=SURFACE)
        body.pack(fill="x", pady=(10, 0))
        body._header_frame = header
        return body

    def _build_ui(self):
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.inner = ttk.Frame(self.canvas, padding=(12, 10, 12, 14))
        self._canvas_window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind("<Button-5>", lambda e: self.canvas.yview_scroll(3, "units"))

        header = tk.Frame(self.inner, bg=BG)
        header.pack(fill="x", pady=(0, 8))
        tk.Label(header, text="Cover Letter Creation", font=self._title_font, bg=BG, fg=TEXT).pack(anchor="w")
        tk.Label(
            header,
            text="Generate a tailored letter from your CV and a public job-posting URL.",
            font=self._body_font,
            bg=BG,
            fg=MUTED,
            anchor="w",
        ).pack(anchor="w", pady=(5, 0))

        self.details_card = self._card(
            self.inner,
            "1. Your Details",
            "Printed in the letterhead of every letter. Stored only on this PC "
            "(user_data/user_details.json) and saved automatically once valid.",
        )

        fields = tk.Frame(self.details_card, bg=SURFACE)
        fields.pack(fill="x")
        fields.columnconfigure(0, weight=1)
        fields.columnconfigure(1, weight=1)
        for index, (key, label) in enumerate(USER_DETAIL_FIELDS):
            row, col = divmod(index, 2)
            tk.Label(
                fields, text=label, font=self._small_font, bg=SURFACE, fg=MUTED,
            ).grid(row=row * 2, column=col, sticky="w", padx=(0 if col == 0 else 10, 0))
            entry = ttk.Entry(
                fields, textvariable=self.detail_vars[key], font=self._body_font
            )
            entry.grid(
                row=row * 2 + 1, column=col, sticky="ew",
                padx=(0 if col == 0 else 10, 0), pady=(2, 8),
            )
            self._detail_entries[key] = entry
            self.detail_vars[key].trace_add("write", lambda *_: self._on_details_changed())

        self.details_status_label = tk.Label(
            fields, text="", font=self._small_font, bg=SURFACE, fg=MUTED,
            anchor="w", justify="left", wraplength=760,
        )
        self.details_status_label.grid(row=4, column=0, columnspan=2, sticky="w")

        tk.Label(
            self.details_card,
            text="CV — one PDF only. Put it in user_data/userCV or import it here:",
            font=self._section_font, bg=SURFACE, fg=TEXT, anchor="w",
        ).pack(fill="x", pady=(12, 6))
        self.cv_state_frame = tk.Frame(self.details_card, bg=SURFACE)
        self.cv_state_frame.pack(fill="x")

        url_body = self._card(
            self.inner,
            "2. Job posting URL",
            "Paste the full URL of the vacancy. The letter and AI prompt use the posting as context.",
        )
        url_row = tk.Frame(url_body, bg=SURFACE)
        url_row.pack(fill="x")
        self.url_entry = ttk.Entry(url_row, textvariable=self.url_var, font=self._body_font)
        self.url_entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.url_var.trace_add("write", lambda *_: self._update_generate_state())

        actions = tk.Frame(url_body, bg=SURFACE)
        actions.pack(fill="x", pady=(12, 0))
        self.generate_button = ttk.Button(
            actions,
            text="Generate cover letter",
            style="Accent.TButton",
            command=self._generate,
        )
        self.generate_button.pack(side="left")
        ttk.Button(
            actions,
            text="Open AI settings",
            style="Ghost.TButton",
            command=self._open_settings,
        ).pack(side="left", padx=(8, 0))
        # Icon-only "Check API key" button: re-reads ai_settings.json so a key
        # saved in the editor opened above takes effect without switching
        # tabs or restarting. width=3 stops clam stretching the button to the
        # symbol font's (huge) advance width for this glyph.
        self.check_api_key_button = ttk.Button(
            actions,
            text="\u27f3",  # clockwise gapped circle arrow (refresh)
            style="Icon.TButton",
            width=3,
            command=self._check_api_key,
        )
        self.check_api_key_button.pack(side="left", padx=(8, 0))
        self.check_api_key_button.bind("<Enter>", self._schedule_api_key_tooltip)
        self.check_api_key_button.bind("<Leave>", self._cancel_api_key_tooltip)
        self.check_api_key_button.bind("<FocusIn>", self._schedule_api_key_tooltip)
        self.check_api_key_button.bind("<FocusOut>", self._cancel_api_key_tooltip)
        self.check_api_key_button.bind("<ButtonPress>", self._cancel_api_key_tooltip, add="+")
        self.check_api_key_button.bind("<Destroy>", self._cancel_api_key_tooltip, add="+")
        self.ai_note_label = tk.Label(
            url_body,
            text="",
            font=self._small_font,
            bg=SURFACE,
            fg=MUTED,
            anchor="w",
            justify="left",
        )
        self.ai_note_label.pack(fill="x", pady=(8, 0))

        status_body = self._card(self.inner, "3. Status and output")

        # Open buttons sit in the "3. Status and output" header row, so they
        # are visible without scrolling down to the status text.
        result_actions = tk.Frame(status_body._header_frame, bg=SURFACE)
        result_actions.pack(side="right")
        self.open_docx_button = ttk.Button(
            result_actions,
            text="Open file",
            style="Ghost.TButton",
            command=self._open_last_docx,
            state="disabled",
        )
        self.open_docx_button.pack(side="left")
        self.open_folder_button = ttk.Button(
            result_actions,
            text="Open folder location",
            style="Ghost.TButton",
            command=self._open_output_folder,
        )
        self.open_folder_button.pack(side="left", padx=(8, 0))

        self.status_label = tk.Label(
            status_body,
            textvariable=self.status_var,
            font=self._body_font,
            bg=SURFACE,
            fg=MUTED,
            anchor="w",
            justify="left",
            wraplength=760,
        )
        self.status_label.pack(fill="x")

    def _on_inner_configure(self, event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._canvas_window, width=event.width)

    def _on_mousewheel(self, event):
        delta = getattr(event, "delta", 0)
        if delta:
            self.canvas.yview_scroll(int(-1 * (delta / 120)), "units")

    def refresh(self):
        self._sync_details_ui()
        self._refresh_cv_state()
        self._check_ai_config()
        self._update_generate_state()

    def _set_status(self, text, color=MUTED, *, is_default=False):
        self.status_var.set(text)
        self.status_label.configure(fg=color)
        self._status_is_default = is_default

    def _default_status(self):
        if self.busy:
            return
        cv_files = find_cv_files()
        if len(cv_files) != 1:
            self._set_status(
                "Import a CV PDF to begin.", MUTED if not cv_files else DANGER, is_default=True
            )
        elif self._details_errors():
            self._set_status(
                f"Fill in Your Details: {self._details_errors()[0]}",
                DANGER if self._details_entered_something() else MUTED,
                is_default=True,
            )
        elif not self._ai_ready:
            self._set_status(self._ai_note, DANGER, is_default=True)
        elif not self.url_var.get().strip():
            self._set_status(
                "Paste a job-posting URL, then generate the letter.", MUTED, is_default=True
            )
        else:
            self._set_status("Ready to create a cover letter.", SUCCESS, is_default=True)

    # ------------------------------------------------------------- details
    def _details_values(self):
        return normalize_user_details({key: var.get() for key, var in self.detail_vars.items()})

    def _details_errors(self):
        return validate_user_details(self._details_values())

    def _details_entered_something(self):
        return any(var.get().strip() for var in self.detail_vars.values())

    def _sync_details_ui(self):
        """Show the first validation problem (or the saved state) under the fields."""
        if not hasattr(self, "details_status_label"):
            return []
        errors = self._details_errors()
        if self._details_load_error:
            self.details_status_label.configure(
                text=f"Could not load saved details: {self._details_load_error}", fg=DANGER
            )
        elif errors:
            self.details_status_label.configure(
                text=errors[0],
                fg=DANGER if self._details_entered_something() else MUTED,
            )
        else:
            self.details_status_label.configure(
                text="Details are saved on this PC and will be printed in the letterhead.",
                fg=SUCCESS,
            )
        self._update_generate_state()
        return errors

    def _on_details_changed(self):
        if self._details_save_job is not None:
            try:
                self.after_cancel(self._details_save_job)
            except tk.TclError:
                pass
            self._details_save_job = None
        errors = self._sync_details_ui()
        if not errors:
            self._details_save_job = self.after(500, self._save_details)
        if not self.busy and self._status_is_default:
            self._default_status()

    def _save_details(self):
        self._details_save_job = None
        if self._details_errors():
            return
        try:
            save_user_details(self._details_values())
        except Exception as exc:
            self.details_status_label.configure(text=str(exc), fg=DANGER)
            return
        self._details_load_error = None
        self._sync_details_ui()

    def _focus_first_invalid_detail(self, errors):
        for key, label in USER_DETAIL_FIELDS:
            if any(error.startswith(f"{label}:") for error in errors):
                entry = self._detail_entries.get(key)
                if entry is not None:
                    entry.focus_set()
                    entry.select_range(0, "end")
                return

    def _clear_cv_state(self):
        for child in self.cv_state_frame.winfo_children():
            child.destroy()

    def _refresh_cv_state(self):
        try:
            cv_files = find_cv_files()
        except OSError as exc:
            self._cv_ready = False
            self._clear_cv_state()
            tk.Label(
                self.cv_state_frame,
                text=f"Could not read the CV folder:\n{exc}",
                font=self._body_font,
                bg=SURFACE,
                fg=DANGER,
                justify="left",
                anchor="w",
            ).pack(anchor="w")
            self._update_generate_state()
            return

        signature = tuple(p.name for p in cv_files)
        self._cv_signature = signature
        self._cv_ready = len(cv_files) == 1
        self._clear_cv_state()

        if not cv_files:
            panel = tk.Frame(
                self.cv_state_frame,
                bg=SURFACE_ALT,
                relief="sunken",
                bd=2,
                padx=12,
                pady=10,
            )
            panel.pack(fill="x")
            tk.Label(
                panel,
                text="No CV imported yet. Add a PDF to user_data/userCV or use the button below.",
                font=self._body_font,
                bg=SURFACE_ALT,
                fg=TEXT,
                anchor="w",
                justify="left",
                wraplength=680,
            ).pack(anchor="w")
            ttk.Button(
                panel,
                text="Import CV PDF",
                style="Accent.TButton",
                command=self._import_cv,
            ).pack(anchor="w", pady=(12, 0))
            tk.Label(
                panel,
                text=f"Folder: {USER_CV_DIR}",
                font=self._small_font,
                bg=SURFACE_ALT,
                fg=MUTED,
                anchor="w",
                justify="left",
            ).pack(anchor="w", pady=(8, 0))
        elif len(cv_files) == 1:
            panel = tk.Frame(
                self.cv_state_frame,
                bg=SURFACE_ALT,
                relief="sunken",
                bd=2,
                padx=12,
                pady=10,
            )
            panel.pack(fill="x")
            tk.Label(
                panel,
                text=f"CV ready: {cv_files[0].name}",
                font=self._body_font,
                bg=SURFACE_ALT,
                fg=SUCCESS,
                anchor="w",
                justify="left",
                wraplength=680,
            ).pack(anchor="w")
            tk.Label(
                panel,
                text="Only one CV can be used at a time. The import field is hidden while this CV is present.",
                font=self._small_font,
                bg=SURFACE_ALT,
                fg=MUTED,
                anchor="w",
                justify="left",
                wraplength=680,
            ).pack(anchor="w", pady=(4, 0))
            ttk.Button(
                panel,
                text="Open CV folder",
                style="Ghost.TButton",
                command=self._open_cv_folder,
            ).pack(anchor="w", pady=(10, 0))
        else:
            panel = tk.Frame(
                self.cv_state_frame,
                bg=SURFACE_ALT,
                relief="sunken",
                bd=2,
                padx=12,
                pady=10,
            )
            panel.pack(fill="x")
            tk.Label(
                panel,
                text=f"{len(cv_files)} CV PDFs found. Remove all but one to continue.",
                font=self._body_font,
                bg=SURFACE_ALT,
                fg=DANGER,
                anchor="w",
                justify="left",
                wraplength=680,
            ).pack(anchor="w")
            for cv in cv_files:
                tk.Label(
                    panel,
                    text=f"• {cv.name}",
                    font=self._small_font,
                    bg=SURFACE_ALT,
                    fg=MUTED,
                    anchor="w",
                    justify="left",
                ).pack(anchor="w", pady=(3, 0))
            ttk.Button(
                panel,
                text="Open CV folder",
                style="Ghost.TButton",
                command=self._open_cv_folder,
            ).pack(anchor="w", pady=(10, 0))

        self._update_generate_state()
        self._default_status()

    def _watch_cv_folder(self):
        try:
            if not self.winfo_exists():
                return
            try:
                signature = tuple(p.name for p in find_cv_files())
            except OSError:
                signature = self._cv_signature
            if signature != self._cv_signature:
                self._refresh_cv_state()
            self.after(self.CV_WATCH_INTERVAL_MS, self._watch_cv_folder)
        except tk.TclError:
            pass

    def _check_ai_config(self):
        try:
            config = read_ai_config()
        except Exception as exc:
            self._ai_ready = False
            self._ai_note = str(exc)
            self.ai_note_label.configure(text=self._ai_note, fg=DANGER)
            return

        api_key = str(config.get("api_key") or "").strip()
        self._ai_ready = bool(api_key) and not api_key.upper().startswith(("YOUR_", "REPLACE_"))
        model = str(config.get("model") or DEFAULT_AI_CONFIG["model"])
        if self._ai_ready:
            if model.lower() == "auto":
                self._ai_note = "AI ready: auto (best available Groq model)"
            else:
                self._ai_note = f"AI ready: {model}"
            self.ai_note_label.configure(text=self._ai_note, fg=SUCCESS)
        else:
            self._ai_note = "Add your API key to ai_settings.json, then click \u27f3 to re-check."
            self.ai_note_label.configure(text=self._ai_note, fg=DANGER)

    def _check_api_key(self):
        """Re-read ai_settings.json and refresh the AI-ready hint and gating.

        Bound to the refresh-icon button next to "Open AI settings", so a key
        saved in that editor takes effect immediately instead of only on the
        next tab switch/restart. A non-default status (e.g. a "Created: ..."
        result) is left alone, except for the "Open ai_settings.json ..."
        prompt left by _open_settings, which the re-check supersedes.
        """
        refresh_status = self._status_is_default or self.status_var.get().startswith(
            "Open ai_settings.json"
        )
        self._check_ai_config()
        self._update_generate_state()
        if refresh_status and not self.busy:
            self._default_status()

    def _schedule_api_key_tooltip(self, event=None):
        self._cancel_api_key_tooltip()
        self._api_key_tooltip_job = self.after(500, self._show_api_key_tooltip)

    def _cancel_api_key_tooltip(self, event=None):
        if self._api_key_tooltip_job is not None:
            try:
                self.after_cancel(self._api_key_tooltip_job)
            except tk.TclError:
                pass
            self._api_key_tooltip_job = None
        self._hide_api_key_tooltip()

    def _hide_api_key_tooltip(self):
        tooltip, self._api_key_tooltip = self._api_key_tooltip, None
        if tooltip is not None:
            try:
                if tooltip.winfo_exists():
                    tooltip.destroy()
            except tk.TclError:
                pass

    def _show_api_key_tooltip(self):
        self._api_key_tooltip_job = None
        if self._api_key_tooltip is not None:
            return
        try:
            # To the right of the button, over the actions row's empty space,
            # so the tooltip never covers the AI-ready hint directly below it.
            x = (
                self.check_api_key_button.winfo_rootx()
                + self.check_api_key_button.winfo_width()
                + 4
            )
            y = self.check_api_key_button.winfo_rooty()
        except tk.TclError:
            return
        tooltip = tk.Toplevel(self)
        tooltip.wm_overrideredirect(True)
        tooltip.wm_geometry(f"+{x}+{y}")
        tk.Label(
            tooltip,
            text="Check API key",
            font=self._small_font,
            bg=SURFACE_ALT,
            fg=TEXT,
            padx=6,
            pady=3,
            relief="solid",
            bd=1,
        ).pack()
        self._api_key_tooltip = tooltip

    def _update_generate_state(self):
        if not hasattr(self, "generate_button"):
            return
        url_ready = bool(self.url_var.get().strip())
        can_generate = (
            self._cv_ready
            and not self._details_errors()
            and self._ai_ready
            and url_ready
            and not self.busy
        )
        self.generate_button.configure(state="normal" if can_generate else "disabled")

    def _import_cv(self):
        if find_cv_files():
            self._refresh_cv_state()
            messagebox.showinfo(
                APP_TITLE,
                "A CV already exists in user_data/userCV. Remove it first to import another one.",
                parent=self,
            )
            return

        source = filedialog.askopenfilename(
            title="Import CV PDF",
            parent=self,
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        )
        if not source:
            return
        source_path = Path(source)
        if source_path.suffix.lower() != ".pdf":
            messagebox.showerror(APP_TITLE, "Please choose a PDF file.", parent=self)
            return

        self._set_status("Checking CV PDF…", ACCENT)
        try:
            extract_pdf_text(source_path)
            ensure_cover_directories()
            destination = USER_CV_DIR / source_path.name
            shutil.copy2(source_path, destination)
        except Exception as exc:
            self._set_status("CV import failed.", DANGER)
            messagebox.showerror(APP_TITLE, f"Could not import that CV:\n{exc}", parent=self)
            return

        self.refresh()
        self._set_status(f"CV imported: {destination.name}", SUCCESS)

    def _generate(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning(APP_TITLE, "Paste a job-posting URL first.", parent=self)
            return
        if not self._cv_ready:
            self._refresh_cv_state()
            messagebox.showwarning(APP_TITLE, "Add exactly one CV PDF to user_data/userCV first.", parent=self)
            return
        detail_errors = self._details_errors()
        if detail_errors:
            self._sync_details_ui()
            self._focus_first_invalid_detail(detail_errors)
            messagebox.showwarning(
                APP_TITLE,
                "Please fix your details:\n\n" + "\n".join(detail_errors),
                parent=self,
            )
            return
        if not self._ai_ready:
            self._check_ai_config()
            messagebox.showwarning(APP_TITLE, self._ai_note, parent=self)
            return
        if self.busy:
            return

        self.busy = True
        self._progress_queue = queue.Queue()
        self.generate_button.configure(state="disabled")
        self._set_status("Starting…", ACCENT)

        thread = threading.Thread(
            target=self._worker, args=(url, self._details_values()), daemon=True
        )
        thread.start()
        self.after(100, self._poll_worker)

    def _worker(self, url, user_details):
        def report(message):
            self._progress_queue.put(("progress", message))

        try:
            docx_path, result = generate_cover_letter_docx(
                url, user_details=user_details, progress=report
            )
        except Exception as exc:
            self._progress_queue.put(("error", exc))
        else:
            self._progress_queue.put(("done", (docx_path, result)))

    def _poll_worker(self):
        try:
            while True:
                kind, payload = self._progress_queue.get_nowait()
                if kind == "progress":
                    self._set_status(str(payload), ACCENT)
                elif kind == "error":
                    self.busy = False
                    self._set_status("Cover-letter creation failed.", DANGER)
                    self._update_generate_state()
                    messagebox.showerror(
                        APP_TITLE,
                        f"Cover-letter creation failed:\n{payload}",
                        parent=self,
                    )
                elif kind == "done":
                    docx_path, result = payload
                    self.busy = False
                    self._last_docx = Path(docx_path)
                    self.open_docx_button.configure(state="normal")
                    self._update_generate_state()
                    model_note = result.get("model_note") or result.get("model") or ""
                    status = (
                        f"Created: {self._last_docx.name}\n"
                        f"Prepared for {cover_salutation(result)}."
                    )
                    if model_note:
                        status += f"\n{model_note}"
                    self._set_status(status, SUCCESS)
        except queue.Empty:
            pass

        if self.busy:
            self.after(100, self._poll_worker)

    def _open_path(self, path):
        try:
            path = Path(path)
            if not path.exists():
                raise FileNotFoundError(str(path))
            if sys.platform == "win32":
                os.startfile(str(path))  # noqa: S606 (opens in the user's default app)
            else:
                webbrowser.open(str(path))
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Could not open:\n{exc}", parent=self)

    def _open_cv_folder(self):
        ensure_cover_directories()
        self._open_path(USER_CV_DIR)

    def _open_output_folder(self):
        ensure_cover_directories()
        self._open_path(COVER_LETTER_DIR)

    def _open_last_docx(self):
        if self._last_docx is None:
            messagebox.showinfo(APP_TITLE, "Generate a cover letter first.", parent=self)
            return
        self._open_path(self._last_docx)

    def _open_settings(self):
        try:
            ensure_ai_config()
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Could not create AI settings:\n{exc}", parent=self)
            return
        self._open_path(AI_CONFIG_FILE)
        self._set_status(
            "Open ai_settings.json, add your API key, save, then click \u27f3 to re-check.",
            MUTED,
        )
