"""Component 2 — Companies tab (company index).

Reads the companies CSV: the shipped
``assets/NL_tech_foodtech_fintech_career_pages.csv``, or the writable
``user_data/companies.csv`` once it exists (created by Import CSV or
Reveal in Explorer, so edits survive in the frozen exe). Companies are
grouped by sector in collapsible sections of cards (name, IND-sponsor
entity, KVK, city). The CSV holds no URLs: clicking a card opens
``https://www.google.com/search?q=<company> NL careers`` in a new
browser tab (``webbrowser.open_new_tab``).

A City column is optional; one cell may hold several offices separated
by semicolons (``Nijverdal;Zwolle``). The **Filter by city** button
opens a searchable multi-select dialog built from the cities actually
found in the loaded CSV, and a company matches when any of its cities
is checked.

``refresh()`` re-reads and re-renders only when the CSV changed on disk
(mtime/size signature) or when forced (the Reload CSV button); sector
cards are built lazily the first time a sector is expanded, so showing
the tab and switching back to it stay cheap. Live search (debounced)
filters by company, sector, IND entity, KVK and city; large result sets
stay collapsed to keep typing fast.
"""
import subprocess
import sys
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from tkinter import filedialog, messagebox, ttk
from urllib.parse import quote_plus

from .app_core import (
    ACCENT,
    APP_TITLE,
    BG,
    BORDER,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    MUTED,
    SURFACE,
    SURFACE_ALT,
    SURFACE_HOVER,
    TEXT,
    active_companies_csv,
    backup_companies_csv,
    company_cities,
    company_city_options,
    ensure_user_companies_csv,
    fold_loose,
    merge_companies,
    read_companies,
    write_companies,
)
from .dialogs import show_error


class CompaniesImportDialog(tk.Toplevel):
    """Ask whether an imported CSV replaces the list or extends it."""

    def __init__(self, parent, imported_count, current_count):
        super().__init__(parent)
        self.title("Import companies CSV")
        self.configure(bg=BG)
        self.transient(parent)
        self.resizable(False, False)
        self.result = None  # "add" / "replace" once the user chooses

        body = ttk.Frame(self, padding=(20, 16))
        body.pack(fill="both", expand=True)

        bold = tkfont.Font(family=FONT_SEMIBOLD, size=9)
        self._bold = bold  # keep a reference

        ttk.Label(
            body,
            text=f"Found {imported_count} compan{'y' if imported_count == 1 else 'ies'} in the CSV.",
            font=bold,
        ).pack(anchor="w")
        ttk.Label(
            body,
            text=(f"Your current list has {current_count} "
                  f"compan{'y' if current_count == 1 else 'ies'}.\n\n"
                  "What should happen to it?"),
            wraplength=380,
            justify="left",
        ).pack(anchor="w", pady=(6, 14))

        ttk.Button(
            body, text="Add to existing list", style="Accent.TButton",
            command=lambda: self._choose("add"),
        ).pack(fill="x")
        ttk.Button(
            body, text="Replace the current list",
            command=lambda: self._choose("replace"),
        ).pack(fill="x", pady=(8, 0))
        ttk.Button(
            body, text="Cancel", style="Ghost.TButton", command=self.destroy,
        ).pack(anchor="e", pady=(12, 0))

        self.bind("<Escape>", lambda e: self.destroy())

        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

    def _choose(self, mode):
        self.result = mode
        self.destroy()


class CityFilterDialog(tk.Toplevel):
    """Searchable multi-select city filter for the Companies tab.

    Companies often have several offices/headquarters, stored in one City
    cell separated by semicolons, so a city is matched against every part
    of that cell rather than the whole string.
    """

    def __init__(self, parent, city_options, selected_keys):
        super().__init__(parent)
        self.title("Filter companies by city")
        self.configure(bg=BG)
        self.transient(parent)
        self.minsize(360, 320)
        self.geometry("440x560")
        self.result = None  # set of folded city keys once Apply is pressed
        self._options = list(city_options)  # [(folded key, display name)]
        self._vars = {}
        self._checks = {}
        self._wheel_funcids = {}
        self._search_var = tk.StringVar()

        self._build_ui(selected_keys)
        self._bind_wheel()
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Destroy>", self._on_destroy, add="+")

        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass
        self.search_entry.focus_set()

    def _build_ui(self, selected_keys):
        self._title_font = tkfont.Font(family=FONT_SEMIBOLD, size=12)
        body = ttk.Frame(self, padding=(20, 16))
        body.pack(fill="both", expand=True)

        ttk.Label(body, text="Filter by city", font=self._title_font).pack(anchor="w")
        ttk.Label(
            body,
            text=("Companies with an office in any checked city are shown. "
                  "A company may list several cities, separated by semicolons."),
            wraplength=390,
            justify="left",
        ).pack(anchor="w", pady=(4, 10))

        search_row = tk.Frame(body, bg=BG)
        search_row.pack(fill="x")
        tk.Label(search_row, text="Search", bg=BG, fg=MUTED,
                 font=(FONT_FAMILY, 9)).pack(side="left", padx=(0, 8))
        self.search_entry = ttk.Entry(search_row, textvariable=self._search_var)
        self.search_entry.pack(side="left", fill="x", expand=True)
        ttk.Button(search_row, text="Clear", style="Ghost.TButton",
                   command=lambda: self._search_var.set("")).pack(side="left", padx=(8, 0))
        self._search_var.trace_add("write", lambda *_args: self._apply_search_filter())

        card = tk.Frame(body, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER, highlightcolor=BORDER)
        card.pack(fill="both", expand=True, pady=(10, 10))

        self.canvas = tk.Canvas(card, bg=SURFACE, highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(card, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        inner = tk.Frame(self.canvas, bg=SURFACE)
        window = self.canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>",
                   lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfigure(window, width=e.width))
        inner.grid_columnconfigure(0, weight=1)

        for row_index, (key, name) in enumerate(self._options):
            var = tk.BooleanVar(value=key in selected_keys)
            check = ttk.Checkbutton(inner, text=name, variable=var,
                                    command=self._update_count)
            check.grid(row=row_index, column=0, sticky="w", padx=10, pady=1)
            self._vars[key] = var
            self._checks[key] = check

        footer = tk.Frame(body, bg=BG)
        footer.pack(fill="x")
        self._count_var = tk.StringVar()
        tk.Label(footer, textvariable=self._count_var, bg=BG, fg=MUTED,
                 font=(FONT_FAMILY, 9)).pack(side="left")
        ttk.Button(footer, text="Apply", style="Accent.TButton",
                   command=self._apply).pack(side="right")
        ttk.Button(footer, text="Cancel", style="Ghost.TButton",
                   command=self.destroy).pack(side="right", padx=(0, 8))
        ttk.Button(footer, text="Clear cities", style="Ghost.TButton",
                   command=self._clear).pack(side="right", padx=(0, 8))
        self._update_count()

    # ---------------------------------------------------------- wheel
    def _bind_wheel(self):
        self._wheel_funcids = {
            "<MouseWheel>": self.bind_all("<MouseWheel>", self._on_mousewheel, add="+"),
            "<Button-4>": self.bind_all("<Button-4>", self._on_mousewheel_linux, add="+"),
            "<Button-5>": self.bind_all("<Button-5>", self._on_mousewheel_linux, add="+"),
        }

    def _on_destroy(self, event):
        if event.widget is not self:
            return
        for sequence, funcid in self._wheel_funcids.items():
            try:
                self._root()._unbind(("bind", "all", sequence), funcid)
            except Exception:
                pass
        self._wheel_funcids = {}

    def _on_mousewheel(self, event):
        if event.delta == 0:
            return
        steps = max(1, int(round(abs(event.delta) / 120)))
        self.canvas.yview_scroll(-steps if event.delta > 0 else steps, "units")

    def _on_mousewheel_linux(self, event):
        if event.num == 4:
            self.canvas.yview_scroll(-3, "units")
        elif event.num == 5:
            self.canvas.yview_scroll(3, "units")

    # ---------------------------------------------------------- actions
    def _apply_search_filter(self):
        needle = fold_loose(self._search_var.get())
        for key, name in self._options:
            check = self._checks[key]
            if not needle or needle in fold_loose(name):
                check.grid()
            else:
                check.grid_remove()

    def _checked_keys(self):
        return {key for key, var in self._vars.items() if var.get()}

    def _update_count(self):
        count = len(self._checked_keys())
        if count == 0:
            self._count_var.set("No cities checked — all companies are shown")
        else:
            self._count_var.set(
                f"{count} cit{'y' if count == 1 else 'ies'} checked")

    def _clear(self):
        for var in self._vars.values():
            var.set(False)
        self._update_count()

    def _apply(self):
        self.result = self._checked_keys()
        self.destroy()


class CompaniesTab(ttk.Frame):
    """Sector accordions of company cards over a scrollable canvas.

    Cards are built lazily on first expansion; open-sector state is
    session-only. ``refresh`` re-reads the CSV only when its
    (mtime, size) signature changed, unless forced.
    """

    CARD_MIN_WIDTH = 260
    # Auto-expand search results only up to this many matches: building
    # thousands of card widgets per keystroke would make typing lag.
    SEARCH_AUTO_EXPAND_LIMIT = 200

    def __init__(self, parent):
        super().__init__(parent, padding=(20, 16))
        self.companies = []
        self._sector_open = {}   # sector -> bool (categories start collapsed)
        self._city_filter = set()  # folded city keys currently shown
        self._city_options = []    # [(folded key, display name)] from the CSV
        self._sector_blocks = [] # list of dicts with refs for rebuild
        self._last_cols = None
        self._wheel_bound = False
        self._wheel_funcids = {}
        self._csv_signature = None  # (mtime_ns, size) of the CSV last rendered
        self._search_after_id = None
        self._search_trace = None
        self._load_error = None

        self._build_ui()
        self.bind("<Destroy>", self._on_destroy_cleanup, add="+")

    def _on_destroy_cleanup(self, event):
        if event.widget is self:
            if self._search_after_id is not None:
                try:
                    self.after_cancel(self._search_after_id)
                except tk.TclError:
                    pass
                self._search_after_id = None
            if self._search_trace is not None:
                try:
                    self.search_var.trace_remove("write", self._search_trace)
                except tk.TclError:
                    pass
                self._search_trace = None
            self._on_mousewheel_unbind_all()

    def _build_ui(self):
        # Fonts first: the title label below uses _title_font. Keeping the
        # Font objects on self keeps them (and their Tk named fonts) alive.
        self._title_font = tkfont.Font(family=FONT_SEMIBOLD, size=14)
        self._name_font = tkfont.Font(family=FONT_SEMIBOLD, size=9)
        self._sub_font = tkfont.Font(family=FONT_FAMILY, size=8)
        self._sector_font = tkfont.Font(family=FONT_SEMIBOLD, size=10)

        top = tk.Frame(self, bg=BG)
        top.pack(fill="x")

        tk.Label(top, text="Companies", font=self._title_font, bg=BG, fg=TEXT).pack(side="left")
        ttk.Button(top, text="Reload CSV", command=lambda: self.refresh(force=True)).pack(side="left", padx=(12, 0))
        ttk.Button(top, text="Import CSV…", command=self.import_csv).pack(side="left", padx=(8, 0))
        ttk.Button(top, text="Reveal in Explorer", command=self.reveal_csv,
                   style="Ghost.TButton").pack(side="left", padx=(8, 0))
        ttk.Button(top, text="Expand all", command=self.expand_all, style="Ghost.TButton").pack(side="left", padx=(8, 0))
        ttk.Button(top, text="Collapse all", command=self.collapse_all, style="Ghost.TButton").pack(side="left", padx=(8, 0))

        # Status/source on their own muted row so the long source path
        # never crowds the title buttons or clips at the window edge.
        meta = tk.Frame(self, bg=BG)
        meta.pack(fill="x", pady=(6, 0))
        self.status_var = tk.StringVar()
        tk.Label(meta, textvariable=self.status_var, bg=BG, fg=MUTED,
                 font=(FONT_FAMILY, 9)).pack(side="left")

        self.path_var = tk.StringVar()
        tk.Label(meta, textvariable=self.path_var, bg=BG, fg=MUTED,
                 font=(FONT_FAMILY, 8)).pack(side="right")

        # Live filter: matching by company, sector, IND entity or KVK is
        # debounced slightly so a fast typist does not rebuild the sector
        # blocks (and populates matching cards) on every keystroke.
        search_row = tk.Frame(self, bg=BG)
        search_row.pack(fill="x", pady=(10, 0))
        tk.Label(search_row, text="Search", bg=BG, fg=MUTED,
                 font=(FONT_FAMILY, 9)).pack(side="left", padx=(0, 8))
        self.search_var = tk.StringVar()
        self._search_trace = self.search_var.trace_add("write", self._on_search_changed)
        self.search_entry = ttk.Entry(search_row, textvariable=self.search_var)
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_entry.bind("<Escape>", lambda e: self.search_var.set(""))
        ttk.Button(search_row, text="Clear", style="Ghost.TButton",
                   command=lambda: self.search_var.set("")).pack(side="left", padx=(8, 0))
        self.city_button = ttk.Button(
            search_row, text="Filter by city", state="disabled",
            command=self.open_city_filter)
        self.city_button.pack(side="left", padx=(8, 0))

        tk.Label(
            self,
            text="Search by company, sector, IND entity, KVK or city. "
                 "Click a company to open a Google search for “<company> NL careers” in your browser.",
            bg=BG,
            fg=MUTED,
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w", pady=(8, 12))

        # Scrollable area
        container = ttk.Frame(self)
        container.pack(fill="both", expand=True)
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(container, highlightthickness=0, bd=0, bg=BG)
        self.vsb = ttk.Scrollbar(container, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vsb.grid(row=0, column=1, sticky="ns")

        self.content = ttk.Frame(self.canvas)
        self._content_window = self.canvas.create_window((0, 0), window=self.content, anchor="nw")

        self.content.bind("<Configure>", self._on_content_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        # Mouse wheel scrolling (Windows/macOS/Linux) is bound only while this tab is shown.

    def _on_content_configure(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        # Make the inner frame match canvas width
        self.canvas.itemconfigure(self._content_window, width=event.width)
        # Reflow grid when width changes meaningfully
        cols = max(1, event.width // self.CARD_MIN_WIDTH)
        if cols != self._last_cols:
            self._last_cols = cols
            self._relayout_cards()

    def _on_mousewheel_bind_all(self):
        if self._wheel_bound:
            return
        # Keep the funcids so unbinding removes only this tab's handlers
        # (a bare unbind_all would delete every tab's wheel handler).
        self._wheel_funcids = {
            "<MouseWheel>": self.canvas.bind_all("<MouseWheel>", self._on_mousewheel, add="+"),
            "<Button-4>": self.canvas.bind_all("<Button-4>", self._on_mousewheel_linux, add="+"),
            "<Button-5>": self.canvas.bind_all("<Button-5>", self._on_mousewheel_linux, add="+"),
        }
        self._wheel_bound = True

    def _on_mousewheel_unbind_all(self):
        if not self._wheel_bound:
            return
        for sequence, funcid in self._wheel_funcids.items():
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

    def _on_mousewheel(self, event):
        # Windows deltas are multiples of 120, but precision touchpads
        # emit smaller deltas (e.g. ±24): never truncate those to zero.
        delta = event.delta
        if delta == 0:
            return
        steps = max(1, int(round(abs(delta) / 120)))
        self.canvas.yview_scroll(-steps if delta > 0 else steps, "units")

    def _on_mousewheel_linux(self, event):
        if event.num == 4:
            self.canvas.yview_scroll(-3, "units")
        elif event.num == 5:
            self.canvas.yview_scroll(3, "units")

    def _companies_csv_path(self):
        return active_companies_csv()

    # ------------------------------------------------------------- search
    def _is_filtering(self):
        return bool(self.search_var.get().strip()) or bool(self._city_filter)

    def _matching_companies(self):
        """Companies matching the search text and the checked cities."""
        query = self.search_var.get().strip()
        needle = fold_loose(query) if query else ""
        matches = []
        for row in self.companies:
            if needle:
                hay = fold_loose(
                    f"{row['company']} {row['sector']} {row['entity']} "
                    f"{row['kvk']} {row.get('city', '')}")
                if needle not in hay:
                    continue
            if self._city_filter and not any(
                    fold_loose(city) in self._city_filter
                    for city in company_cities(row)):
                continue
            matches.append(row)
        return matches

    def _city_filter_label(self):
        """Short description of the checked cities for the status/button."""
        names = [name for key, name in self._city_options if key in self._city_filter]
        if not names:
            return "all cities"
        if len(names) == 1:
            return names[0]
        return f"{len(names)} cities"

    def _update_city_button(self):
        count = len(self._city_filter)
        if not self._city_options:
            self.city_button.configure(text="Filter by city", state="disabled")
            return
        if count == 0:
            text = "Filter by city"
        elif count == 1:
            name = next((name for key, name in self._city_options
                         if key in self._city_filter), "")
            text = f"City: {name}" if len(name) <= 24 else f"City: {name[:23]}…"
        else:
            text = f"Cities: {count} selected"
        self.city_button.configure(text=text, state="normal")

    def open_city_filter(self):
        """Open the multi-select city picker and apply its result."""
        if not self._city_options:
            return
        # The tab's global wheel handler would also scroll the list behind
        # the modal dialog, so it is paused while the dialog is open.
        self._on_mousewheel_unbind_all()
        try:
            dialog = CityFilterDialog(self, self._city_options, self._city_filter)
            self.wait_window(dialog)
            result = dialog.result
        finally:
            self._on_mousewheel_bind_all()
        if result is None or result == self._city_filter:
            return
        self._city_filter = set(result)
        self._update_city_button()
        self._update_status()
        self._render()
        self.canvas.yview_moveto(0)

    def _on_search_changed(self, *_args):
        if self._search_after_id is not None:
            try:
                self.after_cancel(self._search_after_id)
            except tk.TclError:
                pass
        self._search_after_id = self.after(150, self._apply_search)

    def _apply_search(self):
        self._search_after_id = None
        self._update_status()
        self._render()
        self.canvas.yview_moveto(0)

    def _update_status(self):
        if self._load_error:
            self.status_var.set(self._load_error)
            return
        path = self._companies_csv_path()
        if not self.companies:
            if not path.exists():
                self.status_var.set(f"Companies CSV not found: {path}")
            else:
                self.status_var.set("No companies found in the CSV.")
            return
        query = self.search_var.get().strip()
        if query or self._city_filter:
            matches = self._matching_companies()
            sectors = len({c["sector"] for c in matches})
            extra = (" · refine to expand"
                     if len(matches) > self.SEARCH_AUTO_EXPAND_LIMIT else "")
            terms = []
            if query:
                terms.append(f"“{query}”")
            if self._city_filter:
                terms.append(self._city_filter_label())
            self.status_var.set(
                f"{len(matches)} of {len(self.companies)} companies match "
                f"{' + '.join(terms)} · {sectors} sector{'s' if sectors != 1 else ''}{extra}")
            return
        sectors = len({c["sector"] for c in self.companies})
        self.status_var.set(
            f"{len(self.companies)} compan{'y' if len(self.companies) == 1 else 'ies'} "
            f"in {sectors} sector{'s' if sectors != 1 else ''}")

    def reveal_csv(self):
        """Open the folder holding the companies CSV in the file explorer.

        The writable copy in ``user_data`` is created from the bundled
        list on first use, so this works in the frozen exe too (where
        ``assets/`` is a temporary PyInstaller folder).
        """
        try:
            path = ensure_user_companies_csv()
        except OSError as exc:
            show_error(APP_TITLE, f"Could not prepare the companies CSV:\n{exc}", parent=self)
            return
        self.refresh(force=True)
        try:
            if sys.platform == "win32":
                # Select the file itself rather than just opening the folder.
                subprocess.Popen(f'explorer /select,"{path}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path.parent)])
        except Exception as exc:
            show_error(APP_TITLE, f"Could not open the file explorer:\n{exc}", parent=self)

    def import_csv(self):
        """Import a companies CSV as either a replacement or an addition."""
        source = filedialog.askopenfilename(
            parent=self, title="Choose a companies CSV to import",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not source:
            return
        try:
            rows = read_companies(source)
        except Exception as exc:
            show_error(APP_TITLE, str(exc), parent=self)
            return
        if not rows:
            messagebox.showinfo(
                APP_TITLE, "No companies were found in that file, so nothing was imported.",
                parent=self,
            )
            return

        dialog = CompaniesImportDialog(self, len(rows), len(self.companies))
        self.wait_window(dialog)
        if not dialog.result:
            return
        mode = dialog.result

        backup = None
        try:
            if mode == "replace":
                backup = backup_companies_csv()
            target = ensure_user_companies_csv()
            merged = merge_companies(self.companies, rows, mode)
            write_companies(target, merged["rows"])
        except OSError as exc:
            show_error(APP_TITLE, f"Could not save the companies CSV:\n{exc}", parent=self)
            return

        self.refresh(force=True)
        lines = [f"Imported {merged['added']} compan{'y' if merged['added'] == 1 else 'ies'}."]
        if merged["skipped"]:
            lines.append(f"Skipped {merged['skipped']} already in the list.")
        if backup is not None:
            lines.append(f"The previous list was backed up to:\n{backup}")
        messagebox.showinfo(APP_TITLE, "\n\n".join(lines), parent=self)

    def refresh(self, force=False):
        """Re-read and re-render the companies CSV if it changed (or always, if forced)."""
        path = self._companies_csv_path()
        self.path_var.set(f"Source: {path}")
        try:
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            signature = ("__missing__",)
        if not force and signature == self._csv_signature:
            return  # unchanged since last render: keep widgets (and scroll pos)
        try:
            self.companies = read_companies(path)
        except Exception as exc:
            self.companies = []
            # Do not cache the signature on failure: the next refresh
            # must retry (the file may just have been locked/being edited).
            self._csv_signature = None
            self._load_error = f"Could not read CSV: {exc}"
            self.status_var.set(self._load_error)
            self._render()
            return
        self._csv_signature = signature
        self._load_error = None
        if not self.companies:
            # A genuinely empty/missing file (a successful read returning
            # no rows) forgets sector state; a transient read failure
            # above deliberately keeps it for the next refresh.
            self._sector_open = {}

        # City filter options always mirror the loaded CSV; selections for
        # cities that disappeared are dropped so the filter never hides
        # everything by accident.
        self._city_options = company_city_options(self.companies)
        self._city_filter &= {key for key, _name in self._city_options}
        self._update_city_button()

        self._update_status()
        self._render()

    def _render(self):
        for child in self.content.winfo_children():
            child.destroy()
        self._sector_blocks = []

        rows = self._matching_companies()
        filtering = self._is_filtering()
        auto_expand = filtering and len(rows) <= self.SEARCH_AUTO_EXPAND_LIMIT
        if not rows:
            msg = "No company data to display."
            path = self._companies_csv_path()
            query = self.search_var.get().strip()
            terms = []
            if query:
                terms.append(f"“{query}”")
            if self._city_filter:
                terms.append(self._city_filter_label())
            if self.companies and terms:
                msg = f"No companies match {' + '.join(terms)}."
            elif not path.exists():
                msg = (
                    f"Could not find:\n{path}\n\n"
                    "Place a companies CSV in the assets folder or use Import CSV, "
                    "then click Reload CSV."
                )
            tk.Label(self.content, text=msg, justify="left", bg=BG, fg=MUTED).pack(anchor="w", padx=4, pady=10)
            return

        # Group by sector, preserving first-seen order
        grouped = {}
        for row in rows:
            grouped.setdefault(row["sector"], []).append(row)

        # Prune sectors that vanished from the CSV (and default new ones
        # to collapsed), so stale state cannot reopen a re-added sector.
        # While filtering, keep the state of hidden sectors so clearing
        # the filter restores what was open before.
        if not filtering:
            self._sector_open = {s: self._sector_open.get(s, False) for s in grouped}

        for sector, items in grouped.items():
            # Filter results expand automatically only while there are few
            # matches; otherwise the sector headers (with counts) are the
            # result list and open on demand.
            if filtering:
                is_open = auto_expand
            else:
                is_open = self._sector_open.get(sector, False)

            # Each sector is a white Fluent card; its header row is a subtle
            # fill that darkens slightly on hover.
            block = tk.Frame(
                self.content, bg=SURFACE, relief="flat", bd=0,
                highlightthickness=1, highlightbackground=BORDER, highlightcolor=BORDER,
            )
            block.pack(fill="x", anchor="n", pady=(0, 12))

            header = tk.Frame(block, bg=SURFACE_ALT, cursor="hand2", relief="flat", bd=0)
            header.pack(fill="x")

            arrow = "▼" if is_open else "▶"
            count = len(items)
            header_label = tk.Label(
                header,
                text=f"{arrow}   {sector}",
                font=self._sector_font,
                bg=SURFACE_ALT,
                fg=TEXT,
                anchor="w",
                padx=14,
                pady=10,
                cursor="hand2",
            )
            header_label.pack(side="left")
            count_label = tk.Label(
                header,
                text=f"({count})",
                font=(FONT_FAMILY, 9),
                bg=SURFACE_ALT,
                fg=MUTED,
                anchor="w",
                pady=10,
                cursor="hand2",
            )
            count_label.pack(side="left", padx=(10, 14))

            def _set_header_hover(h, labels, color):
                h.configure(bg=color)
                for lbl in labels:
                    lbl.configure(bg=color)

            for w in (header, header_label, count_label):
                w.bind("<Enter>", lambda e, h=header, ls=(header_label, count_label): _set_header_hover(h, ls, SURFACE_HOVER))
                w.bind("<Leave>", lambda e, h=header, ls=(header_label, count_label): _set_header_hover(h, ls, SURFACE_ALT))

            body = tk.Frame(block, bg=SURFACE, padx=8, pady=8)
            if is_open:
                body.pack(fill="x")

            # Bind toggle
            for w in (header, header_label, count_label):
                w.bind("<Button-1>", lambda e, s=sector: self._toggle_sector(s))

            # Cards grid
            cards_frame = tk.Frame(body, bg=SURFACE)
            cards_frame.pack(fill="both", expand=True, anchor="nw")

            block_info = {
                "sector": sector,
                "body": body,
                "cards_frame": cards_frame,
                "items": items,
                "header_label": header_label,
                "populated": False,
            }
            self._sector_blocks.append(block_info)
            if is_open:
                # Collapsed sectors get their cards built lazily on first
                # expand instead of paying for every card widget up front.
                self._populate_cards(block_info)

        # Ensure scroll region updates
        self.content.update_idletasks()
        self._on_content_configure()
        # Apply current width layout
        self._last_cols = None
        self._on_canvas_configure(type("E", (), {"width": self.canvas.winfo_width()})())

    def _populate_cards(self, block_info):
        block_info["populated"] = True
        frame = block_info["cards_frame"]
        for child in frame.winfo_children():
            child.destroy()

        for item in block_info["items"]:
            self._make_company_card(frame, item)
        # Grid placement happens in _relayout_cards.

    def _make_company_card(self, parent, item):
        # A clickable "cell" with name and subtext
        card = tk.Frame(
            parent,
            bg=SURFACE,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
            padx=14,
            pady=12,
            cursor="hand2",
        )

        name_lbl = tk.Label(
            card,
            text=item["company"],
            font=self._name_font,
            bg=SURFACE,
            fg=TEXT,
            anchor="w",
            justify="left",
            wraplength=self.CARD_MIN_WIDTH - 30,
            cursor="hand2",
        )
        name_lbl.pack(fill="x", anchor="w")

        # Subtext: Entity in IND sponsor list, KVK and city/cities
        entity = item.get("entity") or "—"
        kvk = item.get("kvk") or "—"
        sub_lines = [
            f"IND sponsor: {entity}",
            f"KVK: {kvk}",
        ]
        cities = company_cities(item)
        if cities:
            sub_lines.append(f"City: {', '.join(cities)}")
        sub_lbl = tk.Label(
            card,
            text="\n".join(sub_lines),
            font=self._sub_font,
            bg=SURFACE,
            fg=MUTED,
            anchor="w",
            justify="left",
            wraplength=self.CARD_MIN_WIDTH - 30,
            cursor="hand2",
        )
        sub_lbl.pack(fill="x", anchor="w", pady=(4, 0))

        # Click + hover bindings
        for w in (card, name_lbl, sub_lbl):
            w.bind("<Button-1>", lambda e, c=item["company"]: self._open_company_search(c))
            w.bind("<Enter>", lambda e, c=card, n=name_lbl, s=sub_lbl: self._on_card_enter(c, n, s))
            w.bind("<Leave>", lambda e, c=card, n=name_lbl, s=sub_lbl: self._on_card_leave(c, n, s))

        return card

    def _on_card_enter(self, card, name_lbl, sub_lbl):
        # Fluent card hover: subtle fill plus an accent stroke.
        for widget in (card, name_lbl, sub_lbl):
            widget.configure(bg=SURFACE_HOVER)
        card.configure(highlightbackground=ACCENT, highlightcolor=ACCENT)

    def _on_card_leave(self, card, name_lbl, sub_lbl):
        # Only leave if pointer really left the card area
        x, y = card.winfo_pointerxy()
        widget_under = card.winfo_containing(x, y)
        if widget_under in (card,):
            return
        # check children
        for child in (name_lbl, sub_lbl):
            if widget_under == child:
                return
        for widget in (card, name_lbl, sub_lbl):
            widget.configure(bg=SURFACE)
        card.configure(highlightbackground=BORDER, highlightcolor=BORDER)

    def _relayout_cards(self):
        cols = self._last_cols or max(1, self.canvas.winfo_width() // self.CARD_MIN_WIDTH)
        cols = max(1, cols)
        for block in self._sector_blocks:
            frame = block["cards_frame"]
            cards = [c for c in frame.winfo_children() if isinstance(c, tk.Frame)]
            # configure columns for uniform width
            for c in range(cols):
                frame.grid_columnconfigure(c, weight=1, uniform="cards", minsize=self.CARD_MIN_WIDTH)
            # clear old column config beyond range (best-effort)
            for c in range(cols, 20):
                try:
                    frame.grid_columnconfigure(c, weight=0, uniform="", minsize=0)
                except Exception:
                    pass
            for i, card in enumerate(cards):
                r, c = divmod(i, cols)
                card.grid(row=r, column=c, sticky="nsew", padx=6, pady=6)

    def _toggle_sector(self, sector):
        # Use the body's actual visibility: while filtering, expansion is
        # derived from the match count rather than _sector_open.
        is_open = self._sector_open.get(sector, False)
        for block in self._sector_blocks:
            if block["sector"] == sector:
                is_open = bool(block["body"].winfo_manager())
                break
        # Filter-time clicks are temporary: the next keystroke re-renders.
        self._set_sector_state(sector, not is_open, remember=not self._is_filtering())

    def expand_all(self):
        """Open every sector (building its cards) and reflow the layout."""
        for sector in self._sector_open:
            self._set_sector_state(sector, True)
        self.content.update_idletasks()
        self._on_content_configure()

    def collapse_all(self):
        """Close every sector and reflow the layout."""
        for sector in self._sector_open:
            self._set_sector_state(sector, False)
        self.content.update_idletasks()
        self._on_content_configure()

    def _set_sector_state(self, sector, is_open, remember=True):
        if remember:
            self._sector_open[sector] = is_open

        for block in self._sector_blocks:
            if block["sector"] != sector:
                continue
            arrow = "▼" if is_open else "▶"
            block["header_label"].configure(text=f"{arrow}   {sector}")

            body = block["body"]
            if is_open:
                if not block["populated"]:
                    self._populate_cards(block)
                    self._relayout_cards()
                if not body.winfo_manager():
                    body.pack(fill="x")
            else:
                if body.winfo_manager():
                    body.pack_forget()
            break
        self.content.update_idletasks()
        self._on_content_configure()

    def _open_company_search(self, company_name):
        query = f"{company_name} NL careers"
        url = "https://www.google.com/search?q=" + quote_plus(query)
        try:
            if not webbrowser.open_new_tab(url):
                raise OSError("no browser is associated with web links")
        except Exception as exc:
            show_error(APP_TITLE, f"Could not open the browser:\n{exc}", parent=self)
