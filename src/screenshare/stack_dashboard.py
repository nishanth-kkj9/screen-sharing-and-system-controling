"""Tk window of the five-layer Network Stack Dashboard (Host and Viewer).

Everything shown comes from stack_controller (local snapshot + the peer's telemetry);
this module only draws it. Widgets are updated in place on the GUI thread, so a
one-second refresh does not flicker or lose the scroll position. Sizes come from font
metrics, so the layout follows the Windows display scaling setting."""
import os
import subprocess
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

from screenshare import netstack_view as nv
from screenshare import telemetry as tm
from screenshare import transport_view
from screenshare import trends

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
    """Hover text (meaning, unit, source, scope).

    Rules (Windows tooltip guidance, Carbon, NN/g, and CPython's own idlelib tooltip):
    one tooltip on screen at a time; it never sits under the pointer (that caused the
    Leave/Enter flicker); it is dismissed when the pointer leaves, on click or wheel, when
    the anchor is destroyed, and after LIFETIME at the latest. Because Tk sometimes does
    not deliver <Leave> (fast moves, redrawn cards), a watcher also checks the pointer
    position while the tip is visible, so a tip can never stay stuck on screen."""

    DELAY, POLL, LIFETIME = 500, 200, 12000
    _active = None

    def __init__(self, widget, text_func):
        self.widget, self.text_func = widget, text_func
        self.tip = self._job = self._watch_job = self._expire_job = None
        self.attach(widget)

    def attach(self, widget):
        """Also trigger this tooltip from a child widget (the anchor stays the card)."""
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._press, add="+")
        widget.bind("<MouseWheel>", self._press, add="+")
        widget.bind("<Destroy>", self._destroyed, add="+")

    # geometry
    def _pointer(self):
        return self.widget.winfo_pointerxy()

    def _inside(self):
        try:
            px, py = self._pointer()
            x, y = self.widget.winfo_rootx(), self.widget.winfo_rooty()
            return (self.widget.winfo_exists() and x <= px < x + self.widget.winfo_width()
                    and y <= py < y + self.widget.winfo_height())
        except tk.TclError:
            return False

    # events
    def _enter(self, _event):
        if self.tip is not None:
            return
        self._cancel(self._job)                          # a second Enter must not orphan the first timer
        self._job = self.widget.after(self.DELAY, self._show)

    def _leave(self, _event):
        if self._inside():                               # pointer only moved onto a child of the same card
            return
        self.hide()

    def _press(self, _event):
        self.hide()

    def _destroyed(self, event):
        if event.widget is self.widget:
            self.hide()

    # show / hide
    def _show(self):
        self._job = None
        if self.tip is not None or not self._inside():
            return
        try:
            text = self.text_func()
            if not text:
                return
            Tooltip.hide_active()
            px, py = self._pointer()
            tip = tk.Toplevel(self.widget)
            tip.wm_overrideredirect(True)
            label = tk.Label(tip, text=text, justify="left", background="#fffbe6", foreground="#1f2937",
                             relief="solid", borderwidth=1, wraplength=420, padx=6, pady=4)
            label.pack()
            tip.update_idletasks()
            x, y = px + 16, py + 22                      # below-right of the pointer: never under it
            sw, sh = tip.winfo_screenwidth(), tip.winfo_screenheight()
            x = max(0, min(x, sw - tip.winfo_reqwidth() - 4))
            if y + tip.winfo_reqheight() > sh - 4:       # no room below: put it above the pointer
                y = max(0, py - tip.winfo_reqheight() - 12)
            tip.wm_geometry("+%d+%d" % (x, y))
            self.tip = tip
            Tooltip._active = self
            self._watch_job = self.widget.after(self.POLL, self._watch)
            self._expire_job = self.widget.after(self.LIFETIME, self.hide)
        except tk.TclError:
            self.hide()

    def _watch(self):
        self._watch_job = None
        if self.tip is None:
            return
        if not self._inside():
            self.hide()
            return
        try:
            self._watch_job = self.widget.after(self.POLL, self._watch)
        except tk.TclError:
            self.hide()

    def _cancel(self, job):
        if job is not None:
            try:
                self.widget.after_cancel(job)
            except tk.TclError:
                pass

    def hide(self):
        for name in ("_job", "_watch_job", "_expire_job"):
            self._cancel(getattr(self, name))
            setattr(self, name, None)
        tip, self.tip = self.tip, None
        if tip is not None:
            try:
                tip.destroy()
            except tk.TclError:
                pass
        if Tooltip._active is self:
            Tooltip._active = None

    @classmethod
    def hide_active(cls):
        if cls._active is not None:
            cls._active.hide()


class MetricCard(tk.Frame):
    """One value. The big number shrinks to the bold font when it would not fit, and the unit
    drops under the number when both do not fit in one line, so nothing is clipped or split
    (an IP address is never broken across two lines)."""

    def __init__(self, parent, fonts, bg):
        super().__init__(parent, bg=bg, highlightbackground=CARD_BORDER, highlightthickness=1, padx=8, pady=6)
        self.fonts, self._px, self._text, self._unit_text = fonts, 190, "", ""
        self.label = tk.Label(self, bg=bg, fg="#4b5563", anchor="w", font=fonts["small"])
        self.label.pack(fill="x")
        row = tk.Frame(self, bg=bg)
        row.pack(fill="x")
        self.row = row
        self.value = tk.Label(row, bg=bg, anchor="w", font=fonts["value"])
        self.value.grid(row=0, column=0, sticky="w")
        self.unit = tk.Label(row, bg=bg, fg="#4b5563", anchor="w", font=fonts["small"])
        self.unit.grid(row=0, column=1, sticky="w", padx=(4, 0), pady=(4, 0))
        self.note = tk.Label(self, bg=bg, fg="#4b5563", anchor="w", font=fonts["small"], justify="left")
        self.note.pack(fill="x")
        self.metric = None
        self.set_wrap(190)
        tip = Tooltip(self, lambda: nv.metric_tooltip(self.metric) if self.metric else "")
        for w in (self.label, row, self.value, self.unit, self.note):
            tip.attach(w)

    def set_metric(self, m):
        self.metric = m
        self._text, self._unit_text = nv.value_text(m)
        self.label.config(text=m["label"])
        self.value.config(text=self._text, fg=STATUS_COLORS.get(m["status"], "#1f2937"))
        self.unit.config(text=self._unit_text)
        reason = m.get("reason") if m["status"] != tm.AVAILABLE else None
        self.note.config(text=reason or "")
        self._fit()

    def set_wrap(self, px):
        self._px = px
        for w in (self.label, self.note, self.value):
            w.config(wraplength=px, justify="left")
        self._fit()

    def _fit(self):
        px = max(60, self._px)
        big, bold = self.fonts["value"], self.fonts["bold"]
        font = big if big.measure(self._text) <= px else bold
        self.value.config(font=font)
        unit_px = self.fonts["small"].measure(self._unit_text) + 8 if self._unit_text else 0
        beside = font.measure(self._text) + unit_px <= px
        if beside:
            self.unit.grid_configure(row=0, column=1, padx=(4, 0), pady=(4, 0))
        else:
            self.unit.grid_configure(row=1, column=0, padx=0, pady=0)


class SmoothScroller:
    """Glides a canvas to a target position instead of jumping a whole step per wheel click.

    Each wheel notch (Windows delta 120, or Linux button 4/5) moves the TARGET by STEP pixels;
    a ~60 fps timer eases the canvas towards it (each frame covers EASE of the remaining
    distance), so it starts fast and settles softly. Notches add up, precision touchpads
    (small deltas) scroll in proportion, it never overshoots or leaves the content, and it
    re-reads the real position when the user dragged the scrollbar."""

    STEP, EASE, FRAME_MS = 72, 0.25, 16

    def __init__(self, canvas):
        self.canvas = canvas
        self._job = None
        self._cur = self._target = 0.0

    @property
    def animating(self):
        return self._job is not None

    def _total(self):
        try:
            x0, y0, x1, y1 = (float(v) for v in str(self.canvas.cget("scrollregion")).split())
            return y1 - y0
        except (ValueError, tk.TclError):
            box = self.canvas.bbox("all")
            return float(box[3] - box[1]) if box else 0.0

    def _max(self):
        c = self.canvas
        border = 2 * (int(str(c.cget("highlightthickness"))) + int(str(c.cget("borderwidth"))))
        return max(0.0, self._total() - (c.winfo_height() - border))

    def wheel(self, delta=None, button=None):
        if delta:
            px = -delta / 120.0 * self.STEP
        else:
            px = self.STEP if button == 5 else -self.STEP
        total = self._total()
        if total <= 0 or self._max() <= 0:
            return
        if not self.animating:                                   # start from where the view really is
            now = self.canvas.yview()[0] * total
            if abs(now - self._target) > 2:                      # user dragged the scrollbar; not Tk's 2 px highlight offset
                self._cur = self._target = now
        self._target = min(self._max(), max(0.0, self._target + px))
        if not self.animating:
            self._job = self.canvas.after(self.FRAME_MS, self._frame)

    def _frame(self):
        self._job = None
        total = self._total()
        if total <= 0:
            return
        diff = self._target - self._cur
        self._cur = self._target if abs(diff) < 1.0 else self._cur + diff * self.EASE
        self.canvas.yview_moveto(self._cur / total)
        if self._cur != self._target:
            self._job = self.canvas.after(self.FRAME_MS, self._frame)

    def stop(self):
        if self._job is not None:
            try:
                self.canvas.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None


def heading_width(widget, text, default):
    """A column is never narrower than its own heading (the heading font is larger than the
    body font on Windows, so fixed pixel widths clipped words like 'Window')."""
    style = ttk.Style(widget)
    value = style.lookup("Treeview.Heading", "font") or "TkHeadingFont"
    try:
        font = tkfont.Font(root=widget, font=value)
    except tk.TclError:
        font = tkfont.Font(root=widget, font="TkHeadingFont")
    return max(default, font.measure(str(text)) + 24)


def add_xscrollbar(tree, parent):
    """A horizontal scrollbar, so a table wider than its panel is scrolled, not cut off."""
    xscroll = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
    tree.configure(xscrollcommand=xscroll.set)
    xscroll.pack(fill="x")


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
        self.head = head
        self.title = ttk.Label(head, text="", font=fonts["bold"])
        self.title.grid(row=0, column=0, sticky="w")
        self.badge = ttk.Frame(head)                      # status chip: shape + words
        self.chip = tk.Canvas(self.badge, width=14, height=14, highlightthickness=0, bg=bg)
        self.status = ttk.Label(self.badge, text="", foreground="#374151")
        self.chip.pack(side="left", padx=(0, 4))
        self.status.pack(side="left")
        head.bind("<Configure>", lambda e: self._layout_head())
        self.hide_na = False
        self.canvas = tk.Canvas(self, highlightthickness=0, bg=bg, yscrollincrement=24)
        self.scroller = SmoothScroller(self.canvas)
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self._scrollbar_command)
        self.scroll.bind("<ButtonPress-1>", lambda e: self.scroller.stop(), add="+")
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
    def _scrollbar_command(self, *args):
        self.scroller.stop()                                   # the user is dragging: no gliding against the hand
        self.canvas.yview(*args)

    def _grab_wheel(self, _e):
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind_all(seq, self._on_wheel)

    def _on_wheel(self, event):
        w = event.widget
        if isinstance(w, ttk.Treeview) and w.yview() != (0.0, 1.0):
            return None                                        # a table that scrolls itself keeps the wheel
        self.scroller.wheel(delta=getattr(event, "delta", 0) or None, button=getattr(event, "num", None))
        return "break"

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
        """Status chip beside the panel title: shape + words (+ colour), never colour alone.
        In a narrow panel it moves under the title instead of being cut off."""
        if text:
            draw_shape(self.chip, shape, color)
            self.status.config(text=text)
            self._has_status = True
        else:
            self._has_status = False
            self.badge.grid_remove()
        self._layout_head()

    def _layout_head(self):
        if not getattr(self, "_has_status", False):
            return
        room = self.head.winfo_width() - self.title.winfo_reqwidth() - 24
        need = self.badge.winfo_reqwidth()
        beside = need <= room
        pos = (0, 1) if beside else (1, 0)
        if getattr(self, "_head_pos", None) == pos:
            return                                 # grid() would fire <Configure> again: no loop
        self._head_pos = pos
        self.badge.grid(row=pos[0], column=pos[1], sticky="w", padx=(10 if beside else 0, 0))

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
        self.summary.config(text="%s%s%s" % (nv.layer_summary(layer),
                                              nv.age_text(layer),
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

    def _table_fonts(self):
        """(body font, heading font) exactly as the Treeview draws them. Measuring with any other
        font (the old code used the smaller card font) makes columns too narrow and clips the text."""
        if self.fonts.get("table_fonts") is None:
            style = ttk.Style(self)

            def font_of(widget_style, fallback):
                value = style.lookup(widget_style, "font") or fallback
                try:
                    return tkfont.Font(root=self, font=value)
                except tk.TclError:
                    return tkfont.Font(root=self, font=fallback)
            body_style = "Host.Treeview" if self.fonts.get("tree_style") else "Treeview"
            self.fonts["table_fonts"] = (font_of(body_style, "TkDefaultFont"),
                                         font_of("Treeview.Heading", "TkHeadingFont"))
        return self.fonts["table_fonts"]

    def _fit_columns(self, tree, columns, rows):
        """Every column is wide enough for its heading and its longest value (no clipped text);
        the horizontal scrollbar handles tables wider than the panel."""
        body, head = self._table_fonts()
        for i, col in enumerate(columns):
            widest = max([head.measure(str(col)) + 24] + [body.measure(str(r[i])) + 20 for r in rows if i < len(r)])
            tree.column(i, width=max(50, widest), stretch=False)   # no cap: the scrollbar handles wide tables

    def _make_table(self, name, columns):
        frame = ttk.LabelFrame(self.tables_frame, text=TABLE_TITLES.get(name, name), padding=4)
        tree = ttk.Treeview(frame, columns=list(range(len(columns))), show="headings", height=1,
                            style="Host.Treeview" if self.fonts.get("tree_style") else "Treeview")
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(xscrollcommand=xscroll.set)
        head = self._table_fonts()[1]
        for i, col in enumerate(columns):
            tree.heading(i, text=col)
            tree.column(i, width=max(70, head.measure(col) + 24), minwidth=50, anchor="w", stretch=False)
        tree.pack(fill="x")
        xscroll.pack(fill="x")
        return (frame, tree, list(columns), None)


THIS_COLOR, REMOTE_COLOR = "#1d4ed8", "#b45309"


class TrendChart(tk.Canvas):
    """One live graph. This computer: solid line, round end marker. Remote computer: dashed line,
    square end marker (colour is never the only cue). A gap in a line means the value was not
    available; it is never drawn as 0."""
    LEFT, RIGHT, TOP, BOTTOM = 58, 14, 44, 24

    def __init__(self, parent, fonts, title, unit):
        super().__init__(parent, height=170, bg="white", highlightthickness=1, highlightbackground=CARD_BORDER)
        self.fonts, self.title_text, self.unit = fonts, title, unit
        self.data = ([], [], True, True)
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_series(self, local, remote, show_local=True, show_remote=True):
        self.data = (local, remote, show_local, show_remote)
        self.redraw()

    def _sides(self):
        local, remote, show_local, show_remote = self.data
        out = []
        if show_local:
            out.append(("This computer", local, THIS_COLOR, None, "round"))
        if show_remote:
            out.append(("Remote computer", remote, REMOTE_COLOR, (6, 3), "square"))
        return out

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 140 or h < 100:
            return                                           # not laid out yet
        left, top = self.LEFT, self.TOP
        pw, ph = w - left - self.RIGHT, h - top - self.BOTTOM
        window = trends.WINDOW_SECONDS
        sides = self._sides()
        self.create_text(8, 6, anchor="nw", text="%s (%s)" % (self.title_text, self.unit), font=self.fonts["bold"])
        x = 8
        for label, points, color, dash, marker in sides:               # legend with the latest value
            latest = next((v for age, v in reversed(points) if v is not None and age <= trends.GAP_SECONDS), None)
            self.create_line(x, 31, x + 24, 31, fill=color, width=2, dash=dash)
            text = "%s: %s" % (label, "not available" if latest is None else trends.tick_text(latest))
            item = self.create_text(x + 30, 31, anchor="w", text=text, font=self.fonts["small"])
            x = self.bbox(item)[2] + 16
        values = [v for _l, points, *_rest in sides for _a, v in points if v is not None]
        top_value = trends.nice_ceiling(max(values)) if values else 1.0
        for i in range(5):                                             # grid and y labels
            y = top + ph - ph * i / 4.0
            self.create_line(left, y, left + pw, y, fill="#e5e7eb")
            if values:
                self.create_text(left - 6, y, anchor="e", text=trends.tick_text(top_value * i / 4.0),
                                 font=self.fonts["small"], fill="#4b5563")
        for frac, text in ((0.0, "-%d s" % window), (0.5, "-%d s" % (window / 2)), (1.0, "now")):
            self.create_text(left + pw * frac, top + ph + 4, anchor="n" if 0 < frac < 1 else ("nw" if frac == 0 else "ne"),
                             text=text, font=self.fonts["small"], fill="#4b5563")
        self.create_rectangle(left, top, left + pw, top + ph, outline=CARD_BORDER)
        if not values:
            self.create_text(left + pw / 2, top + ph / 2, width=max(80, pw - 20), justify="center",
                             text="No values yet. A line appears when this value is available.",
                             font=self.fonts["small"], fill="#4b5563")
            return
        for _label, points, color, dash, marker in sides:
            for run in trends.runs(points):
                coords = [(left + (window - age) / window * pw, top + ph - v / top_value * ph) for age, v in run]
                if len(coords) >= 2:
                    self.create_line(*[c for xy in coords for c in xy], fill=color, width=2, dash=dash)
            last = next((r[-1] for r in reversed(trends.runs(points)) if r), None)
            if last and last[0] <= trends.GAP_SECONDS:
                cx = left + (window - last[0]) / window * pw
                cy = top + ph - last[1] / top_value * ph
                if marker == "round":
                    self.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill=color, outline=color)
                else:
                    self.create_rectangle(cx - 4, cy - 4, cx + 4, cy + 4, fill=color, outline=color)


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
        self._trend_last = None
        self._build_header()
        self._build_strip()
        self._build_tabs()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._apply_mode()
        self.show_remote([])
        self.update_idletasks()                      # never let the header or the option row be clipped
        need = max(self.head.winfo_reqwidth(), self.bar_left.winfo_reqwidth(), self.bar_right.winfo_reqwidth())
        self.minsize(max(900, need + 24), 560)

    # ---- construction
    def _build_header(self):
        head = ttk.Frame(self, padding=(10, 8, 10, 0))
        head.pack(fill="x")
        head.columnconfigure(1, weight=1)
        self.head = head
        self.dot = tk.Canvas(head, width=18, height=18, highlightthickness=0, bg=self.bg)
        draw_shape(self.dot, "circle", FRESH_COLORS["local"], 18)
        self.dot.grid(row=0, column=0, rowspan=2, padx=(0, 8))
        self.heading = ttk.Label(head, text="Network Stack Dashboard", font=self.fonts["title"])
        self.heading.grid(row=0, column=1, sticky="w")
        self.sub = ttk.Label(head, text="", foreground="#374151")
        self.sub.grid(row=1, column=1, sticky="w")
        actions = ttk.Frame(head)
        actions.grid(row=0, column=2, rowspan=2, sticky="e")

        def fit_heading(event=None):
            wrap = max(200, head.winfo_width() - actions.winfo_reqwidth() - 40)
            if self.heading.cget("wraplength") != wrap:   # every set re-lays out: guard the loop
                self.heading.config(wraplength=wrap)
                self.sub.config(wraplength=wrap)
        head.bind("<Configure>", fit_heading)

        ttk.Button(actions, text="Refresh", command=self.controller.refresh).pack(side="left")
        self.record_btn = ttk.Button(actions, text="Start recording", command=self._toggle_recording)
        self.record_btn.pack(side="left", padx=(6, 0))
        copy = ttk.Menubutton(actions, text="Copy evidence")
        menu = tk.Menu(copy, tearoff=False)
        menu.add_command(label="This computer", command=lambda: self._copy("local"))
        menu.add_command(label="Remote computer", command=lambda: self._copy("remote"))
        copy.config(menu=menu)
        copy.pack(side="left", padx=(6, 0))
        self.copy_menu = menu
        bar = ttk.Frame(self, padding=(10, 6, 10, 0))
        bar.pack(fill="x")
        self.bar = bar
        self.bar_left = ttk.Frame(bar)
        self.bar_right = ttk.Frame(bar)
        self.bar_left.grid(row=0, column=0, sticky="w")
        bar.columnconfigure(0, weight=1)
        ttk.Label(self.bar_left, text="Show:").pack(side="left")
        self._mode_buttons = {}
        for value, text in MODES:
            btn = ttk.Radiobutton(self.bar_left, text=text, value=value, variable=self.mode, style="Toolbutton",
                                  command=self._apply_mode)
            btn.pack(side="left", padx=(4, 0))
            self._mode_buttons[value] = btn
        self.picker = ttk.Combobox(self.bar_left, state="readonly", width=24, values=[])
        self.picker.bind("<<ComboboxSelected>>", self._on_pick)
        self.hide_box = ttk.Checkbutton(self.bar_right, text="Hide values that are not available",
                                        variable=self.hide_na, command=self._rerender)
        self.hide_box.pack(side="left", padx=(0, 14))
        self.share_box = ttk.Checkbutton(self.bar_right, text="Share my machine details with the other side",
                                         variable=self.share, command=lambda: self.controller.set_share(self.share.get()))
        self.share_box.pack(side="left")
        Tooltip(self.share_box, lambda: "When off, the other side is told you are not sharing and sees no values "
                                        "from this computer. Nothing else is sent in its place.")
        bar.bind("<Configure>", self._layout_bar)
        info = ttk.Frame(self, padding=(10, 4, 10, 0))
        info.pack(fill="x")
        self.local_fresh = ttk.Label(info, text="")
        self.local_fresh.pack(side="left")
        self.rec_label = ttk.Label(info, text="", foreground="#374151")
        self.rec_label.pack(side="left")
        self.open_btn = ttk.Button(info, text="Open folder", command=self._open_recording_folder)
        self.same_label = ttk.Label(self, text="", foreground="#374151", justify="left", font=self.fonts["small"])
        self.same_label.bind("<Configure>", lambda e: self.same_label.config(wraplength=max(300, e.width - 20)))

    def _layout_bar(self, event=None):
        """Options sit on the right of the Show row; when the window is too narrow they drop to
        their own row instead of being clipped."""
        width = self.bar.winfo_width()
        same_row = self.bar_left.winfo_reqwidth() + self.bar_right.winfo_reqwidth() + 40 <= width
        want = (0, 1, "e") if same_row else (1, 0, "w")
        if getattr(self, "_bar_pos", None) != want:
            self._bar_pos = want
            self.bar_right.grid(row=want[0], column=want[1], sticky=want[2], pady=(0 if same_row else 4, 0))

    def _build_strip(self):
        """Encapsulation model as ONE explanatory line (a teaching model, not telemetry).
        It is not a second row of tabs: the tabs below are the only navigation."""
        self.strip_labels = {}
        ttk.Label(self, text="Each layer wraps the data from the layer above:  " + "  \u2192  ".join(nv.ENCAPSULATION) +
                             ".  (A teaching model; every value below is measured on the computer named in its panel.)",
                  foreground="#4b5563", padding=(10, 4, 10, 0), font=self.fonts["small"],
                  wraplength=900, justify="left")
        self._strip_note = self.winfo_children()[-1]
        self._strip_note.pack(fill="x")
        self._strip_note.bind("<Configure>", lambda e: self._strip_note.config(wraplength=max(300, e.width - 20)))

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
        self._build_graphs()
        self._legacy_widgets()

    def _build_graphs(self):
        tab = ttk.Frame(self.tabs, padding=4)
        self.tabs.add(tab, text="  Graphs  ")
        ttk.Label(tab, text="Live graphs of values already shown on the other tabs (last %d minutes). Solid line: this "
                            "computer. Dashed line: remote computer. A line stops where a value is not available; "
                            "nothing is drawn as 0. With several Viewers, the first connection is graphed."
                            % (trends.WINDOW_SECONDS // 60), foreground="#4b5563", wraplength=1000, justify="left",
                  font=self.fonts["small"]).pack(fill="x", padx=6, pady=(2, 6))
        grid = ttk.Frame(tab)
        grid.pack(fill="both", expand=True)
        self.charts = {}
        for i, (cid, title, unit, _extract) in enumerate(trends.CHARTS):
            chart = TrendChart(grid, self.fonts, title, unit)
            chart.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=4)
            self.charts[cid] = chart
        for n in (0, 1):
            grid.columnconfigure(n, weight=1, uniform="graphs")
            grid.rowconfigure(n, weight=1, uniform="graphs")

    def show_trends(self, store, now):
        """Redraw the Graphs tab from the controller's history (follows the Show option)."""
        self._trend_last = (store, now)
        mode = self.mode.get()
        for cid, chart in self.charts.items():
            chart.set_series(store.series("local", None, cid, now), store.series("remote", self._remote_id, cid, now),
                             mode in ("both", "local"), mode in ("both", "remote"))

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
        first = heading_width(self, transport_view.VIEWER_COLUMNS[0], 150)
        self.table.column("#0", width=first, minwidth=first, anchor="w")
        for column, width in zip(columns, (80, 80, 110, 80, 85, 105, 85, 115)):
            self.table.heading(column, text=column)
            w = heading_width(self, column, width)
            self.table.column(column, width=w, minwidth=w, anchor="e")
        self.table.pack(fill="x")
        add_xscrollbar(self.table, top)
        self.note = ttk.Label(top, text="", wraplength=900, justify="left")
        self.note.pack(anchor="w", pady=(4, 0))
        bottom = ttk.LabelFrame(extra, text="What TCP is doing for this program", padding=6)
        bottom.pack(fill="x", padx=4, pady=(6, 0))
        self.explain = ttk.Treeview(bottom, columns=("what", "evidence"), height=7)
        self.explain.heading("#0", text="TCP feature")
        self.explain.heading("what", text="What it does")
        self.explain.heading("evidence", text="Live evidence")
        tcp_feature = heading_width(self, "TCP feature", 160)
        tcp_what = heading_width(self, "What it does", 240)
        tcp_evidence = heading_width(self, "Live evidence", 420)
        self.explain.column("#0", width=tcp_feature, minwidth=tcp_feature, anchor="w")
        self.explain.column("what", width=tcp_what, minwidth=tcp_what, anchor="w")
        self.explain.column(
            "evidence", width=tcp_evidence, minwidth=tcp_evidence, anchor="w"
        )
        self.explain.pack(fill="x")
        add_xscrollbar(self.explain, bottom)
        self.update_stats({"viewers": []})

    # ---- behaviour
    def close(self):
        controller = self.controller
        controller.stop_recording()
        self.destroy()
        controller.view_closed()

    # ---- recording (both computers -> CSV files; see recorder.py)
    def _toggle_recording(self):
        if self.controller.recording:
            self.controller.stop_recording()
        else:
            try:
                self.controller.start_recording()
            except OSError as exc:
                self.rec_label.config(text="Recording could not start: %s" % exc)
                return
        self._refresh_recording()

    def _refresh_recording(self):
        rec = self.controller.recorder
        if rec is None:
            self.record_btn.config(text="Start recording")
            self.rec_label.config(text="")
            self.open_btn.pack_forget()
            return
        if rec.active:
            self.record_btn.config(text="Stop recording")
            self.rec_label.config(text="Recording to %s  -  %s rows written" % (rec.path, format(sum(rec.rows.values()), ",")))
        else:
            self.record_btn.config(text="Start recording")
            if rec.last_error:
                self.rec_label.config(text="Recording stopped: %s (files so far are in %s)" % (rec.last_error, rec.path))
            else:
                self.rec_label.config(text="Saved to %s  -  %s rows" % (rec.path, format(sum(rec.rows.values()), ",")))
        self.open_btn.pack(side="left", padx=(8, 0))

    def _open_recording_folder(self):
        rec = self.controller.recorder
        if rec is None or not rec.path:
            return
        try:
            if hasattr(os, "startfile"):
                os.startfile(rec.path)
            else:
                subprocess.Popen(["xdg-open", rec.path])
        except Exception as exc:
            self.rec_label.config(text="Could not open the folder: %s" % exc)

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
        if self._trend_last is not None:
            self.show_trends(*self._trend_last)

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
        self._refresh_recording()
        self._local = data
        self._local_last = (data, freshness)
        meta = data["meta"]
        self.heading.config(text="Network Stack Dashboard - %s: %s" % ("Host" if self.role == "host" else "Viewer",
                                                                      meta.get("computer", "?")))
        self.sub.config(text="Platform: %s    %s    Collector: %s" % (
            meta.get("platform", "?"), nv.connection_path(data),
            "running" if meta.get("collector_running") else "starting"))
        self._show_same_computer(nv.same_computer_note(data))
        who = "This computer (%s)" % ("Host" if self.role == "host" else "Viewer")
        for key in nv.LAYER_ORDER:
            layer = data["layers"].get(key)
            panel = self.panels[key]["local"]
            if layer is None:
                panel.show_message(who, "No data")
            else:
                panel.show_layer("%s: %s" % (who, meta.get("computer", "?")), layer, key,
                                 status=("circle", FRESH_COLORS["local"], "Live - measured here"))

    def _show_same_computer(self, note):
        if note and self.same_label.cget("text") != note:
            self.same_label.config(text=note)
        if note and not self.same_label.winfo_manager():
            self.same_label.pack(fill="x", padx=10, pady=(2, 0), before=self._strip_note)
        elif not note and self.same_label.winfo_manager():
            self.same_label.pack_forget()
            self.same_label.config(text="")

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
