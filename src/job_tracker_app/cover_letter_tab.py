"""Component 3 — Cover Letter Creation tab.

UI for the pipeline in ``app_core.generate_cover_letter_docx``. Card 1
("Your Details") holds the contact fields printed into the letterhead
(validated as you type, auto-saved to ``user_data/user_details.json``
once valid) plus the CV import/check (exactly one PDF in
``user_data/userCV/``, re-checked every 2 s). The tab also checks that
an AI API key is set (re-checkable any time via the refresh-icon button
next to "Open AI settings"), takes a job-posting URL and/or a pasted job
description in card 2 (at least one required, and any URL must be a valid
http/https URL — see ``_job_input_error``), then runs generation on
a background thread — progress and result come back via a queue polled
with ``after`` — and offers to open the generated DOCX or its folder
in ``user_data/cover letters/``. Mouse-wheel scrolling is bound globally
while this tab is shown (the pasted-text box scrolls itself first).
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
    BORDER_STRONG,
    COVER_LETTER_DIR,
    DANGER,
    DEFAULT_AI_CONFIG,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    INTRO_PROFILE_FIELDS,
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
    is_valid_url,
    normalize_intro_profile,
    normalize_user_details,
    read_ai_config,
    read_intro_profile,
    read_user_details,
    save_intro_profile,
    save_user_details,
    validate_intro_profile,
    validate_user_details,
)
from .dialogs import show_error

class CoverLetterTab(ttk.Frame):
    """Cover Letter Creation tab: details + intro, CV, posting, AI, output.

    Card 1 (Your Details) auto-saves validated contact/intro fields;
    the CV folder is re-checked every 2 s. Generation runs on a daemon
    thread and reports through a queue polled with ``after`` — worker
    code must never touch widgets directly. The Generate button is
    gated by ``_update_generate_state`` (details, intro, exactly one
    CV, real API key, valid job input).
    """

    CV_WATCH_INTERVAL_MS = 2000

    def __init__(self, parent):
        super().__init__(parent)

        self.url_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready.")
        self.busy = False
        self._cv_import_busy = False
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
        self._wheel_bound = False
        self._wheel_funcids = {}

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

        # Optional brief-introduction profile, stored in the same file
        # under its own keys; every field may be left blank.
        try:
            saved_intro = read_intro_profile()
        except Exception as exc:
            saved_intro = {}
            self._intro_load_error = str(exc)
        else:
            self._intro_load_error = None
        self.intro_vars = {
            key: tk.StringVar(value=saved_intro.get(key, ""))
            for key, _label in INTRO_PROFILE_FIELDS
        }
        self._intro_entries = {}
        self._intro_save_job = None

        self._make_fonts()
        self._build_ui()
        self.refresh()
        self.bind("<Destroy>", self._cancel_details_save_on_destroy, add="+")
        self.after(self.CV_WATCH_INTERVAL_MS, self._watch_cv_folder)

    def _cancel_details_save_on_destroy(self, event):
        if event.widget is not self:
            return
        if self._details_save_job is not None:
            try:
                self.after_cancel(self._details_save_job)
            except tk.TclError:
                pass
            self._details_save_job = None
            # Flush a pending valid edit instead of losing it when the
            # window closes within the 500 ms debounce window.
            try:
                if not self._details_errors():
                    save_user_details(self._details_values())
            except Exception:
                pass
        if getattr(self, "_intro_save_job", None) is not None:
            try:
                self.after_cancel(self._intro_save_job)
            except tk.TclError:
                pass
            self._intro_save_job = None
            try:
                if not self._intro_errors():
                    save_intro_profile(self._intro_values())
            except Exception:
                pass
        self._on_mousewheel_unbind_all()

    def _make_fonts(self):
        # Fluent type scale: semibold headings, regular body/caption text.
        self._title_font = tkfont.Font(family=FONT_SEMIBOLD, size=14)
        self._section_font = tkfont.Font(family=FONT_SEMIBOLD, size=11)
        self._body_font = tkfont.Font(family=FONT_FAMILY, size=9)
        self._small_font = tkfont.Font(family=FONT_FAMILY, size=8)
        self._label_font = tkfont.Font(family=FONT_SEMIBOLD, size=9)

    def _card(self, parent, title, subtitle=None):
        # A Fluent card: white layer with a hairline stroke on the grey
        # canvas. The returned body's _header_frame attribute holds the
        # title row, so callers can place actions next to the title
        # (see step 3 in _build_ui).
        card = tk.Frame(
            parent,
            bg=SURFACE,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
            padx=20,
            pady=16,
        )
        card.pack(fill="x", pady=(0, 12))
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
            ).pack(fill="x", anchor="w", pady=(4, 0))
        body = tk.Frame(card, bg=SURFACE)
        body.pack(fill="x", pady=(12, 0))
        body._header_frame = header
        return body

    def _build_ui(self):
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.inner = ttk.Frame(self.canvas, padding=(20, 16, 20, 20))
        self._canvas_window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        # Mouse-wheel scrolling is bound globally while this tab is shown
        # (_on_mousewheel_bind_all, called from main.show_tab): binding only
        # the canvas never fires when the pointer is over a card/entry.

        header = tk.Frame(self.inner, bg=BG)
        header.pack(fill="x", pady=(0, 8))
        tk.Label(header, text="Cover Letter Creation", font=self._title_font, bg=BG, fg=TEXT).pack(anchor="w")
        tk.Label(
            header,
            text="Generate a tailored letter from your CV and a job posting — by URL and/or pasted description.",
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
                fields, text=label, font=self._label_font, bg=SURFACE, fg=TEXT,
            ).grid(row=row * 2, column=col, sticky="w", padx=(0 if col == 0 else 12, 0))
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

        # Optional brief-introduction profile: everything here may be
        # left blank, in which case the AI infers that part from the CV.
        tk.Frame(self.details_card, bg=BORDER, height=1).pack(fill="x", pady=(14, 10))
        tk.Label(
            self.details_card,
            text="Brief introduction (optional)",
            font=self._section_font, bg=SURFACE, fg=TEXT, anchor="w",
        ).pack(fill="x", anchor="w")
        tk.Label(
            self.details_card,
            text="Leave blank to let the AI infer your introduction from your CV. "
                 "Anything you enter here is used for the opening self-introduction "
                 "and saved with your details.",
            font=self._small_font, bg=SURFACE, fg=MUTED, justify="left", anchor="w",
            wraplength=760,
        ).pack(fill="x", anchor="w", pady=(4, 0))
        intro_fields = tk.Frame(self.details_card, bg=SURFACE)
        intro_fields.pack(fill="x", pady=(10, 0))
        intro_fields.columnconfigure(0, weight=1)
        intro_fields.columnconfigure(1, weight=1)
        intro_labels = dict(INTRO_PROFILE_FIELDS)
        intro_layout = (
            ("current_role", 0, 0), ("experience", 0, 1),
            ("strength_1", 1, 0), ("strength_2", 1, 1),
            ("strength_3", 2, 0), ("employer_context", 2, 1),
        )
        for key, row, col in intro_layout:
            tk.Label(
                intro_fields, text=intro_labels[key], font=self._label_font,
                bg=SURFACE, fg=TEXT,
            ).grid(row=row * 2, column=col, sticky="w", padx=(0 if col == 0 else 12, 0))
            entry = ttk.Entry(
                intro_fields, textvariable=self.intro_vars[key], font=self._body_font
            )
            entry.grid(
                row=row * 2 + 1, column=col, sticky="ew",
                padx=(0 if col == 0 else 10, 0), pady=(2, 8),
            )
            self._intro_entries[key] = entry
            self.intro_vars[key].trace_add("write", lambda *_: self._on_intro_changed())
        for i, key in enumerate(("achievement_1", "achievement_2", "achievement_3")):
            label_row = 6 + i * 2
            tk.Label(
                intro_fields, text=intro_labels[key], font=self._label_font,
                bg=SURFACE, fg=TEXT,
            ).grid(row=label_row, column=0, columnspan=2, sticky="w")
            entry = ttk.Entry(
                intro_fields, textvariable=self.intro_vars[key], font=self._body_font
            )
            entry.grid(
                row=label_row + 1, column=0, columnspan=2, sticky="ew", pady=(2, 8),
            )
            self._intro_entries[key] = entry
            self.intro_vars[key].trace_add("write", lambda *_: self._on_intro_changed())
        self.intro_status_label = tk.Label(
            intro_fields, text="", font=self._small_font, bg=SURFACE, fg=MUTED,
            anchor="w", justify="left", wraplength=760,
        )
        self.intro_status_label.grid(row=12, column=0, columnspan=2, sticky="w")

        job_body = self._card(
            self.inner,
            "2. Job Description",
            "Use the posting URL, paste the job description copied from the website, "
            "or both — at least one is required. The letter and AI prompt use it as context.",
        )
        tk.Label(
            job_body, text="Job posting URL", font=self._label_font,
            bg=SURFACE, fg=TEXT, anchor="w",
        ).pack(fill="x")
        url_row = tk.Frame(job_body, bg=SURFACE)
        url_row.pack(fill="x", pady=(2, 0))
        self.url_entry = ttk.Entry(url_row, textvariable=self.url_var, font=self._body_font)
        self.url_entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.url_var.trace_add("write", lambda *_: self._on_url_changed())

        or_row = tk.Frame(job_body, bg=SURFACE)
        or_row.pack(fill="x", pady=(14, 0))
        tk.Frame(or_row, bg=BORDER, height=1).pack(side="left", fill="x", expand=True)
        tk.Label(
            or_row, text="—— or ——", font=self._small_font, bg=SURFACE, fg=MUTED, padx=10,
        ).pack(side="left")
        tk.Frame(or_row, bg=BORDER, height=1).pack(side="left", fill="x", expand=True)

        desc_header = tk.Frame(job_body, bg=SURFACE)
        desc_header.pack(fill="x", pady=(10, 0))
        tk.Label(
            desc_header, text="Job description", font=self._label_font,
            bg=SURFACE, fg=TEXT, anchor="w",
        ).pack(side="left")
        self.paste_button = ttk.Button(
            desc_header,
            text="\u29C9 Paste from clipboard",
            command=self._paste_from_clipboard,
        )
        self.paste_button.pack(side="right")

        desc_frame = tk.Frame(job_body, bg=SURFACE)
        desc_frame.pack(fill="x", pady=(4, 0))
        self.job_description_text = tk.Text(
            desc_frame,
            height=8,
            width=80,
            wrap="word",
            font=self._body_font,
            bg=SURFACE,
            fg=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER_STRONG,
            highlightcolor=ACCENT,
            padx=8,
            pady=6,
            insertbackground=TEXT,
            undo=True,
        )
        desc_scrollbar = ttk.Scrollbar(
            desc_frame, orient="vertical", command=self.job_description_text.yview
        )
        self.job_description_text.configure(yscrollcommand=desc_scrollbar.set)
        desc_scrollbar.pack(side="right", fill="y")
        self.job_description_text.pack(side="left", fill="both", expand=True)
        self.job_description_text.bind("<<Modified>>", self._on_job_description_changed)
        self.job_description_text.bind("<MouseWheel>", self._on_job_description_mousewheel)
        self.job_description_text.bind("<Button-4>", self._on_job_description_mousewheel)
        self.job_description_text.bind("<Button-5>", self._on_job_description_mousewheel)

        actions = tk.Frame(job_body, bg=SURFACE)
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
            text="\U0001F504",  # clockwise circular arrows (refresh)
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
            job_body,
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

        # Yellow proofread disclaimer, shown only with the "Created: ..."
        # success message (see _set_status/disclaimer), packed above the
        # status text but below this card's header row (see
        # _set_disclaimer_visible). Pale-yellow fill with dark text keeps
        # it clearly yellow but still readable.
        self.disclaimer_label = tk.Label(
            status_body,
            text="\u26a0 Disclaimer: please proofread and edit the output and ensure information is correct before sending.",
            font=self._label_font,
            bg="#FFF2CC",
            fg=TEXT,
            anchor="w",
            justify="left",
            wraplength=760,
            padx=10,
            pady=6,
        )

    def _on_inner_configure(self, event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._canvas_window, width=event.width)

    def _on_mousewheel_bind_all(self):
        if self._wheel_bound:
            return
        # Keep the funcids from bind_all so unbinding removes only this
        # tab's handlers (a bare unbind_all would delete every tab's).
        self._wheel_funcids = {
            "<MouseWheel>": self.canvas.bind_all("<MouseWheel>", self._on_mousewheel, add="+"),
            "<Button-4>": self.canvas.bind_all("<Button-4>", self._on_mousewheel_linux, add="+"),
            "<Button-5>": self.canvas.bind_all("<Button-5>", self._on_mousewheel_linux, add="+"),
        }
        self._wheel_bound = True

    def _on_mousewheel_unbind_all(self):
        if not getattr(self, "_wheel_bound", False):
            return
        for sequence, funcid in getattr(self, "_wheel_funcids", {}).items():
            try:
                # Misc.unbind_all() has no funcid form in this Python, so
                # remove just our script via the same _unbind helper
                # Misc.unbind() uses for widget bindings. It must be
                # called on the root (owner of the bind_all callback
                # registry), or the funcid lingers and root.destroy()
                # tries to delete it a second time.
                self._root()._unbind(("bind", "all", sequence), funcid)
            except Exception:
                try:
                    self.canvas.unbind_all(sequence)
                except tk.TclError:
                    pass
        self._wheel_funcids = {}
        self._wheel_bound = False

    @staticmethod
    def _wheel_direction(event):
        # -1 scrolls up, +1 scrolls down, 0 = not a wheel event. Prefer
        # delta when present (MouseWheel); Button-4/5 carry num only.
        delta = getattr(event, "delta", 0)
        if delta > 0:
            return -1
        if delta < 0:
            return 1
        if getattr(event, "num", 0) == 4:
            return -1
        if getattr(event, "num", 0) == 5:
            return 1
        return 0

    @staticmethod
    def _wheel_steps(event):
        # Lines per event: 3 per Windows notch (delta is a multiple of 120).
        if getattr(event, "num", 0) in (4, 5):
            return 3
        delta = getattr(event, "delta", 0)
        if not delta:
            return 0
        return max(1, int(round(abs(delta) / 120))) * 3

    def _on_mousewheel(self, event):
        scroll = self._wheel_direction(event) * self._wheel_steps(event)
        if scroll:
            self.canvas.yview_scroll(scroll, "units")

    def _on_mousewheel_linux(self, event):
        scroll = self._wheel_direction(event) * self._wheel_steps(event)
        if scroll:
            self.canvas.yview_scroll(scroll, "units")

    def _on_job_description_mousewheel(self, event):
        # While the pasted text has room to scroll in the wheel's direction,
        # scroll it (and stop the class/all bindings from also scrolling the
        # tab). At its limits, fall through so the bind_all handler scrolls
        # the tab itself.
        direction = self._wheel_direction(event)
        steps = self._wheel_steps(event)
        if not direction or not steps:
            return None
        first, last = self.job_description_text.yview()
        if direction < 0 and first <= 0.0:
            return None
        if direction > 0 and last >= 1.0:
            return None
        self.job_description_text.yview_scroll(direction * steps, "units")
        return "break"

    def refresh(self):
        """Re-sync details/intro validation, AI-config, and CV state, then re-gate Generate."""
        self._sync_details_ui()
        self._sync_intro_ui()
        # Check the AI config before the CV state recomputes the default
        # status, so that status never describes a stale API-key state.
        self._check_ai_config()
        self._refresh_cv_state()
        self._update_generate_state()

    def reload(self):
        """Re-read saved details, intro, and AI config from disk into the UI.

        Used after a sync pulled new values from the remote repo.
        """
        try:
            details = read_user_details()
            for key, var in self.detail_vars.items():
                var.set(details[key])
            self._details_load_error = None
            intro = read_intro_profile()
            for key, var in self.intro_vars.items():
                var.set(intro[key])
            self._intro_load_error = None
        except Exception:
            pass
        self.refresh()

    def _set_status(self, text, color=MUTED, *, is_default=False, disclaimer=False):
        self.status_var.set(text)
        self.status_label.configure(fg=color)
        self._status_is_default = is_default
        # The yellow proofread disclaimer belongs only with the
        # "Created: ..." success message; every other status hides it.
        self._set_disclaimer_visible(disclaimer)

    def _set_disclaimer_visible(self, visible):
        if not hasattr(self, "disclaimer_label"):
            return
        if visible:
            if not self.disclaimer_label.winfo_manager():
                # Above the status/output text, directly beneath the
                # card header row (status_body is the frame below it).
                self.disclaimer_label.pack(fill="x", pady=(0, 8), before=self.status_label)
        elif self.disclaimer_label.winfo_manager():
            self.disclaimer_label.pack_forget()

    def _default_status(self):
        if self.busy:
            return
        # Use the signature cached by _refresh_cv_state/_watch_cv_folder
        # instead of rescanning the CV folder on every keystroke.
        if self._cv_signature == ("__unreadable__",):
            self._set_status("Could not read the CV folder (see above).", DANGER, is_default=True)
            return
        cv_count = len(self._cv_signature or ())
        if cv_count != 1:
            self._set_status(
                "Import a CV PDF to begin.", MUTED if not cv_count else DANGER, is_default=True
            )
        elif self._details_errors():
            self._set_status(
                f"Fill in Your Details: {self._details_errors()[0]}",
                DANGER if self._details_entered_something() else MUTED,
                is_default=True,
            )
        elif self._intro_errors():
            self._set_status(
                f"Introduction: {self._intro_errors()[0]}",
                DANGER if self._intro_entered_something() else MUTED,
                is_default=True,
            )
        elif not self._ai_ready:
            self._set_status(self._ai_note, DANGER, is_default=True)
        elif self._job_input_error():
            job_error = self._job_input_error()
            self._set_status(
                job_error,
                DANGER if (self.url_var.get().strip() or self._has_job_description_text()) else MUTED,
                is_default=True,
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

    # ------------------------------------------------------ introduction
    def _intro_values(self):
        return normalize_intro_profile({key: var.get() for key, var in self.intro_vars.items()})

    def _intro_errors(self):
        return validate_intro_profile(self._intro_values())

    def _intro_entered_something(self):
        return any(var.get().strip() for var in self.intro_vars.values())

    def _sync_intro_ui(self):
        """Show the first introduction problem (if any) under its fields."""
        if not hasattr(self, "intro_status_label"):
            return []
        errors = self._intro_errors()
        if getattr(self, "_intro_load_error", None):
            self.intro_status_label.configure(
                text=f"Could not load saved introduction: {self._intro_load_error}", fg=DANGER)
        elif errors:
            self.intro_status_label.configure(
                text=errors[0],
                fg=DANGER if self._intro_entered_something() else MUTED)
        else:
            self.intro_status_label.configure(text="")
        self._update_generate_state()
        return errors

    def _on_intro_changed(self):
        if self._intro_save_job is not None:
            try:
                self.after_cancel(self._intro_save_job)
            except tk.TclError:
                pass
            self._intro_save_job = None
        errors = self._sync_intro_ui()
        if not errors:
            self._intro_save_job = self.after(500, self._save_intro)
        if not self.busy and self._status_is_default:
            self._default_status()

    def _save_intro(self):
        self._intro_save_job = None
        if self._intro_errors():
            return
        try:
            save_intro_profile(self._intro_values())
        except Exception as exc:
            self.intro_status_label.configure(text=str(exc), fg=DANGER)
            return
        self._intro_load_error = None
        self._sync_intro_ui()

    def _focus_first_invalid_intro(self, errors):
        for key, label in INTRO_PROFILE_FIELDS:
            if any(error.startswith(f"{label}:") for error in errors):
                entry = self._intro_entries.get(key)
                if entry is not None:
                    entry.focus_set()
                    entry.select_range(0, "end")
                return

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

    def _make_cv_panel(self):
        panel = tk.Frame(
            self.cv_state_frame,
            bg=SURFACE_ALT,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
            padx=16,
            pady=12,
        )
        panel.pack(fill="x")
        return panel

    def _refresh_cv_state(self):
        try:
            cv_files = find_cv_files()
        except OSError as exc:
            self._cv_ready = False
            # Sentinel signature: differs from any real listing, so the
            # watcher retries once access is restored instead of pinning
            # the previous (stale) signature forever.
            self._cv_signature = ("__unreadable__",)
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
            # Mirror the success path: recompute a default status so a
            # stale "Ready..." cannot survive the folder becoming unreadable.
            if self._status_is_default and not self.busy:
                self._default_status()
            return

        signature = tuple(p.name for p in cv_files)
        self._cv_signature = signature
        self._cv_ready = len(cv_files) == 1
        self._clear_cv_state()

        if not cv_files:
            panel = self._make_cv_panel()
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
                state="disabled" if (self._cv_import_busy or self.busy) else "normal",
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
            panel = self._make_cv_panel()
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
            panel = self._make_cv_panel()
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
        # Only recompute the *default* status: a terminal status (e.g.
        # the "Created: ..." success message + disclaimer) must survive
        # a CV-folder refresh instead of being silently replaced.
        if self._status_is_default and not self.busy:
            self._default_status()

    def _watch_cv_folder(self):
        try:
            if not self.winfo_exists():
                return
            try:
                signature = tuple(p.name for p in find_cv_files())
            except OSError:
                signature = ("__unreadable__",)
            if signature != self._cv_signature:
                self._refresh_cv_state()
        except tk.TclError:
            pass
        # Always reschedule while we still exist, even if this round
        # raised: a transient Tcl/OS error must not kill the watcher.
        try:
            if self.winfo_exists():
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
            self._ai_note = "Add your API key to ai_settings.json, then click \U0001F504 to re-check."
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
            try:
                if self._api_key_tooltip.winfo_exists():
                    return
            except tk.TclError:
                pass
            self._api_key_tooltip = None  # stale reference to a destroyed tooltip
        try:
            if not self.check_api_key_button.winfo_ismapped():
                return  # tab hidden since the timer was scheduled
        except tk.TclError:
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
        # Reference it immediately, so a failure building the label below
        # cannot orphan a borderless on-screen window.
        self._api_key_tooltip = tooltip
        tooltip.wm_overrideredirect(True)
        tooltip.wm_geometry(f"+{x}+{y}")
        tk.Label(
            tooltip,
            text="Check API key",
            font=self._small_font,
            bg=SURFACE,
            fg=TEXT,
            padx=8,
            pady=4,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
        ).pack()
        self._api_key_tooltip = tooltip

    def _job_input_error(self):
        """Return why the URL/description inputs can't be used yet, or "".

        At least one of the two boxes must be filled, and any URL that is
        filled in must be valid (a pasted description needs no particular
        shape beyond being non-blank text). A malformed URL blocks
        generation even when a description is also pasted, so the mistake
        is fixed or cleared instead of silently ignored.
        """
        url = self.url_var.get().strip()
        if url and not is_valid_url(url):
            return (
                "Job posting URL: enter a full http:// or https:// URL, "
                "or clear it to use the pasted description alone."
            )
        if not url and not self._has_job_description_text():
            return "Paste a job-posting URL and/or the job description, then generate the letter."
        return ""

    def _has_job_description_text(self):
        """True if the pasted-description box holds any non-whitespace.

        Uses a Text-widget search instead of extracting the whole
        document, so validation on every keystroke stays cheap no
        matter how much text has been pasted.
        """
        if not hasattr(self, "job_description_text"):
            return False
        return bool(self.job_description_text.search(r"\S", "1.0", "end", regexp=True))

    def _on_url_changed(self):
        self._update_generate_state()
        if not self.busy and self._status_is_default:
            self._default_status()

    def _job_description_text(self):
        """Return the pasted job description, stripped (the field has no length limit)."""
        if not hasattr(self, "job_description_text"):
            return ""
        return self.job_description_text.get("1.0", "end-1c").strip()

    def _on_job_description_changed(self, event=None):
        if not hasattr(self, "job_description_text"):
            return
        # <<Modified>> fires on every edit (typing, Ctrl+V, paste button,
        # undo); clear the flag so the next edit fires again.
        try:
            if self.job_description_text.edit_modified():
                self.job_description_text.edit_modified(False)
        except tk.TclError:
            pass
        self._update_generate_state()
        if not self.busy and self._status_is_default:
            self._default_status()

    def _paste_from_clipboard(self):
        try:
            text = self.clipboard_get()
        except tk.TclError:
            text = ""
        if not text.strip():
            messagebox.showwarning(
                APP_TITLE,
                "The clipboard is empty. Copy the job description from the "
                "website first, then try again.",
                parent=self,
            )
            return
        self.job_description_text.insert("insert", text)
        self.job_description_text.see("insert")
        self.job_description_text.focus_set()
        self._update_generate_state()

    def _update_generate_state(self):
        if not hasattr(self, "generate_button"):
            return
        job_ready = not self._job_input_error()
        can_generate = (
            self._cv_ready
            and not self._details_errors()
            and not self._intro_errors()
            and self._ai_ready
            and job_ready
            and not self.busy
            and not self._cv_import_busy
        )
        self.generate_button.configure(state="normal" if can_generate else "disabled")

    def _import_cv(self):
        if self._cv_import_busy or self.busy:
            return  # one import (or generation) at a time: a second start
            # would replace the progress queue and orphan the first result
        try:
            existing = find_cv_files()
        except Exception as exc:
            show_error(
                APP_TITLE, f"Could not read the CV folder:\n{exc}", parent=self)
            return
        if existing:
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
            show_error(APP_TITLE, "Please choose a PDF file.", parent=self)
            return

        self._set_status("Checking CV PDF…", ACCENT)
        self._cv_import_busy = True
        self._progress_queue = queue.Queue()
        result_queue = self._progress_queue

        def _work():
            try:
                extract_pdf_text(source_path)
                ensure_cover_directories()
                # Re-check immediately before copying: a CV added
                # externally while the file dialog was open must not be
                # silently overwritten (or joined by a second PDF).
                if find_cv_files():
                    raise RuntimeError(
                        "A CV appeared in user_data/userCV while importing. "
                        "Remove it first to import another one."
                    )
                destination = USER_CV_DIR / source_path.name
                shutil.copy2(source_path, destination)
            except Exception as exc:
                result_queue.put(("cv_import_error", exc))
            else:
                result_queue.put(("cv_imported", destination.name))

        try:
            threading.Thread(target=_work, daemon=True).start()
        except Exception as exc:
            self._cv_import_busy = False
            self._set_status("CV import failed.", DANGER)
            show_error(APP_TITLE, f"Could not import that CV:\n{exc}", parent=self)
            return
        self.after(100, self._poll_worker)

    def _generate(self):
        if self.busy or self._cv_import_busy:
            return
        url = self.url_var.get().strip()
        job_description = self._job_description_text()
        if self._job_input_error():
            messagebox.showwarning(APP_TITLE, self._job_input_error(), parent=self)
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
        intro_errors = self._intro_errors()
        if intro_errors:
            self._sync_intro_ui()
            self._focus_first_invalid_intro(intro_errors)
            messagebox.showwarning(
                APP_TITLE,
                "Please fix your introduction:\n\n" + "\n".join(intro_errors),
                parent=self,
            )
            return
        if not self._ai_ready:
            self._check_ai_config()
            if not self._ai_ready:
                messagebox.showwarning(APP_TITLE, self._ai_note, parent=self)
                return
            # The re-check found a usable key: fall through and generate
            # instead of warning with the (now stale) "ready" note.

        self.busy = True
        self._progress_queue = queue.Queue()
        self.generate_button.configure(state="disabled")
        self._set_status("Starting…", ACCENT)

        thread = threading.Thread(
            target=self._worker,
            args=(url, job_description, self._details_values(), self._intro_values()),
            daemon=True,
        )
        try:
            thread.start()
        except Exception as exc:
            self.busy = False
            self._set_status("Cover-letter creation failed.", DANGER)
            self._update_generate_state()
            show_error(
                APP_TITLE, f"Could not start cover-letter creation:\n{exc}", parent=self)
            return
        self.after(100, self._poll_worker)

    def _worker(self, url, job_description, user_details, intro_profile):
        def report(message):
            self._progress_queue.put(("progress", message))

        try:
            docx_path, result = generate_cover_letter_docx(
                url,
                user_details=user_details,
                progress=report,
                job_description=job_description,
                intro_profile=intro_profile,
            )
        except Exception as exc:
            self._progress_queue.put(("error", exc))
        else:
            self._progress_queue.put(("done", (docx_path, result)))

    def _poll_worker(self):
        try:
            try:
                while True:
                    kind, payload = self._progress_queue.get_nowait()
                    if kind == "progress":
                        self._set_status(str(payload), ACCENT)
                    elif kind == "error":
                        self.busy = False
                        self._set_status("Cover-letter creation failed.", DANGER)
                        self._update_generate_state()
                        show_error(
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
                        self._set_status(status, SUCCESS, disclaimer=True)
                    elif kind == "cv_imported":
                        self._cv_import_busy = False
                        self.refresh()
                        if self._cv_ready:
                            self._set_status(f"CV imported: {payload}", SUCCESS)
                        else:
                            self._status_is_default = True
                            self._default_status()
                    elif kind == "cv_import_error":
                        self._cv_import_busy = False
                        self._set_status("CV import failed.", DANGER)
                        self._update_generate_state()
                        show_error(
                            APP_TITLE,
                            f"Could not import that CV:\n{payload}",
                            parent=self,
                        )
            except queue.Empty:
                pass
        except Exception as exc:
            # Never wedge the tab in "busy" because handling one poll
            # round raised: clear the flags and surface the failure.
            self.busy = False
            self._cv_import_busy = False
            try:
                self._set_status("Cover-letter creation failed.", DANGER)
                self._update_generate_state()
                show_error(
                    APP_TITLE, f"Cover-letter creation failed:\n{exc}", parent=self)
            except tk.TclError:
                pass

        if self.busy or self._cv_import_busy:
            try:
                if self.winfo_exists():
                    self.after(100, self._poll_worker)
            except tk.TclError:
                pass

    def _open_path(self, path):
        try:
            path = Path(path)
            if not path.exists():
                raise FileNotFoundError(str(path))
            if sys.platform == "win32":
                os.startfile(str(path))  # noqa: S606 (opens in the user's default app)
            elif not webbrowser.open(str(path)):
                raise OSError("no browser/application is associated with this path")
            return True
        except Exception as exc:
            show_error(APP_TITLE, f"Could not open:\n{exc}", parent=self)
            return False

    def _open_cv_folder(self):
        try:
            ensure_cover_directories()
        except Exception as exc:
            show_error(
                APP_TITLE, f"Could not create the CV folder:\n{exc}", parent=self)
            return
        self._open_path(USER_CV_DIR)

    def _open_output_folder(self):
        try:
            ensure_cover_directories()
        except Exception as exc:
            show_error(
                APP_TITLE, f"Could not create the output folder:\n{exc}", parent=self)
            return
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
            show_error(APP_TITLE, f"Could not create AI settings:\n{exc}", parent=self)
            return
        if self._open_path(AI_CONFIG_FILE):
            self._set_status(
                "Open ai_settings.json, add your API key, save, then click \U0001F504 to re-check.",
                MUTED,
            )
