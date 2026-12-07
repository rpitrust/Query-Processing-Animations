"""
Shared building blocks for the query-processing animations (Tkinter).

Each animation subclasses AnimationApp and provides:
    build_params(parent)   add its spinboxes with self.add_spin(...)
    build_counters(parent) build the cost counter bar at the bottom
    generate_data()        make random data from self.params
    reset_scene()          draw the initial picture and zero the counters
    algorithm()            generator: does one small step per next() and
                           yields the delay (ms at speed x1) before the next
    done_message()         status text shown when the algorithm finishes
"""

import math
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

TEXT = "#212121"
CELL = "white"
READ_OUTLINE = "#d32f2f"
CMP = "#fff176"        # items being compared
MATCH = "#66bb6a"      # chosen / matching items
COUNTER_BG = "#263238"

FRAME_MS = 25          # one frame of a block moving between disk and memory
MOVE_FRAMES = 14
DEFAULT_TEXT_FONT = ("Helvetica", 12)
STEP_END = "step-end"  # algorithm() yields this after each presentable step


def _flatten(args):
    out = []
    for a in args:
        if isinstance(a, (list, tuple)):
            out.extend(a)
        else:
            out.append(a)
    return out


def scale_font(font, s):
    """Scale a (family, size, *style) font tuple; negative sizes are pixels."""
    size = font[1]
    new = round(size * s) or (1 if size > 0 else -1)
    return (font[0], new) + tuple(font[2:])


class ScaledCanvas(tk.Canvas):
    """A canvas that is drawn in fixed logical coordinates but shown at any size.

    Animations draw in a logical frame of logical_w x logical_h. The canvas
    scales that frame to fit its current size (keeping the aspect ratio and
    centring it). Coordinates passed to create_*, coords() and the fonts and
    line widths of items are all logical; coords() also returns logical values.
    Items created while the canvas is enlarged are scaled the same way.
    """

    def __init__(self, master, logical_w, logical_h, **kw):
        super().__init__(master, width=logical_w, height=logical_h, **kw)
        self.lw, self.lh = logical_w, logical_h
        self.zoom = 1.0
        self.ox = self.oy = 0.0
        self._fonts = {}     # item -> logical font
        self._widths = {}    # item -> logical line width / text wrap width
        self._windows = {}   # item -> (logical w, logical h, widget, logical font)
        self.bind("<Configure>", self._on_resize)

    # -- logical <-> screen
    def _pts(self, values):
        out = []
        for i, v in enumerate(values):
            out.append(v * self.zoom + (self.ox if i % 2 == 0 else self.oy))
        return out

    def _sized(self, kind, args, kw):
        kw = dict(kw)
        if kind == "text":
            kw["font"] = kw.get("font", DEFAULT_TEXT_FONT)
        if "font" in kw:
            font = kw["font"]
            kw["font"] = scale_font(font, self.zoom)
        width = kw.get("width", 1 if kind in ("rectangle", "line", "oval",
                                              "polygon") else None)
        if width is not None:
            kw["width"] = width * self.zoom
        item = getattr(super(), f"create_{kind}")(*self._pts(_flatten(args)), **kw)
        if "font" in kw:
            self._fonts[item] = font
        if width is not None:
            self._widths[item] = width
        return item

    def create_rectangle(self, *args, **kw):
        return self._sized("rectangle", args, kw)

    def create_line(self, *args, **kw):
        return self._sized("line", args, kw)

    def create_oval(self, *args, **kw):
        return self._sized("oval", args, kw)

    def create_polygon(self, *args, **kw):
        return self._sized("polygon", args, kw)

    def create_text(self, *args, **kw):
        return self._sized("text", args, kw)

    def create_window(self, *args, **kw):
        kw = dict(kw)
        lw, lh = kw.get("width"), kw.get("height")
        widget = kw.get("window")
        font = None
        if widget is not None:
            try:
                actual = tkfont.Font(font=widget.cget("font")).actual()
                font = (actual["family"], actual["size"])
            except tk.TclError:
                font = None
        if lw is not None:
            kw["width"] = lw * self.zoom
        if lh is not None:
            kw["height"] = lh * self.zoom
        if font is not None:
            widget.configure(font=scale_font(font, self.zoom))
        item = super().create_window(*self._pts(_flatten(args)), **kw)
        self._windows[item] = (lw, lh, widget, font)
        return item

    def coords(self, item, *args):
        if args:
            return super().coords(item, *self._pts(_flatten(args)))
        vals = super().coords(item)
        return [(v - (self.ox if i % 2 == 0 else self.oy)) / self.zoom
                for i, v in enumerate(vals)]

    def itemconfigure(self, item, cnf=None, **kw):
        if not kw:
            return super().itemconfigure(item, cnf)
        if "font" not in kw and "width" not in kw:
            return super().itemconfigure(item, cnf, **kw)
        kw = dict(kw)
        ids = (item,) if isinstance(item, int) else self.find_withtag(item)
        if "font" in kw:
            for i in ids:
                self._fonts[i] = kw["font"]
            kw["font"] = scale_font(kw["font"], self.zoom)
        if "width" in kw:
            for i in ids:
                if i not in self._windows:
                    self._widths[i] = kw["width"]
            kw["width"] = kw["width"] * self.zoom
        return super().itemconfigure(item, cnf, **kw)

    itemconfig = itemconfigure

    def delete(self, *args):
        # Entries for other deleted items are pruned lazily in set_view().
        if "all" in args:
            self._fonts.clear()
            self._widths.clear()
            self._windows.clear()
        super().delete(*args)

    # -- rescaling
    def _on_resize(self, event):
        zoom = min(event.width / self.lw, event.height / self.lh)
        ox = (event.width - self.lw * zoom) / 2
        oy = (event.height - self.lh * zoom) / 2
        self.set_view(zoom, ox, oy)

    def set_view(self, zoom, ox, oy):
        if abs(zoom - self.zoom) < 1e-4 and abs(ox - self.ox) < 0.5 \
                and abs(oy - self.oy) < 0.5:
            return
        if abs(zoom - self.zoom) < 1e-4:      # only re-centred: just move
            super().move("all", ox - self.ox, oy - self.oy)
            self.ox, self.oy = ox, oy
            return
        r = zoom / self.zoom
        super().scale("all", self.ox, self.oy, r, r)
        super().move("all", ox - self.ox, oy - self.oy)
        self.zoom, self.ox, self.oy = zoom, ox, oy
        alive = set(super().find_all())
        for table in (self._fonts, self._widths, self._windows):
            for item in [i for i in table if i not in alive]:
                del table[item]
        for item, font in list(self._fonts.items()):
            super().itemconfigure(item, font=scale_font(font, zoom))
        for item, width in list(self._widths.items()):
            super().itemconfigure(item, width=width * zoom)
        for item, (lw, lh, widget, font) in list(self._windows.items()):
            opts = {}
            if lw is not None:
                opts["width"] = lw * zoom
            if lh is not None:
                opts["height"] = lh * zoom
            if opts:
                super().itemconfigure(item, **opts)
            if font is not None:
                widget.configure(font=scale_font(font, zoom))


def fit_grid(n, region, ratio, gap, max_w=None):
    """Lay out n boxes of shape w x (w*ratio) in region, as large as possible."""
    x0, y0, x1, y1 = region
    best = None
    for cols in range(1, max(n, 1) + 1):
        rows = math.ceil(n / cols)
        w = min((x1 - x0 - gap * (cols - 1)) / cols,
                (y1 - y0 - gap * (rows - 1)) / rows / ratio)
        if max_w:
            w = min(w, max_w)
        if best is None or w > best[0]:
            best = (w, cols)
    w, cols = best
    h = w * ratio
    total_w = cols * w + gap * (cols - 1)
    ox = x0 + (x1 - x0 - total_w) / 2
    boxes = []
    for i in range(n):
        r, c = divmod(i, cols)
        x, y = ox + c * (w + gap), y0 + r * (h + gap)
        boxes.append((x, y, x + w, y + h))
    return boxes


def page_ratio(tuples_per_block):
    """Height/width of a drawn block holding the given number of tuples."""
    return 0.34 + 0.3 * tuples_per_block


def layout_runs(region, lengths, ratio, label_w=44, gap=4, run_gap=8, max_w=70):
    """Place runs (each a list of blocks) in region; a run starts on a new row.

    Runs may be spread over up to 4 side-by-side panels. Returns
    (list of box lists, list of (x, y, h) for each run label).
    """
    x0, y0, x1, y1 = region
    n = len(lengths)
    best = None
    for panels in range(1, min(n, 4) + 1):
        per = math.ceil(n / panels)
        groups = [lengths[i:i + per] for i in range(0, n, per)]
        pw = (x1 - x0 - 14 * (panels - 1)) / panels
        for cols in range(1, max(lengths) + 1):
            w = min(max_w, (pw - label_w - gap * (cols - 1)) / cols)
            for g in groups:
                rows = sum(math.ceil(L / cols) for L in g)
                avail = y1 - y0 - run_gap * (len(g) - 1) - gap * (rows - len(g))
                w = min(w, avail / rows / ratio)
            if best is None or w > best[0] + 1e-6:
                best = (w, panels, cols, per, pw)
    w, panels, cols, per, pw = best
    w = max(w, 3)
    h = w * ratio
    all_boxes, labels = [], []
    for p in range(panels):
        px, y = x0 + p * (pw + 14), y0
        for L in lengths[p * per:(p + 1) * per]:
            boxes = []
            for i in range(L):
                r, c = divmod(i, cols)
                bx, by = px + label_w + c * (w + gap), y + r * (h + gap)
                boxes.append((bx, by, bx + w, by + h))
            all_boxes.append(boxes)
            labels.append((px, y, h))
            rows = math.ceil(L / cols)
            y += rows * h + (rows - 1) * gap + run_gap
    return all_boxes, labels


class AnimationApp:
    TITLE = "Query processing animation"
    HAS_STEPS = False      # True: algorithm() yields STEP_END and a Step button shows
    CANVAS_W, CANVAS_H = 1200, 600

    def __init__(self, root):
        self.root = root
        root.title(self.TITLE)
        self.running = False
        self.paused = False
        self.step_mode = False
        self.gen = None
        self.job = None
        self.params = None
        self._specs = []
        self.spinboxes = []
        self._bar_fonts = []      # (widget, logical font) scaled with the window
        self._bar_zoom = 1.0

        top = ttk.Frame(root, padding=(8, 6))
        top.pack(fill="x")
        self.build_params(top)
        self.newdata_btn = ttk.Button(top, text="New data", command=self.new_data)
        self.newdata_btn.pack(side="left", padx=(10, 0))

        self._build_run_bar()
        self.canvas = ScaledCanvas(root, self.CANVAS_W, self.CANVAS_H, bg="white",
                                   highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.counter_bar = tk.Frame(root, bg=COUNTER_BG, padx=12, pady=8)
        self.counter_bar.pack(fill="x", side="bottom")
        self.build_counters(self.counter_bar)

        self.new_data()

        # Window size: the picture always scales to fit the window; these make
        # the window itself larger or smaller.
        root.update_idletasks()
        self._base_size = (root.winfo_reqwidth(), root.winfo_reqheight())
        root.bind("<Configure>", self._on_root_resize, add="+")
        for mod in ("Command", "Control"):
            for key, factor in (("equal", 1.15), ("plus", 1.15), ("minus", 1 / 1.15),
                                ("0", None)):
                try:
                    root.bind(f"<{mod}-{key}>",
                              lambda e, f=factor: self.resize_window(f))
                except tk.TclError:
                    pass

    # ------------------------------------------------------------- hooks
    def build_params(self, parent):
        pass

    def build_counters(self, parent):
        pass

    def generate_data(self):
        pass

    def reset_scene(self):
        pass

    def algorithm(self):
        yield 0

    def done_message(self):
        return "Done"

    # ---------------------------------------------------------- widgets
    def add_spin(self, parent, label, default, lo, hi):
        var = tk.IntVar(value=default)
        ttk.Label(parent, text=label).pack(side="left", padx=(6, 2))
        sb = ttk.Spinbox(parent, from_=lo, to=hi, textvariable=var, width=4,
                         command=self.on_params_changed)
        sb.bind("<Return>", lambda e: self.on_params_changed())
        sb.bind("<FocusOut>", lambda e: self.on_params_changed())
        sb.pack(side="left")
        self.spinboxes.append(sb)
        self._specs.append((var, lo, hi, default))
        return var

    def counter_label(self, parent, big=True, color="white", side="left"):
        font = ("Helvetica", 18, "bold") if big else ("Helvetica", 13)
        lbl = tk.Label(parent, font=scale_font(font, self._bar_zoom), fg=color,
                       bg=COUNTER_BG, justify="right" if side == "right" else "left")
        lbl.pack(side=side, padx=(0, 28) if side == "left" else 0)
        self._bar_fonts.append((lbl, font))
        return lbl

    # ------------------------------------------------------------- size
    def resize_window(self, factor):
        """Grow or shrink the window by factor (None: back to the normal size)."""
        root = self.root
        if factor is None:
            w, h = self._base_size
        else:
            w = min(int(root.winfo_width() * factor), root.winfo_screenwidth())
            h = min(int(root.winfo_height() * factor), root.winfo_screenheight())
            w, h = max(w, 400), max(h, 300)
        root.geometry(f"{w}x{h}")

    def _on_root_resize(self, event):
        """Scale the fonts of the bottom counter bar and status line with the window."""
        if event.widget is not self.root:
            return
        bw, bh = self._base_size
        zoom = max(0.6, min(event.width / bw, event.height / bh))
        if abs(zoom - self._bar_zoom) < 0.02:
            return
        self._bar_zoom = zoom
        for widget, font in self._bar_fonts:
            widget.configure(font=scale_font(font, zoom))

    def _build_run_bar(self):
        bar = ttk.Frame(self.root, padding=(8, 0, 8, 6))
        bar.pack(fill="x")
        ttk.Button(bar, text="▶ Start", command=self.start).pack(side="left")
        self.pause_btn = ttk.Button(bar, text="⏸ Pause", command=self.toggle_pause,
                                    state="disabled")
        self.pause_btn.pack(side="left", padx=4)
        ttk.Button(bar, text="■ Stop", command=self.stop).pack(side="left")
        if self.HAS_STEPS:
            ttk.Button(bar, text="⏭ Step", command=self.step).pack(side="left", padx=4)

        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=10)
        ttk.Label(bar, text="Speed").pack(side="left")
        ttk.Button(bar, text="« Slower", width=8,
                   command=lambda: self.nudge_speed(-1)).pack(side="left", padx=4)
        # log2 of the speed factor: -2 -> x0.25 ... 6 -> x64
        self.speed_var = tk.DoubleVar(value=0.0)
        ttk.Scale(bar, from_=-2, to=6, variable=self.speed_var, length=220,
                  command=lambda v: self._show_speed()).pack(side="left")
        ttk.Button(bar, text="Faster »", width=8,
                   command=lambda: self.nudge_speed(1)).pack(side="left", padx=4)
        self.speed_lbl = ttk.Label(bar, width=7)
        self.speed_lbl.pack(side="left")
        self._show_speed()
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=10)
        ttk.Button(bar, text="Size −", width=6,
                   command=lambda: self.resize_window(1 / 1.15)).pack(side="left")
        ttk.Button(bar, text="Size +", width=6,
                   command=lambda: self.resize_window(1.15)).pack(side="left", padx=4)
        self.status_lbl = ttk.Label(bar, text="", foreground="#333")
        self.status_lbl.pack(side="left", padx=12)
        self._bar_fonts.append((self.status_lbl, ("Helvetica", 13)))
        self.status_lbl.configure(font=("Helvetica", 13))

    # ------------------------------------------------------------ speed
    @property
    def speed(self):
        return round(2 ** self.speed_var.get(), 2)

    def _show_speed(self):
        s = self.speed
        self.speed_lbl.config(text=f"x{s:g}" if s >= 1 else f"x{s:.2f}")

    def nudge_speed(self, step):
        self.speed_var.set(max(-2, min(6, round(self.speed_var.get()) + step)))
        self._show_speed()

    def set_status(self, text):
        self.status_lbl.config(text=text)

    # ----------------------------------------------------------- params
    def read_params(self):
        values = []
        for var, lo, hi, default in self._specs:
            try:
                v = int(var.get())
            except (tk.TclError, ValueError):
                v = default
            v = max(lo, min(hi, v))
            var.set(v)
            values.append(v)
        return tuple(values)

    def on_params_changed(self):
        if not self.running and self.read_params() != self.params:
            self.new_data()

    def new_data(self):
        if self.running:
            return
        self.params = self.read_params()
        self.generate_data()
        self.reset_scene()
        self.set_status("Ready — press Start")

    # ---------------------------------------------------------- drawing
    def draw_page(self, box, label, keys, fill, tag, text_color=TEXT):
        """Draw a disk block: a header label and one cell per tuple key."""
        c = self.canvas
        x0, y0, x1, y1 = box
        w = x1 - x0
        hh = w * 0.28
        ch = (y1 - y0 - hh - w * 0.06) / max(len(keys), 1)
        rect = c.create_rectangle(box, fill=fill, outline="#555", tags=tag)
        if hh >= 9:
            c.create_text((x0 + x1) / 2, y0 + hh / 2, text=label, tags=tag,
                          font=("Helvetica", -int(min(hh * 0.7, 16)), "bold"),
                          fill=TEXT)
        cells, texts = [], []
        for k, key in enumerate(keys):
            cy = y0 + hh + k * ch
            cells.append(c.create_rectangle(x0 + w * 0.1, cy + 1, x1 - w * 0.1,
                                            cy + ch - 1, fill=CELL, outline="#999",
                                            tags=tag))
            texts.append(c.create_text((x0 + x1) / 2, cy + ch / 2, text=str(key),
                                       tags=tag, fill=text_color,
                                       font=("Menlo", -int(min(ch * 0.65, 15))))
                         if ch >= 9 else None)
        return {"rect": rect, "cells": cells, "texts": texts, "box": box}

    def move_ghost(self, src, dst, fill, frames=MOVE_FRAMES, ms=FRAME_MS):
        """Generator: slide a coloured box from src to dst (a block transfer)."""
        c = self.canvas
        ghost = c.create_rectangle(src, fill=fill, outline=READ_OUTLINE, width=2)
        for f in range(1, frames + 1):
            t = f / frames
            t = t * t * (3 - 2 * t)  # ease in/out
            c.coords(ghost, *[a + (b - a) * t for a, b in zip(src, dst)])
            yield ms
        c.delete(ghost)

    # ------------------------------------------------------ run control
    def set_inputs_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for sb in self.spinboxes:
            sb.config(state=state)
        self.newdata_btn.config(state=state)

    def start(self, step=False):
        self.cancel_job()
        self.running = False
        if self.read_params() != self.params:
            self.new_data()
        self.reset_scene()
        self.gen = self.algorithm()
        self.running = True
        self.paused = False
        self.step_mode = step
        self.pause_btn.config(text="⏸ Pause", state="normal")
        self.set_inputs_enabled(False)
        self.tick()

    def toggle_pause(self):
        if not self.running:
            return
        self.paused = not self.paused
        self.pause_btn.config(text="▶ Resume" if self.paused else "⏸ Pause")
        if self.paused:
            self.cancel_job()
            self.set_status("Paused")
        else:
            self.step_mode = False      # Resume plays continuously again
            self.tick()

    def step(self):
        """Run until the end of the next step, then pause."""
        if not self.running:
            self.start(step=True)
        elif self.paused:
            self.step_mode = True
            self.paused = False
            self.pause_btn.config(text="⏸ Pause")
            self.tick()
        else:
            self.step_mode = True       # pause when the current step ends

    def stop(self):
        if not self.running:
            return
        self.cancel_job()
        self.running = False
        self.step_mode = False
        self.gen = None
        self.pause_btn.config(text="⏸ Pause", state="disabled")
        self.set_inputs_enabled(True)
        self.set_status("Stopped — press Start to run again")

    def finish(self):
        self.running = False
        self.step_mode = False
        self.gen = None
        self.pause_btn.config(text="⏸ Pause", state="disabled")
        self.set_inputs_enabled(True)
        self.set_status(self.done_message())

    def cancel_job(self):
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None

    def tick(self):
        """Advance the animation; batch several steps per frame at high speeds."""
        self.job = None
        if not self.running or self.paused:
            return
        budget = 0.0
        for _ in range(5000):
            try:
                delay = next(self.gen)
            except StopIteration:
                self.finish()
                return
            if delay == STEP_END:
                if self.step_mode:
                    self.paused = True
                    self.pause_btn.config(text="▶ Resume")
                    return
                continue
            budget += delay / self.speed
            if budget >= 10:
                break
        self.job = self.root.after(int(budget), self.tick)


def run_app(app_class):
    """Start an animation. Optional command-line argument: --scale 1.5"""
    scale = None
    args = sys.argv[1:]
    if "--scale" in args:
        try:
            scale = float(args[args.index("--scale") + 1])
        except (IndexError, ValueError):
            print("usage: --scale <factor>, for example --scale 1.5")
    root = tk.Tk()
    app = app_class(root)
    if scale and scale > 0:
        w, h = app._base_size
        root.geometry(f"{min(int(w * scale), root.winfo_screenwidth())}x"
                      f"{min(int(h * scale), root.winfo_screenheight())}")
    root.mainloop()
