#!/usr/bin/env python3
"""
Animated external (multi-pass) merge sort of a relation R.

Pass 1 (run generation, memory M1):
    read M1 blocks of R at a time, sort them in memory, write them back to disk
    as one sorted run  ->  ceil(B / M1) runs.

Pass 2, 3, ... (merging, memory M2):
    merge up to M2 runs at a time, holding one block of each run in memory.
    The smallest head tuple goes to the output buffer; when the buffer is full it is
    written to disk as part of a new (longer) run. When a run's block is used up,
    its next block is read. If one merge produces the whole relation, the pass is
    the last one and its result goes to the output instead of back to disk.

The output buffer is kept separate from M (like the join animation), and the final
sorted output is not counted as a disk write.

Block I/O cost (p = number of merge passes):
    B(R) * (2 * (1 + p) - 1)        e.g. two passes: 3 * B(R)
    and just B(R) when the relation fits in memory in pass 1.

Run:  python3 external_sort.py
"""

import math
import random
import tkinter as tk

from anim_common import (AnimationApp, fit_grid, layout_runs, page_ratio, TEXT, CELL, CMP, MATCH,
                         READ_OUTLINE)

IN_FILL = "#cfe2ff"            # unsorted input relation
FINAL_FILL = "#a5d6a7"         # final sorted output
USED_FILL, USED_TEXT = "#eeeeee", "#bdbdbd"   # disk block already read
RUN_COLORS = ["#ffe0b2", "#c8e6c9", "#f8bbd0", "#d1c4e9", "#b2ebf2", "#fff9c4",
              "#ffccbc", "#dcedc8"]

# Layout regions (x0, y0, x1, y1)
LEFT = (20, 60, 390, 590)
RIGHT = (810, 60, 1180, 590)
MEM = (420, 60, 780, 390)
OUTBUF = (420, 450, 780, 590)

# Base delays in milliseconds at speed x1
AFTER_IO_MS = 120
SORT_MS = 600
CMP_MS = 220
PICK_MS = 220
TUPLE_FRAMES = 8


class ExternalSortApp(AnimationApp):
    TITLE = "External merge sort — cost animation"

    # ------------------------------------------------------------------ UI
    def build_params(self, bar):
        self.b_var = self.add_spin(bar, "B(R) blocks", 12, 1, 48)
        self.tpp_var = self.add_spin(bar, "Tuples/block", 3, 1, 6)
        self.m1_var = self.add_spin(bar, "Memory pass 1 (M1)", 3, 1, 20)
        self.m2_var = self.add_spin(bar, "Memory merge passes (M2)", 2, 2, 20)
        self.key_var = self.add_spin(bar, "Key range", 99, 1, 999)

    def build_counters(self, box):
        self.cnt_read = self.counter_label(box, color="#90caf9")
        self.cnt_write = self.counter_label(box, color="#ffcc80")
        self.cnt_tot = self.counter_label(box)
        self.cnt_extra = self.counter_label(box, big=False, color="#cfd8dc")
        self.cnt_formula = self.counter_label(box, big=False, color="#a5d6a7",
                                              side="right")

    def generate_data(self):
        b, tpp, _, _, keys = self.params
        self.R = [[random.randint(1, keys) for _ in range(tpp)] for _ in range(b)]

    # ---------------------------------------------------------------- cost
    def plan(self):
        """Number of runs after pass 1, and number of merge passes."""
        b, _, m1, m2, _ = self.params
        runs = math.ceil(b / m1)
        merges, r = 0, runs
        while r > 1:
            r = math.ceil(r / m2)
            merges += 1
        return runs, merges

    def expected(self):
        b = self.params[0]
        runs, p = self.plan()
        reads, writes = b * (p + 1), b * p
        return reads, writes, reads + writes

    def update_counters(self):
        b, _, m1, m2, _ = self.params
        runs, p = self.plan()
        _, _, total = self.expected()
        self.cnt_read.config(text=f"Blocks read: {self.reads}")
        self.cnt_write.config(text=f"Blocks written: {self.writes}")
        self.cnt_tot.config(text=f"Total I/O: {self.reads + self.writes}")
        self.cnt_extra.config(
            text=f"Pass {self.pass_no} of {1 + p}   {self.pass_info}\n"
                 f"In memory now: {len(self.mem)} blocks")
        if runs == 1:
            formula = (f"R fits in memory: one pass, read B(R) = {b}\n"
                       f"Expected I/O = {total}  (output not written to disk)")
        else:
            formula = (f"Runs after pass 1: ⌈{b}/{m1}⌉ = {runs};  merge passes "
                       f"(merging {m2} runs at a time): {p}\n"
                       f"Expected I/O = B(R)·(2·{1 + p} − 1) = {b}·{2 * p + 1} = {total}"
                       f"  (final output not written)")
        self.cnt_formula.config(text=formula)

    # ------------------------------------------------------------- drawing
    def draw_pass_scene(self, left_title, left_runs, left_names, left_colors,
                        block_label, right_title, right_lengths, right_names,
                        right_colors, mem_slots, mem_title, use_outbuf, mem_note=""):
        c = self.canvas
        c.delete("all")
        tpp = self.params[1]
        ratio = page_ratio(tpp)

        for region, title in ((LEFT, left_title), (RIGHT, right_title)):
            x0, y0, x1, y1 = region
            c.create_rectangle(x0 - 8, y0 - 46, x1 + 8, y1 + 6, outline="#90a4ae",
                               fill="#fafafa")
            c.create_text((x0 + x1) / 2, y0 - 28, text=title, fill=TEXT, width=x1 - x0,
                          font=("Helvetica", 13, "bold"))

        def run_label(pos, name):
            x, y, h = pos
            if h >= 10:
                c.create_text(x + 40, y + min(h / 2, 14), text=name, anchor="e",
                              fill=TEXT, font=("Helvetica", -int(min(12, h * 0.35))))

        # Left: input of this pass (on disk)
        boxes, labels = layout_runs(LEFT, [len(r) for r in left_runs], ratio)
        self.left_pages = []
        for r, (run, bxs) in enumerate(zip(left_runs, boxes)):
            run_label(labels[r], left_names[r])
            self.left_pages.append([
                self.draw_page(bx, block_label(r, j), run[j], left_colors[r],
                               f"L{r}_{j}") for j, bx in enumerate(bxs)])

        # Right: what this pass writes (empty placeholders until written)
        boxes, labels = layout_runs(RIGHT, right_lengths, ratio)
        self.right_boxes = boxes
        self.right_colors = right_colors
        self.right_written = [0] * len(right_lengths)
        for r, bxs in enumerate(boxes):
            run_label(labels[r], right_names[r])
            for bx in bxs:
                c.create_rectangle(bx, outline="#b0bec5", dash=(3, 3))

        # Memory
        x0, y0, x1, y1 = MEM
        c.create_rectangle(x0 - 8, y0 - 46, x1 + 8, y1 + 6, outline="#546e7a",
                           width=2, fill="#f5f9ff")
        c.create_text((x0 + x1) / 2, y0 - 28, text=mem_title, fill=TEXT,
                      font=("Helvetica", 13, "bold"), width=x1 - x0)
        if mem_note:
            c.create_text((x0 + x1) / 2, y1 - 4, text=mem_note, fill="#546e7a",
                          font=("Helvetica", 11))
        self.slot_boxes = fit_grid(mem_slots, (x0, y0 + 4, x1, y1 - 20), ratio, 8,
                                   max_w=90)
        for b in self.slot_boxes:
            c.create_rectangle(b, outline="#1565c0", dash=(4, 3))
            if b[2] - b[0] > 30:
                c.create_text((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, text="empty",
                              fill="#9e9e9e", font=("Helvetica", 10))
        self.mem = {}

        # Output buffer (separate from M)
        ox0, oy0, ox1, oy1 = OUTBUF
        c.create_text((ox0 + ox1) / 2, oy0 - 18, fill=TEXT,
                      font=("Helvetica", 12, "bold"),
                      text="Output buffer  (separate, not counted in M)")
        self.outbuf = None
        if use_outbuf:
            w = min(self.slot_boxes[0][2] - self.slot_boxes[0][0], 90,
                    (oy1 - oy0) / ratio)
            bx0 = (ox0 + ox1 - w) / 2
            self.outbuf_box = (bx0, oy0, bx0 + w, oy0 + w * ratio)
            self.clear_outbuf()
        else:
            c.create_text((ox0 + ox1) / 2, oy0 + 30, fill="#757575", width=ox1 - ox0,
                          font=("Helvetica", 11), justify="center",
                          text="Not used in pass 1: each sorted group is written "
                               "straight from memory to disk.")
        self.update_counters()

    def scene_pass1(self):
        b, _, m1, _, _ = self.params
        runs, p = self.plan()
        final = runs == 1
        lengths = [min(m1, b - i * m1) for i in range(runs)]
        self.pass_no = 1
        self.pass_info = f"1 relation in → {runs} sorted run{'s' * (runs > 1)} out"
        self.draw_pass_scene(
            left_title=f"Disk: relation R  (B(R) = {b} blocks, unsorted)",
            left_runs=[self.R], left_names=["R"], left_colors=[IN_FILL],
            block_label=lambda r, j: f"R{j + 1}",
            right_title=("Output: sorted R  (not written to disk)" if final else
                         f"Disk: sorted runs written by pass 1"),
            right_lengths=lengths,
            right_names=["Out"] if final else [f"Run {k + 1}" for k in range(runs)],
            right_colors=([FINAL_FILL] if final else
                          [RUN_COLORS[k % len(RUN_COLORS)] for k in range(runs)]),
            mem_slots=m1, mem_title=f"Main memory — pass 1  (M1 = {m1} blocks)",
            use_outbuf=False)

    def reset_scene(self):
        self.reads = self.writes = 0
        self.mem = {}
        self.final_output = None
        self.scene_pass1()

    # -------------------------------------------------------------- helpers
    def set_used(self, page):
        self.canvas.itemconfig(page["rect"], fill=USED_FILL, outline="#999", width=1)
        for t in page["texts"]:
            if t is not None:
                self.canvas.itemconfig(t, fill=USED_TEXT)

    def clear_slot(self, slot):
        if slot in self.mem:
            self.canvas.delete(f"mem{slot}")
            del self.mem[slot]

    def read_into_slot(self, page, keys, slot, label, fill):
        """Animate reading a disk block into a memory slot (generator)."""
        self.canvas.itemconfig(page["rect"], outline=READ_OUTLINE, width=3)
        yield from self.move_ghost(page["box"], self.slot_boxes[slot], fill)
        self.mem[slot] = self.draw_page(self.slot_boxes[slot], label, keys, fill,
                                        f"mem{slot}")
        self.set_used(page)
        self.reads += 1
        self.update_counters()
        yield AFTER_IO_MS

    def write_block(self, src_box, run, keys, final):
        """Animate writing a block to the next free place of output run `run`."""
        k = self.right_written[run]
        dst = self.right_boxes[run][k]
        fill = self.right_colors[run]
        yield from self.move_ghost(src_box, dst, fill)
        self.draw_page(dst, str(k + 1), keys, fill, f"R{run}_{k}")
        self.right_written[run] += 1
        if not final:
            self.writes += 1
        self.update_counters()
        yield AFTER_IO_MS

    def clear_outbuf(self):
        self.canvas.delete("outbuf")
        self.outbuf = self.draw_page(self.outbuf_box, "out", [""] * self.params[1],
                                     "#eceff1", "outbuf")
        self.outbuf_fill = 0

    # ------------------------------------------------------------ algorithm
    def algorithm(self):
        b, tpp, m1, m2, _ = self.params
        nruns, p = self.plan()
        total_passes = 1 + p
        c = self.canvas

        # ---------------- Pass 1: sort groups of M1 blocks into runs
        self.scene_pass1()
        final = nruns == 1
        runs = []
        for r in range(nruns):
            first, last = r * m1, min(r * m1 + m1, b)
            self.set_status(f"Pass 1/{total_passes}: reading R{first + 1}–R{last} "
                            f"into memory")
            for slot, i in enumerate(range(first, last)):
                yield from self.read_into_slot(self.left_pages[0][i], self.R[i], slot,
                                               f"R{i + 1}", IN_FILL)
            self.set_status(f"Pass 1/{total_passes}: sorting "
                            f"{(last - first) * tpp} tuples in memory")
            for page in self.mem.values():
                for cell in page["cells"]:
                    c.itemconfig(cell, fill=CMP)
            yield SORT_MS
            keys = sorted(k for i in range(first, last) for k in self.R[i])
            blocks = [keys[s * tpp:(s + 1) * tpp] for s in range(last - first)]
            color = self.right_colors[r]
            for slot, blk in enumerate(blocks):
                self.clear_slot(slot)
                self.mem[slot] = self.draw_page(self.slot_boxes[slot], f"run{r + 1}",
                                                blk, color, f"mem{slot}")
            yield SORT_MS
            self.set_status(f"Pass 1/{total_passes}: " +
                            ("sorted R goes to the output" if final else
                             f"writing sorted run {r + 1} to disk"))
            for slot, blk in enumerate(blocks):
                yield from self.write_block(self.slot_boxes[slot], r, blk, final)
                self.clear_slot(slot)
                self.update_counters()
            runs.append(blocks)
        if final:
            self.final_output = runs[0]
            return
        yield 500

        # ---------------- Pass 2, 3, ...: merge M2 runs at a time
        pass_no = 1
        while len(runs) > 1:
            pass_no += 1
            groups = [runs[i:i + m2] for i in range(0, len(runs), m2)]
            final = len(groups) == 1
            in_colors = [RUN_COLORS[k % len(RUN_COLORS)] for k in range(len(runs))]
            self.pass_no = pass_no
            self.pass_info = (f"{len(runs)} runs in → "
                              + ("sorted output" if final else f"{len(groups)} runs out"))
            self.draw_pass_scene(
                left_title=f"Disk: {len(runs)} sorted runs (input of pass {pass_no})",
                left_runs=runs, left_names=[f"Run {k + 1}" for k in range(len(runs))],
                left_colors=in_colors, block_label=lambda r, j: str(j + 1),
                right_title=("Output: sorted R  (not written to disk)" if final else
                             f"Disk: merged runs written by pass {pass_no}"),
                right_lengths=[sum(len(run) for run in g) for g in groups],
                right_names=(["Out"] if final else
                             [f"Run {k + 1}" for k in range(len(groups))]),
                right_colors=([FINAL_FILL] if final else
                              [RUN_COLORS[k % len(RUN_COLORS)]
                               for k in range(len(groups))]),
                mem_slots=m2,
                mem_title=f"Main memory — pass {pass_no}  (M2 = {m2} blocks)",
                mem_note="One block of each run being merged.  "
                         "Label 3.1 = block 1 of run 3.",
                use_outbuf=True)
            yield 400

            new_runs = []
            for g, group in enumerate(groups):
                base = g * m2
                where = "the output" if final else f"new run {g + 1}"
                self.set_status(f"Pass {pass_no}/{total_passes}: merging runs "
                                f"{base + 1}–{base + len(group)} into {where}")
                cur = [0] * len(group)    # block index within each run
                ptr = [0] * len(group)    # tuple index within the block in memory
                for s, run in enumerate(group):
                    yield from self.read_into_slot(self.left_pages[base + s][0], run[0], s,
                                                   f"{base + s + 1}.1", in_colors[base + s])
                out_keys, out_blocks = [], []
                self.clear_outbuf()
                while self.mem:
                    active = sorted(self.mem)
                    for s in active:
                        c.itemconfig(self.mem[s]["cells"][ptr[s]], fill=CMP)
                    yield CMP_MS
                    smin = min(active, key=lambda s: (group[s][cur[s]][ptr[s]], s))
                    key = group[smin][cur[smin]][ptr[smin]]
                    page = self.mem[smin]
                    c.itemconfig(page["cells"][ptr[smin]], fill=MATCH)
                    yield PICK_MS
                    for s in active:
                        if s != smin:
                            c.itemconfig(self.mem[s]["cells"][ptr[s]], fill=CELL)
                    # move the smallest tuple to the output buffer
                    src = c.coords(page["cells"][ptr[smin]])
                    dst = c.coords(self.outbuf["cells"][len(out_keys)])
                    yield from self.move_ghost(src, dst, MATCH, frames=TUPLE_FRAMES)
                    c.itemconfig(page["cells"][ptr[smin]], fill=USED_FILL)
                    if page["texts"][ptr[smin]] is not None:
                        c.itemconfig(page["texts"][ptr[smin]], fill=USED_TEXT)
                    if self.outbuf["texts"][len(out_keys)] is not None:
                        c.itemconfig(self.outbuf["texts"][len(out_keys)], text=str(key))
                    c.itemconfig(self.outbuf["cells"][len(out_keys)], fill=MATCH)
                    out_keys.append(key)
                    ptr[smin] += 1
                    # block used up: read the next block of that run (if any)
                    if ptr[smin] == len(group[smin][cur[smin]]):
                        self.clear_slot(smin)
                        cur[smin] += 1
                        ptr[smin] = 0
                        self.update_counters()
                        if cur[smin] < len(group[smin]):
                            yield from self.read_into_slot(
                                self.left_pages[base + smin][cur[smin]],
                                group[smin][cur[smin]], smin,
                                f"{base + smin + 1}.{cur[smin] + 1}", in_colors[base + smin])
                    # output buffer full (or merge finished): write it out
                    if len(out_keys) == tpp or (not self.mem and out_keys):
                        self.set_status(
                            f"Pass {pass_no}/{total_passes}: output buffer full → " +
                            ("output" if final else f"disk (run {g + 1})"))
                        yield from self.write_block(self.outbuf_box, g, out_keys, final)
                        out_blocks.append(out_keys)
                        out_keys = []
                        self.clear_outbuf()
                        self.set_status(f"Pass {pass_no}/{total_passes}: merging runs "
                                        f"{base + 1}–{base + len(group)} into {where}")
                new_runs.append(out_blocks)
            runs = new_runs
            yield 500
        self.final_output = runs[0]

    def done_message(self):
        _, _, total = self.expected()
        return (f"Done in {self.pass_no} pass{'es' * (self.pass_no > 1)}: "
                f"{self.reads} reads + {self.writes} writes = "
                f"{self.reads + self.writes} block I/Os (formula: {total})")


def main():
    root = tk.Tk()
    ExternalSortApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
