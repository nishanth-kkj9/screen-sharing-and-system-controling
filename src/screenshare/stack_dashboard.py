"""Tk window of the five-layer Network Stack Dashboard (Host and Viewer).

Everything shown comes from stack_controller (local snapshot + the peer's telemetry);
this module only draws it. Widgets are updated in place on the GUI thread, so a
one-second refresh does not flicker or lose the scroll position. Sizes come from font
metrics, so the layout follows the Windows display scaling setting."""
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

from screenshare import netstack_view as nv
from screenshare import telemetry as tm
from screenshare import transport_view

STATUS_COLORS = {tm.AVAILABLE: "#1f2937", tm.PENDING: "#6b7280", tm.UNSUPPORTED: "#6b7280",
                 tm.PERMISSION: "#b45309", tm.UNAVAILABLE: "#6b7280", tm.DISCONNECTED: "#6b7280",
                 tm.ERROR: "#b91c1c"}
FRESH_COLORS = {"live": "#15803d", "local": "#15803d", "stale": "#b45309", "none": "#4b5563",
                "waiting": "#4b5563", "disconnected": "#4b5563", "unsupported": "#4b5563",
                "withheld": "#4b5563", "error": "#b91c1c"}
CARD_BORDER = "#d1d5db"
MODES = (("both", "Side by side"), ("local", "This computer"), ("remote", "Remote computer"))
CHECK = "\u2713 "


def draw_shape(canvas, shape, color, size=14):
    """Status shape: the shape (not only the colour) tells live / stale / disconnected / error."""
    canvas.delete("all")
    a, b = 2, size - 2
    mid = size // 2
    if shape == "circle":
        canvas.create_oval(a, a, b, b, fill=color, outline=color)
    elif shape == "triangle":
        canvas.create_polygon(mid, a, b, b, a, b, fill=color, outline=color)
    elif shape == "square":
        canvas.create_rectangle(a, a, b, b, fill=color, outline=color)
    elif shape == "diamond":
        canvas.create_polygon(mid, a, b, mid, mid, b, a, mid, fill=color, outline=color)
    else:                                                    # ring: nothing to report yet
        canvas.create_oval(a, a, b, b, fill="", outline=color, width=2)


class Tooltip:
    """Small hover text (meaning, unit, source, scope). Created lazily, destroyed on leave."""

    def __init__(self, widget, text_func):
        self.widget, self.text_func, self.tip, self._job = widget, text_func, None, None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")

    def _enter(self, _event):
        self._job = self.widget.after(450, self._show)

    def _leave(self, _event):
        if self._job:
            self.widget.after_cancel(self._job)
            self._job = None
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None

    def _show(self):
        self._job = None
        try:
            text = self.text_func()
            if not text or not self.widget.winfo_exists():
                return
            self.tip = tk.Toplevel(self.widget)
            self.tip.wm_overrideredirect(True)
            self.tip.wm_geometry("+%d+%d" % (self.widget.winfo_rootx() + 12, self.widget.winfo_rooty() + self.widget.winfo_height() + 4))
            tk.Label(self.tip, text=text, justify="left", background="#fffbe6", relief="solid",
                     borderwidth=1, wraplength=420, padx=6, pady=4).pack()
        except tk.TclError:
            self.tip = None


class MetricCard(tk.Frame):
    def __init__(self, parent, fonts, bg):
        super().__init__(parent, bg=bg, highlightbackground=CARD_BORDER, highlightthickness=1, padx=8, pady=6)
        self.label = tk.Label(self, bg=bg, fg="#4b5563", anchor="w", font=fonts["small"])
        self.label.pack(fill="x")
        row = tk.Frame(self, bg=bg)
        row.pack(fill="x")
        self.value = tk.Label(row, bg=bg, anchor="w", font=fonts["value"])
        self.value.pack(side="left")
        self.unit = tk.Label(row, bg=bg, fg="#6b7280", anchor="w", font=fonts["small"])
        self.unit.pack(side="left", padx=(4, 0), pady=(4, 0))
        self.note = tk.Label(self, bg=bg, fg="#6b7280", anchor="w", font=fonts["small"], justify="left")
        self.note.pack(fill="x")
        self.set_wrap(190)
        self.metric = None
        for w in (self, self.label, row, self.value, self.unit, self.note):
            Tooltip(w, lambda: nv.metric_tooltip(self.metric) if self.metric else "")

    def set_metric(self, m):
        self.metric = m
        text, unit = nv.value_text(m)
        self.label.config(text=m["label"])
        self.value.config(text=text, fg=STATUS_COLORS.get(m["status"], "#1f2937"))
        self.unit.config(text=unit)
        reason = m.get("reason") if m["status"] != tm.AVAILABLE else None
        self.note.config(text=reason or "")

    def set_wrap(self, px):
        for w in (self.label, self.note, self.value):
            w.config(wraplength=px, justify="left")


class LayerPanel(ttk.Frame):
    """One computer's view of one layer: cards, tables, notes. Scrolls vertically."""

    CARD_CHARS = 24

    def __init__(self, parent, fonts, bg):
        super().__init__(parent)
        self.fonts, self.bg = fonts, bg
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        head = ttk.Frame(self)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", padx=4)
        self.chip = tk.Canvas(head, width=14, height=14, highlightthickness=0, bg=bg)
        self.title = ttk.Label(head, text="", font=fonts["bold"])
        self.title.pack(side="left")
        self.status = ttk.Label(head, text="", foreground="#374151")
        self.hide_na = False
        self.canvas = tk.Canvas(self, highlightthickness=0, bg=bg)
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.scroll.grid(row=1, column=1, sticky="ns")
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_width)
        for widget in (self.canvas, self.inner):
            widget.bind("<Enter>", self._grab_wheel, add="+")
            widget.bind("<Leave>", self._release_wheel, add="+")
        self.message = tk.Label(self.inner, bg=bg, fg="#4b5563", justify="left", anchor="w", font=fonts["bold"])
        self.summary = tk.Label(self.inner, bg=bg, fg="#4b5563", justify="left", anchor="w")
        self.cards_frame = tk.Frame(self.inner, bg=bg)
        self.tables_frame = tk.Frame(self.inner, bg=bg)
        self.extra = tk.Frame(self.inner, bg=bg)
        self.notes = tk.Label(self.inner, bg=bg, fg="#4b5563", justify="left", anchor="w", font=fonts["small"])
        self._cards, self._card_ids, self._tables, self._cols = {}, [], {}, 0
        self._cols_used = 0
        self._width = 0

    # scrolling
    def _grab_wheel(self, _e):
        self.canvas.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))
        self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))

    def _release_wheel(self, _e):
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.unbind_all(seq)

    def _on_width(self, event):
        self.canvas.itemconfigure(self._window, width=event.width)
        self._width = event.width
        wrap = max(200, event.width - 24)
        self.notes.config(wraplength=wrap)
        self.summary.config(wraplength=wrap)
        self.message.config(wraplength=wrap)
        card_px = self.fonts["small"].measure("0") * self.CARD_CHARS
        cols = max(1, event.width // max(card_px, 1))
        if cols != self._cols:
            self._cols = cols
            self._grid_cards()
        else:
            self._grid_cards_wrap()
        self.after_idle(self._settle)

    def _settle(self):
        """Re-measure after a wrap-width change so the last lines are never clipped."""
        try:
            self.inner.update_idletasks()
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except tk.TclError:
            pass

    def _grid_cards_wrap(self):
        wrap = max(120, (self._width - 24) // max(1, self._cols) - 34)
        for card in self._cards.values():
            card.set_wrap(wrap)

    def _grid_cards(self):
        cols = max(1, self._cols)
        for i, mid in enumerate(self._card_ids):
            self._cards[mid].grid(row=i // cols, column=i % cols, sticky="nsew", padx=3, pady=3)
        for c in range(max(cols, self._cols_used)):
            empty = c >= cols
            self.cards_frame.columnconfigure(c, weight=0 if empty else 1, uniform="" if empty else "card")
        self._cols_used = cols
        wrap = max(120, (getattr(self, "_width", 600) - 24) // cols - 34)   # text wraps inside its card
        for card in self._cards.values():
            card.set_wrap(wrap)

    # content
    def set_status(self, shape, color, text):
        """Status chip beside the panel title: shape + words (+ colour), never colour alone."""
        if text:
            self.chip.pack(side="left", padx=(10, 4))
            draw_shape(self.chip, shape, color)
            self.status.config(text=text)
            self.status.pack(side="left")
        else:
            self.chip.pack_forget()
            self.status.pack_forget()

    def show_message(self, title, text, status=None):
        self.title.config(text=title)
        self.set_status(*(status or (None, None, "")))
        for w in (self.summary, self.cards_frame, self.tables_frame, self.extra, self.notes):
            w.pack_forget()
        self.message.config(text=text)
        self.message.pack(fill="x", padx=6, pady=10)

    def show_layer(self, title, layer, key, status=None):
        self.title.config(text=title)
        self.set_status(*(status or (None, None, "")))
        self.message.pack_forget()
        metrics = [m for m in layer["metrics"] if not self.hide_na or m["status"] == tm.AVAILABLE]
        hidden = len(layer["metrics"]) - len(metrics)
        self.summary.config(text="%s - %s%s%s" % (nv.layer_summary(layer), nv.LAYER_STATUS_TEXT.get(layer["status"], ""),
                                                    "" if layer.get("age_s") is None else "; oldest source %.0f s old" % layer["age_s"],
                                                    "; %d not-available value%s hidden" % (hidden, "" if hidden == 1 else "s") if hidden else ""))
        self.summary.pack(fill="x", padx=6, pady=(2, 0))
        self.cards_frame.pack(fill="x", padx=2)
        self.tables_frame.pack(fill="x", padx=2)
        self.extra.pack(fill="x", padx=2)
        self.notes.pack(fill="x", padx=6, pady=(4, 8))
        ids = [m["id"] for m in metrics]
        if ids != self._card_ids:
            for card in self._cards.values():
                card.destroy()
            self._cards = {mid: MetricCard(self.cards_frame, self.fonts, self.bg) for mid in ids}
            self._card_ids = ids
            self._grid_cards()
        for m in metrics:
            self._cards[m["id"]].set_metric(m)
        self._update_tables(layer["tables"])
        self.notes.config(text="\n".join("• " + n for n in layer["notes"]))

    def _update_tables(self, tables):
        for name in [n for n in self._tables if n not in tables]:
            self._tables.pop(name)[0].destroy()
        for name, tab in tables.items():
            columns = tab["columns"]
            if name not in self._tables or self._tables[name][2] != columns:
                if name in self._tables:
                    self._tables.pop(name)[0].destroy()
                self._tables[name] = self._make_table(name, columns)
            frame, tree, _cols, last = self._tables[name]
            rows = nv.table_rows(tab)
            if rows != last:
                tree.delete(*tree.get_children())
                for row in rows:
                    tree.insert("", "end", values=row)
                tree.configure(height=max(1, min(len(rows), 8)))
                self._fit_columns(tree, columns, rows)
                self._tables[name] = (frame, tree, columns, rows)
        order = list(tables)
        for i, name in enumerate(order):
            self._tables[name][0].pack_forget()
        for name in order:
            self._tables[name][0].pack(fill="x", padx=4, pady=(6, 0))

    def _fit_columns(self, tree, columns, rows):
        """Every column is wide enough for its heading and its longest value (no clipped text);
        the horizontal scrollbar handles tables wider than the panel."""
        measure = self.fonts["small"].measure
        for i, col in enumerate(columns):
            longest = max([measure(str(col))] + [measure(str(r[i])) for r in rows if i < len(r)])
            tree.column(i, width=min(260, longest + 24), stretch=False)

    def _make_table(self, name, columns):
        frame = ttk.LabelFrame(self.tables_frame, text=TABLE_TITLES.get(name, name), padding=4)
        tree = ttk.Treeview(frame, columns=list(range(len(columns))), show="headings", height=1,
                            style="Host.Treeview" if self.fonts.get("tree_style") else "Treeview")
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(xscrollcommand=xscroll.set)
        measure = self.fonts["small"].measure
        for i, col in enumerate(columns):
            tree.heading(i, text=col)
            tree.column(i, width=max(70, measure(col) + 22), minwidth=50, anchor="w", stretch=False)
        tree.pack(fill="x")
        xscroll.pack(fill="x")
        return (frame, tree, list(columns), None)


TABLE_TITLES = {
    "viewers": "Connected Viewers (application layer)",
    "viewer_tcp": "Kernel TCP details per Viewer connection (TCP_INFO)",
    "os_tcp": "TCP connections on the application port, as the operating system lists them",
    "udp_endpoints": "UDP endpoints on this computer",
    "addresses": "IP addresses",
    "routes": "Routing table (what the operating system uses)",
    "neighbors": "Neighbour cache (IP address to link-layer address)",
    "adapters": "Network interfaces and their counters",
    "media": "Network interfaces: medium and link rate",
}


class NetworkStackDashboard(tk.Toplevel):
    """Five tabs x (this computer | remote computer). Created by StackController."""

    def __init__(self, parent, controller, role):
        super().__init__(parent)
        self.controller, self.role = controller, role
        self.title("Network Stack Dashboard - %s" % ("Host" if role == "host" else "Viewer"))
        self.minsize(900, 560)
        base = tkfont.nametofont("TkDefaultFont")
        size = abs(int(base.actual("size"))) or 9
        fam = base.actual("family")
        self.fonts = {"bold": tkfont.Font(root=self, family=fam, size=size, weight="bold"),
                      "title": tkfont.Font(root=self, family=fam, size=size + 4, weight="bold"),
                      "value": tkfont.Font(root=self, family=fam, size=size + 4, weight="bold"),
                      "small": tkfont.Font(root=self, family=fam, size=max(size - 1, 7)),
                      "tree_style": False}
        self.bg = ttk.Style(self).lookup("TFrame", "background") or self.cget("background")
        self.mode = tk.StringVar(value="both")
        self.share = tk.BooleanVar(value=bool(getattr(controller.endpoint, "telemetry_share", True)))
        self.hide_na = tk.BooleanVar(value=False)
        self.remote_chip_shape = "ring"
        self._local_last = None
        self._remote_entries = []
        self._remote_id = None
        self._stats = {"viewers": []}
        self._build_header()
        self._build_strip()
        self._build_tabs()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._apply_mode()
        self.show_remote([])

    # ---- construction
    def _build_header(self):
        head = ttk.Frame(self, padding=(10, 8, 10, 0))
        head.pack(fill="x")
        head.columnconfigure(1, weight=1)
        self.dot = tk.Canvas(head, width=18, height=18, highlightthickness=0, bg=self.bg)
        draw_shape(self.dot, "circle", FRESH_COLORS["local"], 18)
        self.dot.grid(row=0, column=0, rowspan=2, padx=(0, 8))
        self.heading = ttk.Label(head, text="Network Stack Dashboard", font=self.fonts["title"])
        self.heading.grid(row=0, column=1, sticky="w")
        self.sub = ttk.Label(head, text="", foreground="#374151")
        self.sub.grid(row=1, column=1, sticky="w")
        actions = ttk.Frame(head)
        actions.grid(row=0, column=2, rowspan=2, sticky="e")
        ttk.Button(actions, text="Refresh", command=self.controller.refresh).pack(side="left")
        copy = ttk.Menubutton(actions, text="Copy evidence")
        menu = tk.Menu(copy, tearoff=False)
        menu.add_command(label="This computer", command=lambda: self._copy("local"))
        menu.add_command(label="Remote computer", command=lambda: self._copy("remote"))
        copy.config(menu=menu)
        copy.pack(side="left", padx=(6, 0))
        self.copy_menu = menu
        bar = ttk.Frame(self, padding=(10, 6, 10, 0))
        bar.pack(fill="x")
        ttk.Label(bar, text="Show:").pack(side="left")
        self._mode_buttons = {}
        for value, text in MODES:
            btn = ttk.Radiobutton(bar, text=text, value=value, variable=self.mode, style="Toolbutton",
                                  command=self._apply_mode)
            btn.pack(side="left", padx=(4, 0))
            self._mode_buttons[value] = btn
        self.picker = ttk.Combobox(bar, state="readonly", width=24, values=[])
        self.picker.bind("<<ComboboxSelected>>", self._on_pick)
        self.share_box = ttk.Checkbutton(bar, text="Share my machine details with the other side",
                                         variable=self.share, command=lambda: self.controller.set_share(self.share.get()))
        self.share_box.pack(side="right")
        Tooltip(self.share_box, lambda: "When off, the other side is told you are not sharing and sees no values "
                                        "from this computer. Nothing else is sent in its place.")
        self.hide_box = ttk.Checkbutton(bar, text="Hide values that are not available", variable=self.hide_na,
                                        command=self._rerender)
        self.hide_box.pack(side="right", padx=(0, 14))
        self.local_fresh = ttk.Label(self, text="", padding=(10, 4, 10, 0))
        self.local_fresh.pack(fill="x")

    def _build_strip(self):
        """Encapsulation model as ONE explanatory line (a teaching model, not telemetry).
        It is not a second row of tabs: the tabs below are the only navigation."""
        self.strip_labels = {}
        ttk.Label(self, text="Each layer wraps the data from the layer above:  " + "  \u2192  ".join(nv.ENCAPSULATION) +
                             ".  (A teaching model; every value below is measured on the computer named in its panel.)",
                  foreground="#4b5563", padding=(10, 4, 10, 0), font=self.fonts["small"],
                  wraplength=900, justify="left").pack(fill="x")

    def _build_tabs(self):
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=8)
        self.panels = {}
        for key, title, pdu, shows, cannot in nv.LAYERS:
            tab = ttk.Frame(self.tabs, padding=4)
            self.tabs.add(tab, text="  %s  " % title)
            ttk.Label(tab, text="%s\nNot available here: %s" % (shows, cannot), foreground="#4b5563",
                      wraplength=1000, justify="left", font=self.fonts["small"]).pack(fill="x", padx=6, pady=(2, 6))
            body = ttk.Frame(tab)
            body.pack(fill="both", expand=True)
            body.rowconfigure(0, weight=1)
            local = LayerPanel(body, self.fonts, self.bg)
            remote = LayerPanel(body, self.fonts, self.bg)
            self.panels[key] = {"local": local, "remote": remote, "body": body}
            local.show_message("This computer", "Measuring...")
            remote.show_message("Remote computer", "Waiting for the other side...")
        self._legacy_widgets()

    def _legacy_widgets(self):
        """Host only: the per-Viewer summary table and the TCP feature explanation the
        earlier Transport dashboard had (kept: they carry the viva talking points)."""
        self.table = self.explain = None
        if self.role != "host":
            return
        extra = self.panels["transport"]["local"].extra
        top = ttk.LabelFrame(extra, text="Per Viewer connection (summary)", padding=6)
        top.pack(fill="x", padx=4, pady=(6, 0))
        columns = transport_view.VIEWER_COLUMNS[1:]
        self.table = ttk.Treeview(top, columns=columns, height=3)
        self.table.heading("#0", text=transport_view.VIEWER_COLUMNS[0])
        self.table.column("#0", width=150, anchor="w")
        for column, width in zip(columns, (80, 80, 110, 80, 85, 105, 85, 115)):
            self.table.heading(column, text=column)
            self.table.column(column, width=width, anchor="e", minwidth=60)
        self.table.pack(fill="x")
        self.note = ttk.Label(top, text="", wraplength=900, justify="left")
        self.note.pack(anchor="w", pady=(4, 0))
        bottom = ttk.LabelFrame(extra, text="What TCP is doing for this program", padding=6)
        bottom.pack(fill="x", padx=4, pady=(6, 0))
        self.explain = ttk.Treeview(bottom, columns=("what", "evidence"), height=7)
        self.explain.heading("#0", text="TCP feature")
        self.explain.heading("what", text="What it does")
        self.explain.heading("evidence", text="Live evidence")
        self.explain.column("#0", width=160, anchor="w")
        self.explain.column("what", width=240, anchor="w")
        self.explain.column("evidence", width=420, anchor="w")
        self.explain.pack(fill="x")
        self.update_stats({"viewers": []})

    # ---- behaviour
    def close(self):
        controller = self.controller
        self.destroy()
        controller.view_closed()

    def _copy(self, which):
        text = self.controller.evidence_text(which)
        if not text:
            text = "No data available for this side yet."
        self.clipboard_clear()
        self.clipboard_append(text)
        self.local_fresh.config(text="Copied %s evidence to the clipboard." % ("this computer's" if which == "local" else "the remote computer's"))

    def _apply_mode(self):
        mode = self.mode.get()
        for value, text in MODES:                                  # selected option also says so in words
            self._mode_buttons[value].config(text=(CHECK if value == mode else "") + text)
        for panels in self.panels.values():
            body = panels["body"]
            for side in ("local", "remote"):
                panels[side].grid_remove()
            body.columnconfigure(0, weight=1)
            body.columnconfigure(1, weight=1 if mode == "both" else 0)
            if mode in ("both", "local"):
                panels["local"].grid(row=0, column=0, sticky="nsew", padx=(0, 4 if mode == "both" else 0))
            if mode == "both":
                panels["remote"].grid(row=0, column=1, sticky="nsew", padx=(4, 0))
            elif mode == "remote":
                panels["remote"].grid(row=0, column=0, sticky="nsew")

    def _on_pick(self, _event):
        names = [e["name"] for e in self._remote_entries]
        i = self.picker.current()
        if 0 <= i < len(names):
            self._remote_id = self._remote_entries[i]["id"]
            self.controller.select(self._remote_id)
            self._render_remote()

    def update_stats(self, data):
        """Host stats event (unchanged contract): feeds the summary table and explanation."""
        self._stats = data
        if self.table is None:
            return
        rows = data["viewers"]
        live = set()
        for row, values in zip(rows, transport_view.viewer_rows(rows)):
            live.add(row["id"])
            if self.table.exists(row["id"]):
                self.table.item(row["id"], text=values[0], values=values[1:])
            else:
                self.table.insert("", "end", iid=row["id"], text=values[0], values=values[1:])
        for iid in self.table.get_children():
            if iid not in live:
                self.table.delete(iid)
        for feature, what, evidence in transport_view.explainer(rows):
            if self.explain.exists(feature):
                self.explain.item(feature, values=(what, evidence))
            else:
                self.explain.insert("", "end", iid=feature, text=feature, values=(what, evidence))
        if not rows:
            self.note.config(text="No Viewer connected.")
        elif any(r.get("tcp") for r in rows):
            self.note.config(text="App RTT is a PING/PONG over the TCP connection and includes the Viewer's "
                                  "processing time. TCP RTT, retransmissions, window and cwnd are read from the "
                                  "operating system; this program does not compute them.")
        else:
            self.note.config(text="Kernel TCP counters are not available on this computer (Windows 10 version "
                                  "1703 or later is needed). App RTT and skipped frames are still real measurements.")

    def show_local(self, data, freshness):
        self._local = data
        self._local_last = (data, freshness)
        meta = data["meta"]
        self.heading.config(text="Network Stack Dashboard - %s: %s" % ("Host" if self.role == "host" else "Viewer",
                                                                      meta.get("computer", "?")))
        iface = meta.get("interface")
        self.sub.config(text="Platform: %s    Interface: %s    Collector: %s" % (
            meta.get("platform", "?"), iface or "not identified",
            "running" if meta.get("collector_running") else "starting"))
        self.local_fresh.config(text="This computer: %s" % freshness)
        who = "This computer (%s)" % ("Host" if self.role == "host" else "Viewer")
        for key in nv.LAYER_ORDER:
            layer = data["layers"].get(key)
            panel = self.panels[key]["local"]
            if layer is None:
                panel.show_message(who, "No data")
            else:
                panel.show_layer("%s - %s" % (who, meta.get("computer", "?")), layer, key,
                                 status=("circle", FRESH_COLORS["local"], "Live - measured here"))

    def show_remote(self, entries):
        self._remote_entries = entries
        names = ["%s%s" % (e["name"], "" if e["connected"] else " (disconnected)") for e in entries]
        self.picker.config(values=names)
        if entries and self._remote_id not in [e["id"] for e in entries]:
            self._remote_id = entries[0]["id"]
            self.controller.select(self._remote_id)
        if len(entries) > 1:
            self.picker.pack(side="left", padx=(10, 0))
            self.picker.current([e["id"] for e in entries].index(self._remote_id))
        else:
            self.picker.pack_forget()
        self._render_remote()

    def _render_remote(self):
        entry = next((e for e in self._remote_entries if e["id"] == self._remote_id), None)
        other = "Viewer" if self.role == "host" else "Host"
        if entry is None:
            for key in nv.LAYER_ORDER:
                self.panels[key]["remote"].show_message(
                    "Remote computer (%s)" % other,
                    "Not connected.\nWhen a %s connects and the dashboard is open, its own machine's "
                    "data appears here." % other)
            return
        title = "Remote computer (%s): %s" % (other, entry["name"])
        st = nv.remote_status(entry)
        status = (st["shape"], FRESH_COLORS.get(st["state"], FRESH_COLORS["none"]), st["text"])
        self.remote_chip_shape = st["shape"]
        parsed = entry["parsed"]
        for key in nv.LAYER_ORDER:
            panel = self.panels[key]["remote"]
            layer = parsed["layers"].get(key) if parsed and not parsed.get("withheld") else None
            if layer is None:
                panel.show_message(title, entry["note"] or "No data from the other side for this layer.", status)
            else:
                panel.show_layer(title, layer, key, status=status)
                if entry["note"]:
                    panel.notes.config(text="\u2022 " + entry["note"] + "\n" + panel.notes.cget("text"))

    def _rerender(self):
        """Re-draw both sides after a display option (hide unavailable) changed."""
        for panels in self.panels.values():
            for side in ("local", "remote"):
                panels[side].hide_na = bool(self.hide_na.get())
        if self._local_last is not None:
            self.show_local(*self._local_last)
        self._render_remote()
