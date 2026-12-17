"""App shell: window, top navigation, tab switching, and the ttk style.

Builds the three tabs (``JobTrackerTab``, ``CompaniesTab``,
``CoverLetterTab``) and shows one at a time via ``show_tab`` (which also
binds/unbinds the Companies and Cover Letter tabs' global mouse-wheel
scrolling as they are shown/hidden). The top nav also has a **Sync**
button (opens ``SyncDialog``) and one sync runs in the background at
startup. ``main()``
creates the window, sets DPI awareness/icon, makes sure ``user_data/``
exists, and turns an unreadable applications CSV into a startup error
dialog instead of a traceback.
"""
import queue
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from . import sync
from .app_core import (
    ACCENT,
    ACCENT_HOVER,
    ACCENT_PRESSED,
    ACCENT_SOFT,
    APP_ICON_PNG,
    APP_TITLE,
    BG,
    BORDER,
    BORDER_STRONG,
    CsvFormatError,
    DATA_FILE,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    MUTED,
    SURFACE,
    SURFACE_ALT,
    SURFACE_HOVER,
    SURFACE_PRESSED,
    TEXT,
    ensure_user_data_directory,
)
from .companies_tab import CompaniesTab
from .dialogs import show_error
from .cover_letter_tab import CoverLetterTab
from .job_tracker_tab import JobTrackerTab
from .sync_dialog import SyncDialog

# Main application shell (top nav + pages)
# --------------------------------------------------------------------------
class JobTrackerApp(ttk.Frame):
    """Top-level shell: header navigation plus the three tab pages.

    Builds all tabs eagerly at startup (so data files/folders are
    created on first run) and shows one at a time via ``show_tab``.
    """

    def __init__(self, root):
        super().__init__(root)
        self.root = root
        self.pack(fill="both", expand=True)

        self._build_nav()

        self.page_container = tk.Frame(self, bg=BG)
        self.page_container.pack(fill="both", expand=True)
        self.page_container.grid_propagate(False)

        self.job_tab = JobTrackerTab(self.page_container, root=self.root)
        self.companies_tab = CompaniesTab(self.page_container)
        self.cover_letter_tab = CoverLetterTab(self.page_container)
        self.active_tab_name = None

        # show initial tab after layout so size is known
        self.root.after(0, lambda: self.show_tab("jobs"))

        # Pull the remote data (if configured) in the background, then
        # keep it fresh: on regaining focus and every minute while open.
        self._sync_thread_lock = threading.Lock()
        self._sync_results = queue.Queue()
        self._focus_sync_job = None
        self._auto_sync_interval_ms = 60_000
        self.root.bind("<FocusIn>", self._on_focus_in, add="+")
        self.root.after(500, self._poll_sync_results)
        self._schedule_periodic_sync()
        self.start_background_sync()

    # -- sync ------------------------------------------------------------
    def start_background_sync(self):
        """Run one sync in a daemon thread; the UI refreshes when it lands.

        Single-flight: a second call while a sync is already running is
        ignored (the next focus/timer tick retries).
        """
        if not self._sync_thread_lock.acquire(blocking=False):
            return

        def work():
            report = None
            try:
                report = sync.sync_once()
            except Exception:
                pass  # offline or not configured: keep local data
            finally:
                self._sync_thread_lock.release()
            if report is not None:
                # Tk calls must stay on the main thread: hand the result
                # to the poller instead of touching widgets from here.
                self._sync_results.put(report)

        threading.Thread(target=work, daemon=True).start()

    def _poll_sync_results(self):
        applied = False
        try:
            while True:
                report = self._sync_results.get_nowait()
                if report.get("applied"):
                    applied = True
        except queue.Empty:
            pass
        if applied:
            self._refresh_after_sync()
        self.root.after(500, self._poll_sync_results)

    def _on_focus_in(self, event=None):
        # Focus moves between widgets fire this constantly; debounce so
        # one sync runs shortly after the window really regains focus.
        if self._focus_sync_job is not None:
            try:
                self.root.after_cancel(self._focus_sync_job)
            except ValueError:
                pass
        self._focus_sync_job = self.root.after(1500, self._focus_sync_tick)

    def _focus_sync_tick(self):
        self._focus_sync_job = None
        if self.root.grab_current() is None:  # no modal dialog open
            self.start_background_sync()

    def _schedule_periodic_sync(self):
        self.root.after(self._auto_sync_interval_ms, self._periodic_sync_tick)

    def _periodic_sync_tick(self):
        if self.root.grab_current() is None:
            self.start_background_sync()
        self._schedule_periodic_sync()

    def _refresh_after_sync(self, report=None):
        try:
            if hasattr(self.job_tab, "reload"):
                self.job_tab.reload()
            if hasattr(self.cover_letter_tab, "reload"):
                self.cover_letter_tab.reload()
        except Exception:
            pass

    def _build_nav(self):
        self._setup_style()
        self._nav_buttons = {}
        self._nav_font = tkfont.Font(family=FONT_FAMILY, size=9)
        self._nav_font_active = tkfont.Font(family=FONT_SEMIBOLD, size=9)

        # Fluent app header: white layer on the grey canvas, hairline divider.
        nav = tk.Frame(self, bg=SURFACE, padx=16, pady=10)
        nav.pack(fill="x")

        # Brand mark: a solid accent tile with the app initials.
        mark = tk.Frame(nav, bg=ACCENT, width=32, height=32)
        mark.pack(side="left")
        mark.pack_propagate(False)
        tk.Label(
            mark, text="JT", bg=ACCENT, fg="#FFFFFF",
            font=(FONT_SEMIBOLD, 11),
        ).place(relx=0.5, rely=0.5, anchor="center")

        left = tk.Frame(nav, bg=SURFACE)
        left.pack(side="left", padx=(12, 0))
        tk.Label(
            left, text="Job Tracker", bg=SURFACE, fg=TEXT,
            font=(FONT_SEMIBOLD, 13),
        ).pack(anchor="w")
        tk.Label(
            left, text="Track applications and explore companies", bg=SURFACE, fg=MUTED,
            font=(FONT_FAMILY, 8),
        ).pack(anchor="w")

        tabs = tk.Frame(nav, bg=SURFACE)
        tabs.pack(side="right")

        self.nav_jobs = self._make_nav_button(tabs, "Job Tracking", lambda: self.show_tab("jobs"))
        self.nav_jobs.pack(side="left")
        self.nav_companies = self._make_nav_button(tabs, "Companies", lambda: self.show_tab("companies"))
        self.nav_companies.pack(side="left", padx=(8, 0))
        self.nav_cover_letters = self._make_nav_button(
            tabs, "Cover Letter Creation", lambda: self.show_tab("cover_letters")
        )
        self.nav_cover_letters.pack(side="left", padx=(8, 0))
        self.nav_sync = self._make_nav_button(
            tabs, "Sync", lambda: SyncDialog(self.root, on_synced=self._refresh_after_sync)
        )
        self.nav_sync.pack(side="left", padx=(8, 0))
        self._nav_buttons["jobs"] = self.nav_jobs
        self._nav_buttons["companies"] = self.nav_companies
        self._nav_buttons["cover_letters"] = self.nav_cover_letters
        self._nav_buttons["sync"] = self.nav_sync

        # Hairline divider between the header layer and the canvas.
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")

    def _setup_style(self):
        # Apply the Fluent look once: Segoe UI on a light-grey canvas, white
        # cards with hairline strokes, flat controls with 1px borders, and
        # the Fluent communication-blue accent. The clam theme is kept only
        # as the rendering engine; every visible token is overridden here.
        # (Tk/ttk has no rounded corners, blur or shadows, so Fluent's
        # elevation is suggested with layered fills and 1px strokes instead.)
        if getattr(self.root, "_jt_styled", False):
            return
        self.root._jt_styled = True
        self.root.configure(bg=BG)

        style = ttk.Style()
        if "clam" in style.theme_names():
            style.theme_use("clam")

        default = tkfont.nametofont("TkDefaultFont")
        default.configure(family=FONT_FAMILY, size=9)

        # Dropdown lists (combobox popups) follow the same tokens.
        self.root.option_add("*Listbox.background", SURFACE)
        self.root.option_add("*Listbox.foreground", TEXT)
        self.root.option_add("*Listbox.selectBackground", ACCENT_SOFT)
        self.root.option_add("*Listbox.selectForeground", TEXT)
        self.root.option_add("*Listbox.highlightThickness", 1)
        self.root.option_add("*Listbox.font", (FONT_FAMILY, 9))

        style.configure(".", background=BG, foreground=TEXT, fieldbackground=SURFACE, bordercolor=BORDER,
                        font=(FONT_FAMILY, 9))
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED)
        style.configure("Card.TFrame", background=SURFACE)
        style.configure("Card.TLabel", background=SURFACE, foreground=TEXT)

        # Any remaining group boxes read as flat white cards, not grooves.
        style.configure("TLabelframe", background=SURFACE, bordercolor=BORDER, relief="solid", borderwidth=1)
        style.configure("TLabelframe.Label", background=SURFACE, foreground=TEXT,
                        font=(FONT_SEMIBOLD, 9))

        # Text inputs: white field, hairline accessible stroke; clam draws
        # the accent focus ring on its own. (Comboboxes need an explicit
        # white `background` or clam paints the field a beige-grey.)
        style.configure("TEntry", padding=(8, 5), relief="flat", borderwidth=1,
                        fieldbackground=SURFACE, bordercolor=BORDER_STRONG,
                        font=(FONT_FAMILY, 9))
        style.configure("TCombobox", padding=(8, 5), relief="solid", borderwidth=1,
                        fieldbackground=SURFACE, background=SURFACE,
                        bordercolor=BORDER_STRONG, arrowcolor=TEXT,
                        font=(FONT_FAMILY, 9))
        style.map("TCombobox",
                  fieldbackground=[("readonly", SURFACE), ("disabled", SURFACE_HOVER)],
                  background=[("readonly", SURFACE), ("active", SURFACE_HOVER)],
                  bordercolor=[("active", BORDER_STRONG), ("focus", ACCENT)])

        # Secondary button: white fill, 1px stroke, subtle hover/pressed fills.
        # (clam only draws the stroke reliably with relief="solid".)
        style.configure("TButton", padding=(14, 6), relief="solid", background=SURFACE,
                        foreground=TEXT, borderwidth=1, bordercolor=BORDER_STRONG,
                        focuscolor=SURFACE, font=(FONT_FAMILY, 9))
        style.map("TButton",
                  background=[("pressed", SURFACE_PRESSED), ("active", SURFACE_HOVER),
                              ("disabled", SURFACE_HOVER)],
                  foreground=[("disabled", "#A19F9D")],
                  bordercolor=[("active", BORDER_STRONG), ("pressed", BORDER_STRONG)])

        # Primary (accent) button: solid brand fill, white semibold label.
        style.configure("Accent.TButton", padding=(14, 6), relief="solid", background=ACCENT,
                        foreground="#FFFFFF", borderwidth=1, bordercolor=ACCENT,
                        focuscolor=ACCENT, font=(FONT_SEMIBOLD, 9))
        style.map("Accent.TButton",
                  background=[("pressed", ACCENT_PRESSED), ("active", ACCENT_HOVER),
                              ("disabled", SURFACE_PRESSED)],
                  foreground=[("disabled", "#A19F9D")],
                  bordercolor=[("active", ACCENT_HOVER), ("pressed", ACCENT_PRESSED),
                               ("disabled", SURFACE_PRESSED)])

        # Subtle ("ghost") button: no stroke; the hover/pressed fill appears
        # on interaction. Used for lower-emphasis actions.
        style.configure("Ghost.TButton", padding=(14, 6), relief="flat", background=SURFACE,
                        foreground=TEXT, borderwidth=0, focuscolor=SURFACE,
                        font=(FONT_FAMILY, 9))
        style.map("Ghost.TButton",
                  background=[("pressed", SURFACE_PRESSED), ("active", SURFACE_HOVER),
                              ("disabled", SURFACE)],
                  foreground=[("disabled", "#A19F9D")])

        # Icon-only buttons (the cover-letter "check API key" refresh
        # symbol, U+1F504). Segoe UI/Symbol have no such emoji glyph, so
        # Windows font fallback supplies it (Segoe UI Emoji); other
        # platforms substitute a font that has it. The smaller vertical
        # padding compensates for the larger font so the button lines up
        # with its neighbours.
        style.configure("Icon.TButton", padding=(8, 2), relief="solid", background=SURFACE,
                        foreground=TEXT, borderwidth=1, bordercolor=BORDER_STRONG,
                        focuscolor=SURFACE, font=("Segoe UI Symbol", 12))
        style.map("Icon.TButton",
                  background=[("pressed", SURFACE_PRESSED), ("active", SURFACE_HOVER),
                              ("disabled", SURFACE_HOVER)],
                  foreground=[("disabled", "#A19F9D")])

        # Data grid: white rows, near-white header. Selection is shown by
        # bold text (a treeview tag in the Job Tracking tab), *not* by
        # recolouring the row, so a selected row keeps its status colour
        # and a status change stays visible while the row is selected.
        style.configure("Treeview",
                        background=SURFACE,
                        fieldbackground=SURFACE,
                        foreground=TEXT,
                        rowheight=32,
                        bordercolor=BORDER,
                        relief="flat",
                        borderwidth=1,
                        font=(FONT_FAMILY, 9))
        style.configure("Treeview.Heading",
                        background=SURFACE_ALT,
                        foreground="#424242",
                        relief="flat",
                        borderwidth=1,
                        padding=(8, 7),
                        font=(FONT_SEMIBOLD, 9))
        style.map("Treeview.Heading",
                  background=[("active", SURFACE_HOVER), ("pressed", SURFACE_PRESSED)])
        # Clear the theme's selected-state map (clam otherwise recolours
        # selected rows and overrides the per-status row tags). With no
        # map entry, selected rows keep their tag colours; the bold
        # "selected_row" tag marks them instead.
        style.map("Treeview", background=[], foreground=[])

        # Slim, flat scrollbars on a near-white trough.
        style.configure("Vertical.TScrollbar", gripcount=0, background="#C8C8C8",
                        troughcolor=SURFACE_HOVER, bordercolor=BORDER,
                        relief="flat", borderwidth=0, arrowcolor=MUTED)
        style.configure("Horizontal.TScrollbar", gripcount=0, background="#C8C8C8",
                        troughcolor=SURFACE_HOVER, bordercolor=BORDER,
                        relief="flat", borderwidth=0, arrowcolor=MUTED)

    def _make_nav_button(self, parent, text, command):
        # Fluent nav item: borderless text button; the active page gets the
        # brand-tint fill with an accent label, hovering gets a subtle fill.
        btn = tk.Button(
            parent, text=text, command=command,
            bg=SURFACE, fg="#424242",
            activebackground=SURFACE_HOVER, activeforeground=TEXT,
            relief="flat", bd=0, padx=14, pady=6, cursor="hand2",
            font=self._nav_font,
        )
        btn.bind("<Enter>", lambda e, b=btn: self._on_nav_hover(b, True))
        btn.bind("<Leave>", lambda e, b=btn: self._on_nav_hover(b, False))
        return btn

    def _on_nav_hover(self, btn, entering):
        if btn is self._nav_buttons.get(self.active_tab_name):
            return  # the active pill keeps its tint while hovered
        btn.configure(bg=SURFACE_HOVER if entering else SURFACE)

    def _sync_nav(self):
        for name, btn in self._nav_buttons.items():
            active = name == self.active_tab_name
            if active:
                btn.configure(bg=ACCENT_SOFT, fg=ACCENT, font=self._nav_font_active)
            else:
                btn.configure(bg=SURFACE, fg="#424242", font=self._nav_font)

    def show_tab(self, name):
        """Show tab ``"jobs"`` / ``"companies"`` / ``"cover_letters"``.

        Re-clicking the active Companies/Cover Letter tab refreshes it.
        Showing either of those binds its global mouse-wheel scrolling;
        leaving unbinds it. Job tab focuses the role entry.
        """
        tabs = {
            "jobs": self.job_tab,
            "companies": self.companies_tab,
            "cover_letters": self.cover_letter_tab,
        }
        if name not in tabs:
            return

        if self.active_tab_name == name:
            if name == "companies":
                self.companies_tab.refresh()
            elif name == "cover_letters":
                self.cover_letter_tab.refresh()
            return

        old = self.active_tab_name
        if old in tabs:
            tabs[old].pack_forget()
        self.companies_tab._on_mousewheel_unbind_all()
        self.cover_letter_tab._on_mousewheel_unbind_all()

        self.active_tab_name = name
        tabs[name].pack(fill="both", expand=True)
        if name == "jobs":
            self.root.after(80, lambda: self.job_tab.role_entry.focus_set())
        elif name == "companies":
            self.companies_tab._on_mousewheel_bind_all()
            self.companies_tab.refresh()
        else:
            self.cover_letter_tab._on_mousewheel_bind_all()
            self.cover_letter_tab.refresh()
            self.root.after(80, lambda: self.cover_letter_tab.url_entry.focus_set())

        self._sync_nav()


def main():
    """Create the window, ensure ``user_data/``, build the shell, run the loop.

    An unreadable applications CSV becomes an error dialog (file left
    untouched) instead of a traceback.
    """
    if sys.platform == "win32":  # crisp text on high-DPI screens
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    root = tk.Tk()
    root.configure(bg=BG)
    root.title(APP_TITLE)
    root.geometry("1100x740")
    root.minsize(920, 580)
    try:
        root._icon = tk.PhotoImage(file=str(APP_ICON_PNG))  # keep a reference
        root.iconphoto(True, root._icon)
    except tk.TclError:
        pass
    try:
        ensure_user_data_directory()
        JobTrackerApp(root)
    except (CsvFormatError, OSError) as exc:
        show_error(
            APP_TITLE,
            f"Could not open your data file:\n{DATA_FILE}\n\n{exc}\n\n"
            "The file has not been changed. Fix it or move it aside, then start the app again.",
            parent=root,
        )
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
