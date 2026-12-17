"""Component 2 — Companies tab (company index).

Reads ``assets/NL_tech_foodtech_fintech_career_pages.csv`` and shows
companies grouped by sector in collapsible sections of cards (name,
IND-sponsor entity, KVK). The CSV holds no URLs: clicking a card opens
``https://www.google.com/search?q=<company> NL careers`` in a new
browser tab (``webbrowser.open_new_tab``).

``refresh()`` re-reads and re-renders only when the CSV changed on disk
(mtime/size signature) or when forced (the Reload CSV button); sector
cards are built lazily the first time a sector is expanded, so showing
the tab and switching back to it stay cheap.
"""
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from tkinter import ttk
from urllib.parse import quote_plus

from .app_core import (
    ACCENT,
    APP_TITLE,
    ASSETS_DIR,
    BG,
    BORDER,
    COMPANIES_CSV_NAME,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    MUTED,
    SURFACE,
    SURFACE_ALT,
    SURFACE_HOVER,
    TEXT,
    read_companies,
)
from .dialogs import show_error

class CompaniesTab(ttk.Frame):
    """Sector accordions of company cards over a scrollable canvas.

    Cards are built lazily on first expansion; open-sector state is
    session-only. ``refresh`` re-reads the CSV only when its
    (mtime, size) signature changed, unless forced.
    """

    CARD_MIN_WIDTH = 260

    def __init__(self, parent):
        super().__init__(parent, padding=(20, 16))
        self.companies = []
        self._sector_open = {}   # sector -> bool (categories start collapsed)
        self._sector_blocks = [] # list of dicts with refs for rebuild
        self._last_cols = None
        self._wheel_bound = False
        self._wheel_funcids = {}
        self._csv_signature = None  # (mtime_ns, size) of the CSV last rendered

        self._build_ui()
        self.bind("<Destroy>", self._on_destroy_cleanup, add="+")

    def _on_destroy_cleanup(self, event):
        if event.widget is self:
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

        tk.Label(
            self,
            text="Click a company to open a Google search for “<company> NL careers” in your browser.",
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
        return ASSETS_DIR / COMPANIES_CSV_NAME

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
            self.status_var.set(f"Could not read CSV: {exc}")
            self._render()
            return
        self._csv_signature = signature
        if not self.companies:
            # A genuinely empty/missing file (a successful read returning
            # no rows) forgets sector state; a transient read failure
            # above deliberately keeps it for the next refresh.
            self._sector_open = {}

        if not path.exists():
            self.status_var.set(f"CSV not found in the assets folder: {COMPANIES_CSV_NAME}")
        elif not self.companies:
            self.status_var.set("No companies found in the CSV.")
        else:
            sectors = len({c["sector"] for c in self.companies})
            self.status_var.set(
                f"{len(self.companies)} compan{'y' if len(self.companies) == 1 else 'ies'} "
                f"in {sectors} sector{'s' if sectors != 1 else ''}")
        self._render()

    def _render(self):
        for child in self.content.winfo_children():
            child.destroy()
        self._sector_blocks = []

        if not self.companies:
            msg = "No company data to display."
            path = self._companies_csv_path()
            if not path.exists():
                msg = (
                    f"Could not find:\n{path}\n\n"
                    f"Place “{COMPANIES_CSV_NAME}” in the assets folder and click Reload CSV."
                )
            tk.Label(self.content, text=msg, justify="left", bg=BG, fg=MUTED).pack(anchor="w", padx=4, pady=10)
            return

        # Group by sector, preserving first-seen order
        grouped = {}
        for row in self.companies:
            grouped.setdefault(row["sector"], []).append(row)

        # Prune sectors that vanished from the CSV (and default new ones
        # to collapsed), so stale state cannot reopen a re-added sector.
        self._sector_open = {s: self._sector_open.get(s, False) for s in grouped}

        for sector, items in grouped.items():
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

        # Subtext: Entity in IND sponsor list and KVK
        entity = item.get("entity") or "—"
        kvk = item.get("kvk") or "—"
        sub_lines = [
            f"IND sponsor: {entity}",
            f"KVK: {kvk}",
        ]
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
        is_open = not self._sector_open.get(sector, False)
        self._set_sector_state(sector, is_open)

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

    def _set_sector_state(self, sector, is_open):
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
