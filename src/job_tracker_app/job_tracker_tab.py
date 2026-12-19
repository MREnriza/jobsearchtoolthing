"""Component 1 — Job Tracking tab.

Add applications (role/company/country; status and timestamp are
automatic), filter/sort the colour-coded table, edit cells inline
(double-clicking Status opens its drop-down straight away; leaving a
cell saves it), delete rows, and import CSVs (append with
de-duplication, or replace with a backup). Every change to a row is
one undoable activity (Ctrl+Z / Ctrl+Y; sorting is not), and every
change is saved straight back to ``user_data/job_tracker.csv`` via
``app_core.write_applications``. Also defines the reusable
``AutocompleteEntry`` widget and the ``ImportDialog``.
"""
import shutil
import tkinter as tk
import tkinter.font as tkfont
from collections import Counter
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from .app_core import (
    ACCENT,
    ACCENT_SOFT,
    APP_TITLE,
    BG,
    BORDER,
    BORDER_STRONG,
    COLUMNS,
    COUNTRIES,
    COUNTRY_ALIASES,
    COUNTRY_BY_LOOSE,
    CsvFormatError,
    DATA_FILE,
    DATE_FORMAT,
    DEFAULT_STATUSES,
    FONT_FAMILY,
    FONT_MONO,
    FONT_SEMIBOLD,
    MUTED,
    SUCCESS,
    SURFACE,
    SURFACE_HOVER,
    TEXT,
    fold,
    fold_loose,
    now_str,
    parse_date,
    rank_matches,
    read_applications,
    write_applications,
)
from .dialogs import show_error

# Row colours per application status: Fluent-style subtle tints (pale tint
# background with a dark, readable tinted foreground) rather than the old
# saturated pastel fills. Maps status -> (background, foreground).
STATUS_COLORS = {
    "Applied": ("#EAF1FB", "#14406B"),
    "Interviewing": ("#EFE9F8", "#432B7A"),
    "Offer": ("#FFF4E0", "#7A4A00"),
    "Accepted": ("#E6F4EA", "#0B4D1A"),
    "Rejected": ("#FDECEA", "#8B1A1A"),
    "Withdrawn": ("#EDEBE9", "#616161"),
}

# Built-in country suggestions keyed by loose-folded name. Precomputed once
# so _suggest() doesn't re-fold the whole country list on every keystroke.
_COUNTRY_SUGGESTION_BASE = {fold_loose(name): (name, 0) for name in COUNTRIES}


def _status_tag_name(status):
    """Map a free-text status to its colour tag name, or None if unknown."""
    s = (status or "").strip().lower()
    if not s:
        return None
    if "accept" in s or "hired" in s:
        return "status_accepted"
    if "offer" in s:
        return "status_offer"
    if "interview" in s:
        return "status_interviewing"
    if "reject" in s:
        return "status_rejected"
    if "withdraw" in s:
        return "status_withdrawn"
    if "appl" in s or s in ("pending", "submitted", "sent", "screening"):
        return "status_applied"
    return None


class AutocompleteEntry(ttk.Entry):
    """
    A text box that suggests values while you type.

    suggest_fn(text) returns a list of suggestion strings. Click a suggestion,
    or use Up/Down and Enter, to pick it. Esc closes the list. Any extra
    key bindings added to this widget must use add="+".
    """

    MAX_ROWS = 8

    def __init__(self, parent, suggest_fn, **kwargs):
        super().__init__(parent, **kwargs)
        self._suggest = suggest_fn
        self._items = []
        self._sel = -1
        self._shown = False
        self._popup = None
        self._last_text = self.get()
        self.bind("<KeyRelease>", self._on_key_release)
        self.bind("<Down>", self._on_down)
        self.bind("<Up>", self._on_up)
        self.bind("<Return>", self._on_return)
        self.bind("<KP_Enter>", self._on_return)
        self.bind("<Escape>", self._on_escape)
        self.bind("<FocusOut>", lambda e: self._hide(), add="+")
        self.bind("<Destroy>", self._on_destroy, add="+")

    # -- public
    def reset(self):
        """Call after the text was changed from code (e.g. cleared)."""
        self._last_text = self.get()
        self._hide()

    # -- events
    def _on_key_release(self, event):
        text = self.get()
        if text == self._last_text:
            return  # arrow keys, Shift, etc.
        self._last_text = text
        if not text.strip():
            self._hide()
            return
        items = self._suggest(text)
        if len(items) == 1 and items[0] == text.strip():
            items = []  # already typed exactly as suggested
        self._show(items)

    def _on_down(self, event):
        if not self._shown:
            self._show(self._suggest(self.get()))
            if self._shown:
                self._set_sel(0)
        elif self._items:
            self._set_sel(min(self._sel + 1, len(self._items) - 1))
        return "break"

    def _on_up(self, event):
        if self._shown:
            self._set_sel(self._sel - 1 if self._sel > 0 else -1)
            return "break"

    def _on_return(self, event):
        if self._shown and self._sel >= 0:
            self._accept(self._sel)
            return "break"      # just fill in the box; Enter again submits
        self._hide()

    def _on_escape(self, event):
        if self._shown:
            self._hide()
            return "break"

    def _on_click(self, event):
        index = self._popup.nearest(event.y)
        if 0 <= index < len(self._items):
            self._accept(index)
        self.focus_set()
        return "break"          # keep keyboard focus in the text box

    def _on_motion(self, event):
        index = self._popup.nearest(event.y)
        if 0 <= index < len(self._items):
            self._set_sel(index)

    def _on_destroy(self, event):
        if event.widget is self and self._popup is not None:
            try:
                self._popup.destroy()
            except tk.TclError:
                pass
            self._popup = None

    # -- popup handling
    def _accept(self, index):
        value = self._items[index]
        self.delete(0, "end")
        self.insert(0, value)
        self.icursor("end")
        self._last_text = value
        self._hide()

    def _set_sel(self, index):
        self._sel = index
        self._popup.selection_clear(0, "end")
        if index >= 0:
            self._popup.selection_set(index)
            self._popup.see(index)

    def _hide(self):
        if self._popup is not None:
            self._popup.place_forget()
        self._shown = False
        self._sel = -1

    def _show(self, items):
        items = items[: self.MAX_ROWS]
        if not items:
            self._hide()
            return
        top = self.winfo_toplevel()
        if self._popup is None:
            self._popup = tk.Listbox(
                top, activestyle="none", exportselection=False, takefocus=0,
                relief="flat", borderwidth=0, highlightthickness=1,
                highlightbackground=BORDER_STRONG, highlightcolor=BORDER_STRONG,
                background=SURFACE, foreground=TEXT, font=(FONT_FAMILY, 9),
                selectbackground=ACCENT_SOFT, selectforeground=TEXT,
            )
            self._popup.bind("<Button-1>", self._on_click)
            self._popup.bind("<Motion>", self._on_motion)
        self._items = items
        self._popup.delete(0, "end")
        for item in items:
            self._popup.insert("end", item)
        self._popup.configure(height=len(items))
        self._sel = -1
        self._popup.selection_clear(0, "end")

        self.update_idletasks()
        x = self.winfo_rootx() - top.winfo_rootx()
        y = self.winfo_rooty() - top.winfo_rooty() + self.winfo_height()
        height = self._popup.winfo_reqheight()
        if y + height > top.winfo_height():  # no room below: open upwards
            y = max(0, self.winfo_rooty() - top.winfo_rooty() - height)
        self._popup.place(x=x, y=y, width=max(self.winfo_width(), 180))
        self._popup.lift()
        self._shown = True


# --------------------------------------------------------------------------
# Import dialog (instructions + options)
# --------------------------------------------------------------------------
class ImportDialog(tk.Toplevel):
    """Shows import instructions, then lets the user pick a file."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Import from CSV")
        self.configure(bg=BG)
        self.transient(parent)
        self.resizable(False, False)
        self.result = None  # (path, mode) when the user chooses a file
        self.mode = tk.StringVar(value="append")

        body = ttk.Frame(self, padding=(20, 16))
        body.pack(fill="both", expand=True)

        bold = tkfont.Font(family=FONT_SEMIBOLD, size=9)
        self._bold = bold  # keep a reference

        ttk.Label(body, text="How to import a CSV file", font=bold).pack(anchor="w")

        text = tk.Text(
            body, width=82, height=24, wrap="word", relief="flat",
            borderwidth=0, highlightthickness=1, highlightbackground=BORDER_STRONG,
            highlightcolor=ACCENT, padx=12, pady=10, cursor="arrow",
            background=SURFACE, foreground=TEXT, font=(FONT_FAMILY, 9),
            insertbackground=TEXT,
        )
        text.pack(fill="both", expand=True, pady=(8, 10))
        text.tag_configure("b", font=bold)
        text.tag_configure("code", font=(FONT_MONO, 9), background=SURFACE_HOVER, foreground=TEXT)

        def add(s, *tags):
            text.insert("end", s, tags)

        add("Your file needs a header row (the first line) with these columns. "
            "Header names are not case-sensitive and the columns can be in any order.\n\n")
        add("Job Role", "b"); add("  (required)  also accepted: Role, Job Title, Position\n")
        add("Company", "b"); add("  (required)  also accepted: Employer\n")
        add("Country", "b")
        add("  (optional; needed for every application in the table)  rows without one "
            "are flagged for you to fill in.\n")
        add("Status", "b"); add("  (optional)  any text, e.g. Applied, Interviewing, Offer. Blank = Applied\n")
        add("Date Applied", "b")
        add("  (optional)  format YYYY-MM-DD HH:MM:SS. The time (or seconds) can be left "
            "out. Blank = the moment you import.\n\n")
        add("Example file:\n", "b")
        add("Job Role,Company,Country,Status,Date Applied\n"
            "Data Analyst,Acme Corp,Netherlands,Applied,2026-12-01 09:30:00\n"
            "UX Designer,Globex,Germany,Interviewing,2026-11-28 14:05:00\n", "code")
        add("\nGood to know\n", "b")
        add("•  Comma- and semicolon-separated files both work (Excel in many European "
            "countries saves CSV files with semicolons).\n")
        add("•  Rows where both Job Role and Company are empty are ignored.\n")
        add("•  Recognised date formats are normalised to YYYY-MM-DD HH:MM:SS; "
            "unrecognised dates are imported unchanged — double-click the cell "
            "in the table to fix them.\n")
        add("•  When adding to existing applications, exact duplicates (same role, "
            "company and date) are skipped.\n")
        add("•  Tip: use “Save sample template…” below to get a ready-made file to fill in.\n")
        text.configure(state="disabled")

        ttk.Label(body, text="What should happen to your current applications?", font=bold).pack(anchor="w", pady=(4, 0))
        ttk.Radiobutton(
            body, text="Add the imported rows to my existing applications",
            variable=self.mode, value="append",
        ).pack(anchor="w", pady=(4, 0))
        ttk.Radiobutton(
            body, text="Replace all existing applications (a backup copy of the current file is saved first)",
            variable=self.mode, value="replace",
        ).pack(anchor="w")

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Save sample template…", command=self._save_template, style="Ghost.TButton").pack(side="left")
        choose = ttk.Button(buttons, text="Choose CSV file…", command=self._choose, style="Accent.TButton")
        choose.pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=(0, 8))

        self.bind("<Escape>", lambda e: self.destroy())
        choose.focus_set()

        # Centre over the main window and make modal.
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

    def _choose(self):
        path = filedialog.askopenfilename(
            parent=self, title="Choose a CSV file to import",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if path:
            self.result = (path, self.mode.get())
            self.destroy()

    def _save_template(self):
        path = filedialog.asksaveasfilename(
            parent=self, title="Save sample template", defaultextension=".csv",
            initialfile="job_tracker_template.csv", filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        sample = [
            {"role": "Data Analyst", "company": "Acme Corp", "country": "Netherlands", "status": "Applied", "date": "2026-12-01 09:30:00"},
            {"role": "UX Designer", "company": "Globex", "country": "Germany", "status": "Interviewing", "date": "2026-11-28 14:05:00"},
        ]
        try:
            write_applications(path, sample)
        except OSError as exc:
            show_error(APP_TITLE, f"Could not save the template:\n{exc}", parent=self)
            return
        messagebox.showinfo(APP_TITLE, f"Template saved to:\n{path}", parent=self)


# --------------------------------------------------------------------------

class JobTrackerTab(ttk.Frame):
    """Job Tracking tab: add form, filterable/sortable colour-coded table.

    Records are dicts with an internal ``_id`` plus the five CSV fields.
    Every row change is one snapshot-based undo activity and saves
    immediately via ``save``; filters/sorts are view-only.
    """

    def __init__(self, parent, root):
        super().__init__(parent, padding=(20, 16))
        self.root = root
        self.records = []          # list of dicts: _id, role, company, country, status, date
        self._next_id = 1
        self.sort_key = "date"
        self.sort_desc = True
        self._editor = None        # (widget, StringVar, iid, key) while editing a cell
        self._editor_rejected = False  # last _commit_editor() rejected the edit (invalid/empty)
        self._muted = False        # suppress filter-triggered refreshes
        self._flash_job = None
        # Undo/redo history: snapshots of (records, _next_id) taken *before*
        # each change to a row. Sorting/filters never touch these stacks.
        self._undo_stack = []
        self._redo_stack = []
        self._undo_button = None
        self._redo_button = None

        self._load_initial()       # may raise before any UI is shown
        self._build_ui()
        self.refresh()
        missing = sum(1 for r in self.records if not r["country"])
        if missing:
            self.flash(f"{missing} application{'s have' if missing != 1 else ' has'} no country yet. "
                       "Double-click the Country cell to add one.")

    # ---------------------------------------------------------------- data
    def _load_initial(self):
        if DATA_FILE.exists():
            rows, _ = read_applications(DATA_FILE, blank_date="")
            self._add_rows(rows)
        else:
            write_applications(DATA_FILE, [])

    def _add_rows(self, rows):
        for row in rows:
            self.records.append(self._make_record(**row))

    def _make_record(self, role, company, country, status, date):
        rec = {"_id": self._next_id, "role": role, "company": company,
               "country": country, "status": status, "date": date}
        self._next_id += 1
        return rec

    def _by_id(self, iid):
        iid = int(iid)
        return next((r for r in self.records if r["_id"] == iid), None)

    def save(self):
        """Persist records atomically; False (with error dialog) if the file is locked."""
        try:
            write_applications(DATA_FILE, self.records)
            return True
        except OSError as exc:
            show_error(
                APP_TITLE,
                f"Could not save to:\n{DATA_FILE}\n\n{exc}\n\n"
                "If the file is open in another program (such as Excel), close it. "
                "Your changes are still in the app and will be saved with your next change.",
                parent=self,
            )
            return False

    # ------------------------------------------------------------ undo/redo
    # Any change to a row (add, cell edit, delete, import) is one activity:
    # call _push_history() *before* mutating self.records. Undo/redo swap
    # snapshots between the stacks and save. Sorting and filtering are view
    # changes only — sort_by()/refresh() never push or clear history (apart
    # from committing a cell edit already in progress, which is an edit).
    _HISTORY_LIMIT = 100

    def _snapshot(self):
        return ([dict(r) for r in self.records], self._next_id)

    def _push_history(self):
        """Record the pre-change state as one undoable activity."""
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > self._HISTORY_LIMIT:
            del self._undo_stack[0]
        self._redo_stack.clear()  # a new change invalidates redo
        self._update_undo_redo_buttons()

    def _restore(self, snapshot):
        records, next_id = snapshot
        self.records = [dict(r) for r in records]
        self._next_id = next_id

    def _update_undo_redo_buttons(self):
        if self._undo_button is not None:
            self._undo_button.configure(
                state="normal" if self._undo_stack else "disabled")
        if self._redo_button is not None:
            self._redo_button.configure(
                state="normal" if self._redo_stack else "disabled")

    def undo(self, event=None):
        """Undo the last row change (committing any pending cell edit first)."""
        # Finishing the cell being edited first (if any) turns it into an
        # activity, which this undo then immediately reverts. If that
        # pending edit was rejected (invalid/empty), there is nothing new
        # to undo — abort instead of undoing an older, unrelated change.
        self._commit_editor(refresh=False)
        if self._editor_rejected:
            self._update_undo_redo_buttons()
            return "break" if event is not None else None
        if not self._undo_stack:
            self.flash("Nothing to undo.")
            self._update_undo_redo_buttons()
            return "break" if event is not None else None
        self._redo_stack.append(self._snapshot())
        self._restore(self._undo_stack.pop())
        saved = self.save()
        self.refresh()
        self.flash("Undone." if saved else "Undone (not saved yet — see error).")
        self._update_undo_redo_buttons()
        return "break" if event is not None else None

    def redo(self, event=None):
        """Redo the last undone row change (same pending-edit rule as undo)."""
        # As in undo(), leaving the edited cell commits it first; a real
        # edit there clears the redo stack, so redo then has nothing to do.
        # A rejected pending edit aborts the redo (see undo()).
        self._commit_editor(refresh=False)
        if self._editor_rejected:
            self._update_undo_redo_buttons()
            return "break" if event is not None else None
        if not self._redo_stack:
            self.flash("Nothing to redo.")
            self._update_undo_redo_buttons()
            return "break" if event is not None else None
        self._undo_stack.append(self._snapshot())
        self._restore(self._redo_stack.pop())
        saved = self.save()
        self.refresh()
        self.flash("Redone." if saved else "Redone (not saved yet — see error).")
        self._update_undo_redo_buttons()
        return "break" if event is not None else None

    def _focus_search(self, event=None):
        # Ctrl+F is bound on the root, so guard it like undo/redo:
        # only focus the (possibly hidden) search entry on this tab.
        if not self.winfo_viewable() or self._other_window_grabbed():
            return None
        self.search_entry.focus_set()
        return "break"

    def _other_window_grabbed(self):
        """True when a modal dialog outside this tab holds the grab.

        The undo/redo keys are bind_all, so they would otherwise fire
        behind e.g. the modal Import dialog.
        """
        try:
            grab = self.tk.call("grab", "current")
        except tk.TclError:
            return False
        # tk.call may return the grab window wrapped in a 1-tuple.
        if isinstance(grab, (list, tuple)):
            grab = grab[0] if grab else ""
        grab = str(grab) if grab else ""
        if not grab:
            return False
        own = str(self)
        if grab == own or grab.startswith(own + "."):
            # A grab inside this tab is ours — except that only the
            # combobox popdown (which grabs while open) should not block
            # undo/redo; any other descendant grab is treated as modal.
            return ".popdown" not in grab
        return True

    def _on_undo_key(self, event=None):
        if not self.winfo_viewable() or self._other_window_grabbed():
            return None  # another tab/dialog is active; leave the key alone
        return self.undo(event)

    def _on_redo_key(self, event=None):
        if not self.winfo_viewable() or self._other_window_grabbed():
            return None
        return self.redo(event)

    # ------------------------------------------------------------------ UI
    def _card(self, parent, title):
        """A Fluent card: white layer, hairline stroke, semibold heading.

        Returns the body frame below the heading for the caller to fill.
        """
        card = tk.Frame(
            parent, bg=SURFACE, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER, highlightcolor=BORDER,
            padx=16, pady=14,
        )
        card.pack(fill="x", pady=(0, 12))
        tk.Label(
            card, text=title, bg=SURFACE, fg=TEXT,
            font=(FONT_SEMIBOLD, 11),
        ).pack(anchor="w")
        body = tk.Frame(card, bg=SURFACE)
        body.pack(fill="x", pady=(10, 0))
        return body

    def _field_label(self, parent, text, **grid_kw):
        tk.Label(
            parent, text=text, bg=SURFACE, fg=TEXT,
            font=(FONT_SEMIBOLD, 9),
        ).grid(**grid_kw)

    def _hint_label(self, parent, text, **grid_kw):
        tk.Label(
            parent, text=text, bg=SURFACE, fg=MUTED, justify="left", anchor="w",
            font=(FONT_FAMILY, 8),
        ).grid(**grid_kw)

    def _build_ui(self):
        self._hint_font = tkfont.Font(family=FONT_FAMILY, size=8)  # kept for the table hint below
        self._title_font = tkfont.Font(family=FONT_SEMIBOLD, size=14)
        self._body_font = tkfont.Font(family=FONT_FAMILY, size=9)

        # ---- Page header: Fluent title/subtitle on the left, commands right.
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", pady=(0, 10))
        title_block = tk.Frame(header, bg=BG)
        title_block.pack(side="left")
        tk.Label(
            title_block, text="Job Tracking", font=self._title_font, bg=BG, fg=TEXT,
        ).pack(anchor="w")
        tk.Label(
            title_block,
            text="Add applications and manage the ones you have already tracked.",
            font=self._body_font, bg=BG, fg=MUTED,
        ).pack(anchor="w", pady=(2, 0))

        # Undo/redo live in the header, like a Fluent command bar. They start
        # disabled and are enabled by _update_undo_redo_buttons() as the
        # history stacks change (Ctrl+Z / Ctrl+Y do the same).
        header_actions = tk.Frame(header, bg=BG)
        header_actions.pack(side="right")
        self._undo_button = ttk.Button(
            header_actions, text="\u21a9  Undo", command=self.undo,
            style="Ghost.TButton", state="disabled")
        self._undo_button.pack(side="left")
        self._redo_button = ttk.Button(
            header_actions, text="\u21aa  Redo", command=self.redo,
            style="Ghost.TButton", state="disabled")
        self._redo_button.pack(side="left", padx=(8, 0))

        # ---- Add panel
        add = self._card(self, "Add a new application")
        add.columnconfigure(0, weight=1)
        add.columnconfigure(1, weight=1)
        add.columnconfigure(2, weight=1)

        self.role_var = tk.StringVar()
        self.company_var = tk.StringVar()
        self.country_var = tk.StringVar()
        self._field_label(add, "Job Role", row=0, column=0, sticky="w")
        self._field_label(add, "Company", row=0, column=1, sticky="w", padx=(12, 0))
        self._field_label(add, "Country", row=0, column=2, sticky="w", padx=(12, 0))
        self.role_entry = ttk.Entry(add, textvariable=self.role_var)
        self.role_entry.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.company_entry = AutocompleteEntry(
            add, lambda t: self._suggest("company", t), textvariable=self.company_var)
        self.company_entry.grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=(4, 0))
        self.country_entry = AutocompleteEntry(
            add, lambda t: self._suggest("country", t), textvariable=self.country_var)
        self.country_entry.grid(row=1, column=2, sticky="ew", padx=(12, 0), pady=(4, 0))
        ttk.Button(add, text="Submit", command=self.submit, style="Accent.TButton").grid(row=1, column=3, padx=(12, 0), pady=(4, 0))
        self._hint_label(
            add,
            text="The status is set to “Applied” and the current date and time are recorded automatically. "
                 "Company and Country suggest earlier entries as you type; capitals do not matter.",
            row=2, column=0, columnspan=4, sticky="w", pady=(8, 0),
        )
        self.role_entry.bind("<Return>", lambda e: self.submit())
        self.company_entry.bind("<Return>", lambda e: self.submit(), add="+")
        self.country_entry.bind("<Return>", lambda e: self.submit(), add="+")

        # ---- Search & filter panel
        flt = self._card(self, "Search & filter")
        self.search_var = tk.StringVar()
        self.f_role = tk.StringVar()
        self.f_company = tk.StringVar()
        self.f_country = tk.StringVar()
        self.f_status = tk.StringVar(value="All")
        self.f_date = tk.StringVar()
        for var in (self.search_var, self.f_role, self.f_company, self.f_country,
                    self.f_status, self.f_date):
            var.trace_add("write", self._on_filter_change)

        labels = ("Search all columns", "Job Role", "Company", "Country", "Status", "Date Applied")
        for col, label in enumerate(labels):
            self._field_label(flt, label, row=0, column=col, sticky="w", padx=(0 if col == 0 else 8, 0))
            flt.columnconfigure(col, weight=1)
        self.search_entry = ttk.Entry(flt, textvariable=self.search_var)
        self.search_entry.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        ttk.Entry(flt, textvariable=self.f_role).grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(4, 0))
        ttk.Entry(flt, textvariable=self.f_company).grid(row=1, column=2, sticky="ew", padx=(8, 0), pady=(4, 0))
        ttk.Entry(flt, textvariable=self.f_country).grid(row=1, column=3, sticky="ew", padx=(8, 0), pady=(4, 0))
        self.status_filter = ttk.Combobox(flt, textvariable=self.f_status, state="readonly", values=["All"])
        self.status_filter.grid(row=1, column=4, sticky="ew", padx=(8, 0), pady=(4, 0))
        ttk.Entry(flt, textvariable=self.f_date).grid(row=1, column=5, sticky="ew", padx=(8, 0), pady=(4, 0))
        ttk.Button(flt, text="Clear filters", command=self.reset_filters, style="Ghost.TButton").grid(row=1, column=6, padx=(10, 0), pady=(4, 0))
        example = datetime.now().strftime("%Y-%m")
        self._hint_label(
            flt,
            text=f"Filters match any part of the value and ignore capitals. "
                 f"For dates, try a year, a month such as {example}, or a full day.",
            row=2, column=0, columnspan=7, sticky="w", pady=(8, 0),
        )

        # ---- Bottom bar (packed before the table so it never gets squeezed out)
        bottom = ttk.Frame(self)
        bottom.pack(side="bottom", fill="x", pady=(12, 0))
        ttk.Button(bottom, text="Delete selected", command=self.delete_selected, style="Ghost.TButton").pack(side="left")
        ttk.Button(bottom, text="Import CSV…", command=self.import_csv).pack(side="left", padx=(8, 0))
        self.count_var = tk.StringVar()
        ttk.Label(bottom, textvariable=self.count_var, style="Muted.TLabel").pack(side="left", padx=(16, 0))
        self.info_var = tk.StringVar()
        ttk.Label(bottom, textvariable=self.info_var, foreground=SUCCESS).pack(side="left", padx=(12, 0))
        ttk.Label(bottom, text=f"Data file: {DATA_FILE}", style="Muted.TLabel").pack(side="right")

        # ---- Table
        tk.Label(
            self, bg=BG, fg=MUTED, font=self._hint_font, justify="left", anchor="w",
            text="Double-click any cell to edit it — leaving the cell saves the change "
                 "(double-clicking Status opens its drop-down at once). "
                 "Ctrl+Z undoes, Ctrl+Y redoes. Click a column header to sort.",
        ).pack(anchor="w", pady=(12, 4))

        frame = tk.Frame(
            self, bg=SURFACE, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER, highlightcolor=BORDER,
        )
        frame.pack(fill="both", expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            frame, columns=[c[0] for c in COLUMNS], show="headings", selectmode="extended"
        )
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self._yview)
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=self._xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        for key, header, width in COLUMNS:
            self.tree.column(key, width=width, minwidth=90, stretch=key in ("role", "company"))
        self._update_headings()
        self.tree.tag_configure("odd", background="#FAFAFA")
        for name, (bg_color, fg_color) in STATUS_COLORS.items():
            tag = "status_" + name.lower()
            if name == "Withdrawn":
                self.tree.tag_configure(tag, background=bg_color, foreground=fg_color,
                                        font=(FONT_FAMILY, 9, "italic"))
            else:
                self.tree.tag_configure(tag, background=bg_color, foreground=fg_color)
        # Selection is shown by bold text only (see _sync_selection_tags);
        # the row otherwise keeps its status background/foreground, so a
        # status change is visible immediately, selected or not.
        self.tree.tag_configure("selected_row", font=(FONT_FAMILY, 9, "bold"))
        self.tree.tag_configure("selected_row_italic", font=(FONT_FAMILY, 9, "bold italic"))

        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<<TreeviewSelect>>", self._sync_selection_tags)
        self.tree.bind("<Delete>", self.delete_selected)
        self.tree.bind("<BackSpace>", self.delete_selected)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.tree.bind(seq, lambda e: self._commit_editor(), add=True)
        self.root.bind("<Control-f>", self._focus_search)
        # Undo/redo anywhere on this tab (guarded by _on_*_key when hidden,
        # so Ctrl+Z on the other tabs keeps its own meaning).
        for seq in ("<Control-z>", "<Control-Z>"):
            self.bind_all(seq, self._on_undo_key)
        for seq in ("<Control-y>", "<Control-Y>", "<Control-Shift-Z>"):
            self.bind_all(seq, self._on_redo_key)

    def _sync_selection_tags(self, event=None):
        """Bold the selected rows; leave their status colours untouched.

        Runs on <<TreeviewSelect>> and at the end of refresh() (which
        rebuilds the rows and restores the selection programmatically).
        """
        selected = set(self.tree.selection())
        for iid in self.tree.get_children(""):
            # ttk.Treeview has no tag_add/tag_remove wrappers, so rewrite
            # each item's tag tuple: base tags (status/odd) minus any
            # selection tag, plus the selection tag back if selected.
            tags = tuple(t for t in self.tree.item(iid, "tags")
                         if t not in ("selected_row", "selected_row_italic"))
            if iid in selected:
                tag = "selected_row_italic" if "status_withdrawn" in tags else "selected_row"
                tags += (tag,)
            if tags != self.tree.item(iid, "tags"):
                self.tree.item(iid, tags=tags)

    def _update_headings(self):
        for key, header, _ in COLUMNS:
            arrow = ""
            if key == self.sort_key:
                arrow = " ▼" if self.sort_desc else " ▲"
            self.tree.heading(key, text=header + arrow, anchor="w",
                              command=lambda k=key: self.sort_by(k))

    def _yview(self, *args):
        self._commit_editor()
        self.tree.yview(*args)

    def _xview(self, *args):
        self._commit_editor()
        self.tree.xview(*args)

    def flash(self, message):
        """Show a transient status message (auto-clears after 6 seconds)."""
        if self._flash_job:
            self.after_cancel(self._flash_job)
        self.info_var.set(message)
        self._flash_job = self.after(6000, self._clear_flash)

    def _clear_flash(self):
        self._flash_job = None
        self.info_var.set("")

    # ------------------------------------------------------ filter / sort
    def _on_filter_change(self, *_):
        if not self._muted:
            self.refresh()

    def reset_filters(self, refresh=True):
        """Clear search and all per-column filters (status back to All)."""
        self._muted = True
        for var in (self.search_var, self.f_role, self.f_company, self.f_country, self.f_date):
            var.set("")
        self.f_status.set("All")
        self._muted = False
        if refresh:
            self.refresh()

    def matches(self, rec):
        """True if a record passes search-all and every per-column filter."""
        q = self.search_var.get().strip().lower()
        if q and not any(q in rec[key].lower() for key, _, _ in COLUMNS):
            return False
        for key, var in (("role", self.f_role), ("company", self.f_company),
                         ("country", self.f_country), ("date", self.f_date)):
            needle = var.get().strip().lower()
            if needle and needle not in rec[key].lower():
                return False
        status = self.f_status.get()
        if status != "All" and rec["status"].lower() != status.lower():
            return False
        return True

    def sort_by(self, key):
        """Sort by a column (again to reverse; dates start newest-first). View-only."""
        # Sorting is a view change, not an edit: it must not create an undo
        # step or clear the redo stack (refresh() only commits a cell edit
        # already in progress, which is an edit in its own right).
        if self.sort_key == key:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_key = key
            self.sort_desc = key == "date"  # newest first for dates
        self.refresh()

    def status_options(self):
        """Built-in statuses plus any custom statuses present in the data."""
        known = {s.lower() for s in DEFAULT_STATUSES}
        extra = sorted(
            {r["status"] for r in self.records if r["status"] and r["status"].lower() not in known},
            key=str.lower,
        )
        return DEFAULT_STATUSES + extra

    def refresh(self):
        """Rebuild the table from records + current filters/sort, committing any cell edit."""
        # Focus deliberately moved elsewhere (e.g. a filter field being
        # typed in) must not be stolen back to the tree by this commit.
        self._commit_editor(refresh=False, focus_tree=False)

        options = ["All"] + self.status_options()
        self.status_filter["values"] = options
        if self.f_status.get() not in options:
            self._muted = True
            self.f_status.set("All")
            self._muted = False

        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())

        key = self.sort_key
        rows = [r for r in self.records if self.matches(r)]
        if key == "date":
            # Chronological for parseable dates; blank/unparseable dates
            # (kept as-is on import) fall back to datetime.min instead of
            # sorting lexicographically among the valid dates.
            rows.sort(
                key=lambda r: (parse_date(r["date"]) or datetime.min, r["_id"]),
                reverse=self.sort_desc,
            )
        else:
            rows.sort(key=lambda r: (r[key].lower(), r["_id"]), reverse=self.sort_desc)

        for i, rec in enumerate(rows):
            iid = str(rec["_id"])
            status_tag = _status_tag_name(rec["status"])
            if status_tag:
                tags = (status_tag,)
            elif i % 2:
                tags = ("odd",)
            else:
                tags = ()
            self.tree.insert(
                "", "end", iid=iid,
                values=[rec[k] for k, _, _ in COLUMNS],
                tags=tags,
            )
            if iid in selected:
                self.tree.selection_add(iid)

        self._update_headings()
        self._sync_selection_tags()
        self.count_var.set(
            f"Showing {len(rows)} of {len(self.records)} "
            f"application{'s' if len(self.records) != 1 else ''}")

    # -------------------------------------------------------- autocomplete
    def _usage(self, key, exclude_id=None):
        """Map case-insensitive value -> (most used spelling, times used)."""
        spellings = {}
        for rec in self.records:
            if rec["_id"] == exclude_id:
                continue
            value = " ".join(rec[key].split())
            if value:
                spellings.setdefault(fold(value), Counter())[value] += 1
        return {f: (c.most_common(1)[0][0], sum(c.values())) for f, c in spellings.items()}

    def _suggest(self, key, text):
        """Suggestions for the Company / Country boxes."""
        if key == "company":
            return rank_matches(text, self._usage("company").values())
        items = dict(_COUNTRY_SUGGESTION_BASE)   # predefined list...
        for _, (name, uses) in self._usage("country").items():       # ...plus earlier entries
            loose = fold_loose(name)
            known = items.get(loose)
            items[loose] = (known[0] if known else name, uses)
        return rank_matches(text, items.values(), COUNTRY_ALIASES)

    def normalize_value(self, key, text, exclude_id=None):
        """
        Tidy a typed Company / Country so capitals never create duplicates:
        "acme corp" becomes "Acme Corp" if you used that spelling before, and
        "netherlands" or "usa" become "Netherlands" and "United States".
        """
        text = " ".join(text.split())
        if not text:
            return text
        if key == "country":
            loose = fold_loose(text)
            if loose in COUNTRY_BY_LOOSE:
                return COUNTRY_BY_LOOSE[loose]
            known = self._usage("country", exclude_id).get(fold(text))
            if known:
                return known[0]
            return COUNTRY_ALIASES.get(loose, text)
        if key == "company":
            known = self._usage("company", exclude_id).get(fold(text))
            if known:
                return known[0]
        return text

    # ------------------------------------------------------------- submit
    def submit(self):
        """Add an application from the form (status Applied, timestamped now)."""
        # Finish any cell edit first (as import_csv does), so it becomes
        # its own earlier history entry instead of being committed
        # incidentally by the refresh() below, after the new row.
        self._commit_editor(refresh=False)
        role = self.role_var.get().strip()
        company = self.company_var.get().strip()
        country = self.country_var.get().strip()
        if not role or not company or not country:
            messagebox.showwarning(APP_TITLE, "Please enter a job role, a company and a country.")
            first_empty = (self.role_entry if not role
                           else self.company_entry if not company
                           else self.country_entry)
            first_empty.focus_set()
            return

        company = self.normalize_value("company", company)
        country = self.normalize_value("country", country)
        self._push_history()
        rec = self._make_record(role, company, country, "Applied", now_str())
        self.records.append(rec)
        saved = self.save()

        self.role_var.set("")
        self.company_var.set("")
        self.country_var.set("")
        self.company_entry.reset()
        self.country_entry.reset()
        if not self.matches(rec):
            self.reset_filters(refresh=False)  # make sure the new row is visible
        self.refresh()
        iid = str(rec["_id"])
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self._sync_selection_tags()
            self.tree.see(iid)
        self.flash(f"Added “{role}” at {company} ({country})."
                   if saved else f"Added “{role}” at {company} ({country}) — not saved yet (see error).")
        self.role_entry.focus_set()

    # ------------------------------------------------------------- delete
    def delete_selected(self, event=None):
        """Delete selected rows after confirmation (undoable)."""
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo(APP_TITLE, "Select one or more rows in the table first.")
            return
        n = len(selection)
        noun = "application" if n == 1 else "applications"
        # Clicking Delete leaves the edited cell: commit it first (its own
        # history entry) so a later undo restores the edited row, instead
        # of silently discarding the pending edit via refresh().
        self._commit_editor()
        if not messagebox.askyesno(
            APP_TITLE, f"Delete {n} selected {noun}? You can undo this afterwards with Ctrl+Z.",
            icon="warning"
        ):
            return
        ids = {int(i) for i in selection}
        self._push_history()
        self.records = [r for r in self.records if r["_id"] not in ids]
        saved = self.save()
        self.refresh()
        self.flash(f"Deleted {n} {noun}." if saved else f"Deleted {n} {noun} (not saved yet — see error).")

    # --------------------------------------------------- inline cell edit
    def _on_double_click(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        iid = self.tree.identify_row(event.y)
        column = self.tree.identify_column(event.x)  # "#1", "#2", ...
        if iid and column:
            self._begin_edit(iid, int(column[1:]) - 1)

    def _begin_edit(self, iid, col_index):
        self._commit_editor()
        if not self.tree.exists(iid):
            return
        key = COLUMNS[col_index][0]
        bbox = self.tree.bbox(iid, f"#{col_index + 1}")
        rec = self._by_id(iid)
        if not bbox or rec is None:
            return
        x, y, w, h = bbox

        var = tk.StringVar(value=rec[key])
        if key == "status":
            widget = ttk.Combobox(self.tree, textvariable=var, values=self.status_options())
            widget.bind("<<ComboboxSelected>>", lambda e: self.after_idle(self._commit_editor))
        elif key in ("company", "country"):
            widget = AutocompleteEntry(
                self.tree, lambda t, k=key: self._suggest(k, t), textvariable=var)
        else:
            widget = ttk.Entry(self.tree, textvariable=var)
        widget.place(x=x, y=y, width=w, height=h)
        widget.focus_set()
        if key != "status":
            widget.select_range(0, "end")
            widget.icursor("end")
        # No Enter-to-save / Esc-to-cancel: leaving the cell (clicking or
        # tabbing away, picking a drop-down value, scrolling, starting
        # another edit) commits via <FocusOut> below, and mistakes are
        # fixed with undo. Enter on a text cell merely leaves it the same
        # way; on Status it keeps Tk's default (pick the highlighted item).
        # Esc is unbound here, so it only closes an open drop-down/list.
        if key != "status":
            widget.bind("<Return>", lambda e: self._leave_editor(), add="+")
            widget.bind("<KP_Enter>", lambda e: self._leave_editor(), add="+")
        widget.bind("<FocusOut>", lambda e: self.after(100, self._check_focus_lost), add="+")
        # The editor covers the cell, so the tree's wheel binding never
        # sees wheel events over it: commit here and forward the scroll.
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(seq, self._editor_mousewheel, add="+")
        self._editor = (widget, var, iid, key)
        if key == "status":
            # Open the drop-down straight away, so double-clicking Status is
            # enough — no second click on the combobox arrow needed. A short
            # delay (rather than after_idle) lets the placed editor map and
            # take focus first; 50 ms still reads as immediate.
            self.after(50, lambda w=widget: self._open_status_dropdown(w))

    def _focus_tree(self):
        # Plain focus_set() silently fails after the status drop-down's
        # popdown (the widget holding focus) is destroyed on commit, which
        # would leave keyboard shortcuts with nowhere to land.
        try:
            self.tree.tk.call("focus", "-force", str(self.tree))
        except tk.TclError:
            self.tree.focus_set()

    def _editor_mousewheel(self, event):
        """Commit the edit on a wheel event over the editor, then scroll."""
        delta = getattr(event, "delta", 0)
        if delta > 0:
            direction = -1
        elif delta < 0:
            direction = 1
        elif getattr(event, "num", 0) == 4:
            direction = -1
        elif getattr(event, "num", 0) == 5:
            direction = 1
        else:
            direction = 0
        self._commit_editor()
        if direction:
            steps = max(1, int(round(abs(delta) / 120))) * 3 if delta else 3
            self.tree.yview_scroll(direction * steps, "units")
        return "break"

    def _leave_editor(self):
        """Leave the cell being edited; the <FocusOut> check then commits it."""
        self._focus_tree()
        return "break"

    def _open_status_dropdown(self, widget=None):
        if self._editor is None:
            return
        if widget is None:
            widget = self._editor[0]
        if self._editor[0] is not widget:
            return  # editing a different cell by now
        try:
            if int(widget.tk.call("winfo", "viewable", f"{widget}.popdown")):
                return  # already posted (e.g. user pressed the arrow key)
        except tk.TclError:
            pass
        try:
            if self.focus_get() is not widget:
                return  # focus already moved on within the 50 ms delay
        except KeyError:
            return  # focus is inside the popdown: it is already open
        try:
            widget.update_idletasks()
            if widget.winfo_exists():
                widget.focus_set()
                widget.event_generate("<Down>")
        except tk.TclError:
            pass

    def _check_focus_lost(self):
        if self._editor is None:
            return
        try:
            focused = self.focus_get()
        except KeyError:
            return  # focus is inside the combobox drop-down list
        if focused is not self._editor[0]:
            widget = self._editor[0]
            if isinstance(widget, ttk.Combobox):
                try:
                    if int(widget.tk.call("winfo", "viewable", f"{widget}.popdown")):
                        return  # still browsing the open drop-down
                except tk.TclError:
                    pass
            # Focus moved deliberately to another widget (a filter field,
            # a button, ...): commit without stealing it back to the tree.
            self._commit_editor(focus_tree=False)

    def _commit_editor(self, refresh=True, focus_tree=True):
        """Save the cell being edited. Returns True if data changed.

        Sets ``_editor_rejected`` when the value was refused (invalid
        date / empty required field) so undo/redo can tell "rejected"
        apart from "nothing changed". ``focus_tree=False`` leaves focus
        where the user deliberately put it (see ``_check_focus_lost``).
        """
        self._editor_rejected = False
        if self._editor is None:
            return False
        widget, var, iid, key = self._editor
        self._editor = None
        new = var.get().strip()
        widget.destroy()
        if focus_tree:
            self._focus_tree()

        rec = self._by_id(iid)
        if rec is None:
            return False
        if key in ("company", "country"):
            new = self.normalize_value(key, new, exclude_id=rec["_id"])
        if new == rec[key]:
            return False

        label = next(h for k, h, _ in COLUMNS if k == key)
        if key == "date":
            parsed = parse_date(new)
            if parsed is None:
                self._editor_rejected = True
                messagebox.showwarning(
                    APP_TITLE,
                    "That date was not recognised, so the change was not saved.\n\n"
                    "Please use YYYY-MM-DD HH:MM:SS, for example 2026-12-14 09:30:00.",
                )
                return False
            new = parsed.strftime(DATE_FORMAT)
            if new == rec[key]:
                return False
        elif not new:
            self._editor_rejected = True
            messagebox.showwarning(APP_TITLE, f"“{label}” cannot be empty, so the change was not saved.")
            return False

        self._push_history()
        rec[key] = new
        self.save()
        if refresh:
            self.refresh()
        return True

    # --------------------------------------------------------------- import
    def import_csv(self):
        """Import dialog: pick a file, then Add (dedupe) or Replace (backup first)."""
        self._commit_editor()
        dialog = ImportDialog(self.root)
        self.root.wait_window(dialog)
        if not dialog.result:
            return
        path, mode = dialog.result

        try:
            rows, bad_dates = read_applications(path, blank_date=now_str())
        except CsvFormatError as exc:
            show_error(APP_TITLE, str(exc), parent=self)
            return
        except OSError as exc:
            show_error(APP_TITLE, f"Could not read the file:\n{exc}", parent=self)
            return

        if not rows:
            messagebox.showinfo(APP_TITLE, "No applications were found in that file, so nothing was imported.")
            return

        duplicates = 0
        reported_bad_dates = bad_dates
        if mode == "replace":
            if not messagebox.askyesno(
                APP_TITLE,
                f"Replace your {len(self.records)} current applications with the "
                f"{len(rows)} from the file?\n\nA backup copy of your current data will be saved first.",
                icon="warning",
            ):
                return
            if DATA_FILE.exists():
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S%f")
                backup = DATA_FILE.with_name(f"job_tracker_backup_{stamp}.csv")
                try:
                    shutil.copy2(DATA_FILE, backup)
                except OSError as exc:
                    show_error(APP_TITLE, f"Could not create a backup, so nothing was changed:\n{exc}", parent=self)
                    return
            self._push_history()
            self.records = []
            self._add_rows(rows)
        else:
            seen = {(r["role"].lower(), r["company"].lower(), r["date"]) for r in self.records}
            fresh = []
            for row in rows:
                sig = (row["role"].lower(), row["company"].lower(), row["date"])
                if sig in seen:
                    duplicates += 1
                    continue
                seen.add(sig)
                fresh.append(row)
            if fresh:  # importing only duplicates changes nothing: no activity
                self._push_history()
            self._add_rows(fresh)
            rows = fresh
            # Only dates on rows actually appended count as "imported
            # unchanged"; a skipped duplicate's bad date was not imported.
            reported_bad_dates = sum(1 for r in fresh if parse_date(r["date"]) is None)

        saved = self.save()
        self.reset_filters(refresh=False)
        self.refresh()

        lines = [f"Imported {len(rows)} application{'s' if len(rows) != 1 else ''}."]
        if not saved:
            lines.append("Warning: the data file could not be saved (see the error above); "
                         "the imported rows are shown but not yet on disk.")
        if duplicates:
            lines.append(f"Skipped {duplicates} duplicate{'s' if duplicates != 1 else ''} "
                         "(already present, or repeated within the file).")
        no_country = sum(1 for r in rows if not r["country"])
        if no_country:
            lines.append(
                f"{no_country} row{'s have' if no_country != 1 else ' has'} no country. "
                "Double-click the Country cell in the table to fill them in."
            )
        if reported_bad_dates:
            lines.append(
                f"{reported_bad_dates} row{'s have' if reported_bad_dates != 1 else ' has'} a date in an unrecognised format. "
                "They were imported unchanged; double-click the date cell to fix them."
            )
        messagebox.showinfo(APP_TITLE, "\n\n".join(lines))
