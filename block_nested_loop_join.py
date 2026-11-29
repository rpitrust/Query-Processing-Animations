#!/usr/bin/env python3
"""
Animated Block Nested Loop Join (BNLJ) of relations R (outer/left) and S (inner/right).

Algorithm shown (memory of M blocks):
    for each chunk of M-1 blocks of R:          # read into M-1 R buffers
        for each block of S:                    # read into the single S buffer
            join every R tuple in the chunk with every S tuple in the S block

Block I/O cost:  B(R) + ceil(B(R) / (M-1)) * B(S)
The output (joined tuples) is kept separate and is not counted in M or in the cost.

Run:  python3 block_nested_loop_join.py
"""

import math
import random
import tkinter as tk
from tkinter import ttk

from anim_common import (AnimationApp, fit_grid, page_ratio, TEXT, CELL, CMP, MATCH,
                         READ_OUTLINE)

R_FILL, R_MEM, R_DONE = "#cfe2ff", "#7fb2fb", "#e3e3e3"
S_FILL, S_MEM = "#ffe5cc", "#ffb46b"

# Layout regions (x0, y0, x1, y1)
R_REGION = (20, 50, 380, 590)
S_REGION = (820, 50, 1180, 590)
MEM_REGION = (410, 50, 790, 400)
OUT_REGION = (410, 440, 790, 590)

# Base delays in milliseconds at speed x1
AFTER_READ_MS = 150
CMP_MS = 140
MATCH_MS = 380
BLOCK_JOIN_MS = 450


class BNLJApp(AnimationApp):
    TITLE = "Block Nested Loop Join — cost animation"

    def __init__(self, root):
        self.output = None
        super().__init__(root)

    # ------------------------------------------------------------------ UI
    def build_params(self, bar):
        self.br_var = self.add_spin(bar, "B(R) blocks", 6, 1, 60)
        self.bs_var = self.add_spin(bar, "B(S) blocks", 4, 1, 60)
        self.m_var = self.add_spin(bar, "Memory M", 4, 2, 21)
        self.tpp_var = self.add_spin(bar, "Tuples/block", 3, 1, 8)
        self.key_var = self.add_spin(bar, "Key range", 8, 1, 99)
        self.detail_var = tk.StringVar(value="tuple")
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Radiobutton(bar, text="Tuple by tuple", value="tuple",
                        variable=self.detail_var).pack(side="left")
        ttk.Radiobutton(bar, text="Block by block", value="block",
                        variable=self.detail_var).pack(side="left")

    def build_counters(self, box):
        self.cnt_r = self.counter_label(box, color="#90caf9")
        self.cnt_s = self.counter_label(box, color="#ffcc80")
        self.cnt_tot = self.counter_label(box)
        self.cnt_extra = self.counter_label(box, big=False, color="#cfd8dc")
        self.cnt_formula = self.counter_label(box, big=False, color="#a5d6a7",
                                              side="right")

    def generate_data(self):
        br, bs, m, tpp, keys = self.params
        self.R = [[random.randint(1, keys) for _ in range(tpp)] for _ in range(br)]
        self.S = [[random.randint(1, keys) for _ in range(tpp)] for _ in range(bs)]

    # ------------------------------------------------------------- drawing
    def reset_scene(self):
        c = self.canvas
        c.delete("all")
        br, bs, m, tpp, _ = self.params
        ratio = page_ratio(tpp)

        # Disk areas
        for region, title in ((R_REGION, f"Disk: relation R   (B(R) = {br} blocks)"),
                              (S_REGION, f"Disk: relation S   (B(S) = {bs} blocks)")):
            x0, y0, x1, y1 = region
            c.create_rectangle(x0 - 8, y0 - 36, x1 + 8, y1 + 6, outline="#90a4ae",
                               fill="#fafafa")
            c.create_text((x0 + x1) / 2, y0 - 20, text=title, fill=TEXT,
                          font=("Helvetica", 14, "bold"))
        self.disk = {"R": [], "S": []}
        for rel, region, pages, fill in (("R", R_REGION, self.R, R_FILL),
                                         ("S", S_REGION, self.S, S_FILL)):
            for i, box in enumerate(fit_grid(len(pages), region, ratio, 5, max_w=90)):
                self.disk[rel].append(self.draw_page(box, f"{rel}{i + 1}", pages[i],
                                                     fill, f"disk{rel}{i}"))

        # Memory
        x0, y0, x1, y1 = MEM_REGION
        c.create_rectangle(x0 - 8, y0 - 36, x1 + 8, y1 + 6, outline="#546e7a",
                           width=2, fill="#f5f9ff")
        c.create_text((x0 + x1) / 2, y0 - 20, fill=TEXT,
                      text=f"Main memory   (M = {m} blocks: {m - 1} for R, 1 for S)",
                      font=("Helvetica", 14, "bold"))
        r_area = (x0, y0 + 16, x1 - 95, y1)
        r_boxes = fit_grid(m - 1, r_area, ratio, 8, max_w=110)
        w = min(r_boxes[0][2] - r_boxes[0][0], 80)
        sx0 = x1 - 87 + (80 - w) / 2
        s_box = (sx0, y0 + 16, sx0 + w, y0 + 16 + w * ratio)
        c.create_text((r_area[0] + r_area[2]) / 2, y0 + 6, text="R buffers",
                      font=("Helvetica", 11), fill="#1565c0")
        c.create_text((s_box[0] + s_box[2]) / 2, y0 + 6, text="S buffer",
                      font=("Helvetica", 11), fill="#e65100")
        c.create_line(x1 - 95, y0, x1 - 95, y1, fill="#b0bec5", dash=(3, 3))
        self.slot_boxes = {i: b for i, b in enumerate(r_boxes)}
        self.slot_boxes["S"] = s_box
        for key, b in self.slot_boxes.items():
            c.create_rectangle(b, outline="#1565c0" if key != "S" else "#e65100",
                               dash=(4, 3))
            if b[2] - b[0] > 30:
                c.create_text((b[0] + b[2]) / 2, (b[1] + b[3]) / 2,
                              text="empty", fill="#9e9e9e", font=("Helvetica", 10))
        self.mem = {}
        self.s_in_mem = None

        # Output (kept separate from memory M, not counted in the cost)
        ox0, oy0, ox1, oy1 = OUT_REGION
        c.create_text(ox0, oy0 - 4, anchor="sw", fill=TEXT,
                      text="Output: joined tuples  R.key = S.key",
                      font=("Helvetica", 12, "bold"))
        if self.output is None:
            self.output = tk.Listbox(self.root, font=("Menlo", 11), activestyle="none",
                                     bg="white", fg=TEXT, highlightthickness=1)
        self.output.delete(0, "end")
        c.create_window(ox0, oy0, anchor="nw", window=self.output,
                        width=ox1 - ox0, height=oy1 - oy0)

        self.r_reads = self.s_reads = self.results = self.comparisons = 0
        self.update_counters()

    def expected_cost(self):
        br, bs, m, _, _ = self.params
        chunks = math.ceil(br / (m - 1))
        return chunks, br + chunks * bs

    def update_counters(self):
        br, bs, m, _, _ = self.params
        chunks, total = self.expected_cost()
        self.cnt_r.config(text=f"R blocks read: {self.r_reads}")
        self.cnt_s.config(text=f"S blocks read: {self.s_reads}")
        self.cnt_tot.config(text=f"Total I/O: {self.r_reads + self.s_reads}")
        r_mem = sum(1 for k in self.mem if k != "S")
        s_mem = 1 if "S" in self.mem else 0
        self.cnt_extra.config(
            text=f"In memory now: {r_mem} R + {s_mem} S blocks\n"
                 f"Comparisons: {self.comparisons}    Result tuples: {self.results}")
        self.cnt_formula.config(
            text=f"Expected cost = B(R) + ⌈B(R)/(M−1)⌉ · B(S)\n"
                 f"= {br} + ⌈{br}/{m - 1}⌉ · {bs} = {br} + {chunks} · {bs} = {total}")

    # ------------------------------------------------------- memory helpers
    def clear_slot(self, slot):
        if slot in self.mem:
            self.canvas.delete(f"mem{slot}")
            del self.mem[slot]
        if slot == "S" and self.s_in_mem is not None:
            self.canvas.itemconfig(self.disk["S"][self.s_in_mem]["rect"], fill=S_FILL)
            self.s_in_mem = None

    def read_block(self, rel, i, slot):
        """Animate reading block i of rel from disk into memory slot (generator)."""
        c = self.canvas
        page = self.disk[rel][i]
        c.itemconfig(page["rect"], outline=READ_OUTLINE, width=3)
        fill = R_MEM if rel == "R" else S_MEM
        yield from self.move_ghost(page["box"], self.slot_boxes[slot], fill)
        keys = (self.R if rel == "R" else self.S)[i]
        self.mem[slot] = self.draw_page(self.slot_boxes[slot], f"{rel}{i + 1}", keys,
                                        fill, f"mem{slot}")
        self.mem[slot]["index"] = i
        c.itemconfig(page["rect"], outline="#555", width=1, fill=fill)
        if rel == "R":
            self.r_reads += 1
        else:
            self.s_reads += 1
            self.s_in_mem = i
        self.update_counters()
        yield AFTER_READ_MS

    def add_result(self, i, a, j, b, key):
        self.results += 1
        self.output.insert("end", f"R{i + 1}.t{a + 1}  ⋈  S{j + 1}.t{b + 1}    key = {key}")
        if self.output.size() > 1000:
            self.output.delete(0)
        self.output.see("end")

    def join_in_memory(self, j):
        """Join every R block in memory with the S block in the S buffer."""
        c = self.canvas
        s_mem = self.mem["S"]
        s_keys = self.S[j]
        for slot in sorted(k for k in self.mem if k != "S"):
            r_mem = self.mem[slot]
            i = r_mem["index"]
            r_keys = self.R[i]
            c.itemconfig(r_mem["rect"], outline=READ_OUTLINE, width=3)
            c.itemconfig(s_mem["rect"], outline=READ_OUTLINE, width=3)
            if self.detail_var.get() == "tuple":
                for a, rk in enumerate(r_keys):
                    for b, sk in enumerate(s_keys):
                        self.comparisons += 1
                        hit = rk == sk
                        col = MATCH if hit else CMP
                        c.itemconfig(r_mem["cells"][a], fill=col)
                        c.itemconfig(s_mem["cells"][b], fill=col)
                        if hit:
                            self.add_result(i, a, j, b, rk)
                        self.update_counters()
                        yield MATCH_MS if hit else CMP_MS
                        c.itemconfig(r_mem["cells"][a], fill=CELL)
                        c.itemconfig(s_mem["cells"][b], fill=CELL)
            else:
                for a, rk in enumerate(r_keys):
                    for b, sk in enumerate(s_keys):
                        self.comparisons += 1
                        if rk == sk:
                            c.itemconfig(r_mem["cells"][a], fill=MATCH)
                            c.itemconfig(s_mem["cells"][b], fill=MATCH)
                            self.add_result(i, a, j, b, rk)
                self.update_counters()
                yield BLOCK_JOIN_MS
                for cell in r_mem["cells"] + s_mem["cells"]:
                    c.itemconfig(cell, fill=CELL)
            c.itemconfig(r_mem["rect"], outline="#555", width=1)
            c.itemconfig(s_mem["rect"], outline="#555", width=1)

    # ------------------------------------------------------------ algorithm
    def algorithm(self):
        br, bs, m, _, _ = self.params
        k = m - 1
        chunks = math.ceil(br / k)
        for ch in range(chunks):
            first, last = ch * k, min(ch * k + k, br)
            # Evict the previous R chunk (and the S block) from memory
            for slot in range(k):
                self.clear_slot(slot)
            self.clear_slot("S")
            self.update_counters()
            self.set_status(f"Chunk {ch + 1}/{chunks}: reading R{first + 1}–R{last} "
                            f"into the R buffers")
            for slot, i in enumerate(range(first, last)):
                yield from self.read_block("R", i, slot)
            for j in range(bs):
                self.clear_slot("S")
                self.set_status(f"Chunk {ch + 1}/{chunks}: reading S{j + 1} "
                                f"({j + 1}/{bs}) into the S buffer")
                yield from self.read_block("S", j, "S")
                self.set_status(f"Chunk {ch + 1}/{chunks}: joining R{first + 1}–R{last} "
                                f"with S{j + 1}")
                yield from self.join_in_memory(j)
            for i in range(first, last):
                self.canvas.itemconfig(self.disk["R"][i]["rect"], fill=R_DONE)
            yield 300
        self.clear_slot("S")
        for slot in range(k):
            self.clear_slot(slot)
        self.update_counters()

    def done_message(self):
        _, total = self.expected_cost()
        return (f"Done: {self.r_reads + self.s_reads} block I/Os "
                f"(formula: {total}), {self.results} result tuples")


def main():
    root = tk.Tk()
    BNLJApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
