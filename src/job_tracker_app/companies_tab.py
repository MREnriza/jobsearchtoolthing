"""Component 2 — Companies tab (company index).

Reads ``assets/NL_tech_foodtech_fintech_career_pages.csv`` and shows
companies grouped by sector in collapsible sections of cards (name,
IND-sponsor entity, KVK). The CSV holds no URLs: clicking a card opens
``https://www.google.com/search?q=<company> NL careers`` in a new
browser tab (``webbrowser.open_new_tab``).
"""
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from tkinter import messagebox, ttk
from urllib.parse import quote_plus

from .app_core import (
    ACCENT,
    ACCENT_SOFT,
    APP_TITLE,
    ASSETS_DIR,
    BG,
    BORDER,
    COMPANIES_CSV_NAME,
    MUTED,
    SURFACE,
    TEXT,
    read_companies,
)

class CompaniesTab(ttk.Frame):
    CARD_MIN_WIDTH = 260

    def __init__(self, parent, root):
        super().__init__(parent, padding=12)
        self.root = root
        self.companies = []
        self._sector_open = {}   # sector -> bool (categories start collapsed)
        self._card_frames = []   # (frame, columns_last) for resize relayout not needed; we use wrap grid
        self._sector_blocks = [] # list of dicts with refs for rebuild
        self._last_cols = None

        self._build_ui()

    def _build_ui(self):
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x")

        tk.Label(top, text="Companies", font=self._title_font(), bg=BG, fg=TEXT).pack(side="left")
        ttk.Button(top, text="Reload CSV", command=self.refresh).pack(side="left", padx=(12, 0))
        ttk.Button(top, text="Expand all", command=self.expand_all, style="Ghost.TButton").pack(side="left", padx=(8, 0))
        ttk.Button(top, text="Collapse all", command=self.collapse_all, style="Ghost.TButton").pack(side="left", padx=(8, 0))

        self.status_var = tk.StringVar()
        tk.Label(top, textvariable=self.status_var, bg=BG, fg=MUTED).pack(side="left", padx=(12, 0))

        self.path_var = tk.StringVar()
        tk.Label(top, textvariable=self.path_var, bg=BG, fg=MUTED).pack(side="right")

        tk.Label(
            self,
            text="Click a company to open a Google search for “<company> NL careers” in your browser.",
            bg=BG,
            fg=MUTED,
        ).pack(anchor="w", pady=(6, 8))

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
        self._wheel_bound = False

        # Fonts
        base = tkfont.nametofont("TkDefaultFont")
        self.name_font = base.copy()
        self.name_font.configure(weight="bold", size=max(base.cget("size"), 9))
        self.sub_font = base.copy()
        self.sub_font.configure(size=max(base.cget("size") - 1, 8))
        self.sector_font = base.copy()
        self.sector_font.configure(weight="bold", size=max(base.cget("size") + 1, 9))
        self._name_font = self.name_font
        self._sub_font = self.sub_font
        self._sector_font = self.sector_font

    def _title_font(self):
        f = tkfont.nametofont("TkDefaultFont").copy()
        f.configure(size=max(f.cget("size") + 2, 12), weight="bold")
        self._title_font_ref = f
        return f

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
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel, add="+")
        self.canvas.bind_all("<Button-4>", self._on_mousewheel_linux, add="+")
        self.canvas.bind_all("<Button-5>", self._on_mousewheel_linux, add="+")
        self._wheel_bound = True

    def _on_mousewheel_unbind_all(self):
        if not self._wheel_bound:
            return
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")
        self._wheel_bound = False

    def _on_mousewheel(self, event):
        # On Windows event.delta is multiple of 120
        delta = event.delta
        if delta == 0:
            return
        self.canvas.yview_scroll(int(-1 * (delta / 120)), "units")

    def _on_mousewheel_linux(self, event):
        if event.num == 4:
            self.canvas.yview_scroll(-3, "units")
        elif event.num == 5:
            self.canvas.yview_scroll(3, "units")

    def _companies_csv_path(self):
        return ASSETS_DIR / COMPANIES_CSV_NAME

    def refresh(self):
        path = self._companies_csv_path()
        self.path_var.set(f"Source: {path}")
        try:
            self.companies = read_companies(path)
        except OSError as exc:
            self.companies = []
            self.status_var.set(f"Could not read CSV: {exc}")
            self._render()
            return

        if not path.exists():
            self.status_var.set(f"CSV not found in the assets folder: {COMPANIES_CSV_NAME}")
        elif not self.companies:
            self.status_var.set("No companies found in the CSV.")
        else:
            sectors = len({c["sector"] for c in self.companies})
            self.status_var.set(f"{len(self.companies)} companies in {sectors} sectors")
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

        for sector, items in grouped.items():
            is_open = self._sector_open.get(sector, False)
            self._sector_open.setdefault(sector, False)

            block = ttk.Frame(self.content)
            block.pack(fill="x", anchor="n", pady=(0, 8))

            header = tk.Frame(block, bg=ACCENT_SOFT, cursor="hand2", relief="groove", bd=2)
            header.pack(fill="x")

            arrow = "▼" if is_open else "▶"
            count = len(items)
            header_label = tk.Label(
                header,
                text=f"  {arrow}  {sector}  ({count})",
                font=self._sector_font,
                bg=ACCENT_SOFT,
                fg=ACCENT,
                anchor="w",
                padx=8,
                pady=8,
                cursor="hand2",
            )
            header_label.pack(fill="x")

            def _set_header_hover(h, l, color):
                h.configure(bg=color)
                l.configure(bg=color)

            for w in (header, header_label):
                w.bind("<Enter>", lambda e, h=header, l=header_label: _set_header_hover(h, l, "#D4D0C8"))
                w.bind("<Leave>", lambda e, h=header, l=header_label: _set_header_hover(h, l, ACCENT_SOFT))

            body = tk.Frame(block, bg=BG)
            if is_open:
                body.pack(fill="x")

            # Bind toggle
            for w in (header, header_label):
                w.bind("<Button-1>", lambda e, s=sector: self._toggle_sector(s))

            # Cards grid
            cards_frame = tk.Frame(body, bg=BG)
            cards_frame.pack(fill="both", expand=True, anchor="nw")

            block_info = {
                "sector": sector,
                "body": body,
                "cards_frame": cards_frame,
                "items": items,
                "header_label": header_label,
                "is_open": is_open,
            }
            self._sector_blocks.append(block_info)
            self._populate_cards(block_info)

        # Ensure scroll region updates
        self.content.update_idletasks()
        self._on_content_configure()
        # Apply current width layout
        self._last_cols = None
        self._on_canvas_configure(type("E", (), {"width": self.canvas.winfo_width() or 900})())

    def _populate_cards(self, block_info):
        frame = block_info["cards_frame"]
        for child in frame.winfo_children():
            child.destroy()

        for item in block_info["items"]:
            card = self._make_company_card(frame, item)
            # placement done by _relayout_cards
            card._company_item = item  # noqa: SLF001 (internal convenience)
        # actual grid placement happens in _relayout_cards

    def _make_company_card(self, parent, item):
        # A clickable "cell" with name and subtext
        card = tk.Frame(
            parent,
            bg=SURFACE,
            relief="groove",
            bd=2,
            padx=12,
            pady=10,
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
        for widget in (card, name_lbl, sub_lbl):
            widget.configure(bg="#FFFFFF")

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

    def _relayout_cards(self):
        cols = self._last_cols or max(1, (self.canvas.winfo_width() or 900) // self.CARD_MIN_WIDTH)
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
                card.grid(row=r, column=c, sticky="nsew", padx=4, pady=4)

    def _toggle_sector(self, sector):
        is_open = not self._sector_open.get(sector, False)
        self._set_sector_state(sector, is_open)

    def expand_all(self):
        for sector in self._sector_open:
            self._set_sector_state(sector, True)
        self.content.update_idletasks()
        self._on_content_configure()

    def collapse_all(self):
        for sector in self._sector_open:
            self._set_sector_state(sector, False)
        self.content.update_idletasks()
        self._on_content_configure()

    def _set_sector_state(self, sector, is_open):
        self._sector_open[sector] = is_open

        for block in self._sector_blocks:
            if block["sector"] != sector:
                continue
            block["is_open"] = is_open
            arrow = "▼" if is_open else "▶"
            count = len(block["items"])
            block["header_label"].configure(text=f"  {arrow}  {sector}  ({count})")

            body = block["body"]
            if is_open:
                if not body.winfo_manager():
                    body.pack(fill="x")
                    body.configure(height=1)
                    body.update_idletasks()
                    body.configure(height=body.winfo_reqheight())
            else:
                if body.winfo_manager():
                    body.pack_forget()
                    body.configure(height=0)
            break
        self.content.update_idletasks()
        self._on_content_configure()

    def _open_company_search(self, company_name):
        query = f"{company_name} NL careers"
        url = "https://www.google.com/search?q=" + quote_plus(query)
        try:
            webbrowser.open_new_tab(url)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Could not open the browser:\n{exc}")
