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
import tkinter as tk
from tkinter import ttk

TEXT = "#212121"
CELL = "white"
READ_OUTLINE = "#d32f2f"
CMP = "#fff176"        # items being compared
MATCH = "#66bb6a"      # chosen / matching items
COUNTER_BG = "#263238"

FRAME_MS = 25          # one frame of a block moving between disk and memory
MOVE_FRAMES = 14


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
    CANVAS_W, CANVAS_H = 1200, 600

    def __init__(self, root):
        self.root = root
        root.title(self.TITLE)
        self.running = False
        self.paused = False
        self.gen = None
        self.job = None
        self.params = None
        self._specs = []
        self.spinboxes = []

        top = ttk.Frame(root, padding=(8, 6))
        top.pack(fill="x")
        self.build_params(top)
        self.newdata_btn = ttk.Button(top, text="New data", command=self.new_data)
        self.newdata_btn.pack(side="left", padx=(10, 0))

        self._build_run_bar()
        self.canvas = tk.Canvas(root, width=self.CANVAS_W, height=self.CANVAS_H,
                                bg="white", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.counter_bar = tk.Frame(root, bg=COUNTER_BG, padx=12, pady=8)
        self.counter_bar.pack(fill="x", side="bottom")
        self.build_counters(self.counter_bar)

        self.new_data()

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
        lbl = tk.Label(parent, font=font, fg=color, bg=COUNTER_BG,
                       justify="right" if side == "right" else "left")
        lbl.pack(side=side, padx=(0, 28) if side == "left" else 0)
        return lbl

    def _build_run_bar(self):
        bar = ttk.Frame(self.root, padding=(8, 0, 8, 6))
        bar.pack(fill="x")
        ttk.Button(bar, text="▶ Start", command=self.start).pack(side="left")
        self.pause_btn = ttk.Button(bar, text="⏸ Pause", command=self.toggle_pause,
                                    state="disabled")
        self.pause_btn.pack(side="left", padx=4)
        ttk.Button(bar, text="■ Stop", command=self.stop).pack(side="left")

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
        self.status_lbl = ttk.Label(bar, text="", foreground="#333")
        self.status_lbl.pack(side="left", padx=12)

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

    def start(self):
        self.cancel_job()
        self.running = False
        if self.read_params() != self.params:
            self.new_data()
        self.reset_scene()
        self.gen = self.algorithm()
        self.running = True
        self.paused = False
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
            self.tick()

    def stop(self):
        if not self.running:
            return
        self.cancel_job()
        self.running = False
        self.gen = None
        self.pause_btn.config(text="⏸ Pause", state="disabled")
        self.set_inputs_enabled(True)
        self.set_status("Stopped — press Start to run again")

    def finish(self):
        self.running = False
        self.gen = None
        self.pause_btn.config(state="disabled")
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
            budget += delay / self.speed
            if budget >= 10:
                break
        self.job = self.root.after(int(budget), self.tick)
