#!/usr/bin/env python3
"""
Animated pipelined query plan:

        Output to user
              |
        τ_b  external sort            (M = 3 blocks)
              |
        ⋈ R.b = S.b  block nested loop join   (M = 3: 2 blocks outer, 1 block S)
           /        \\
   σ_C  select       S
   (M = 1 block)
       |
       R

    C: R.a ≤ 25 with a in 1..100, so the selectivity is exactly 1/4.

Pipelining: each operator hands its output tuples straight to the operator above it
in memory, which costs no disk I/O. Only these cost disk I/O:
    σ     reads R once:                          B(R)
    ⋈     reads S once per chunk of 2 σ(R) blocks:  ⌈B(σR)/2⌉ · B(S)
    sort  writes sorted runs when its 3 blocks fill up, and reads them back to merge
          (merging 3 runs at a time, output buffer kept separate):  2 · p · B(J)
          where p is the number of merge passes; 0 if the join result fits in memory.
The final output goes to the user and is not written to disk.

Run:  python3 pipelined_query_plan.py
"""

import math
import random
import string
import tkinter as tk
from tkinter import ttk

from anim_common import (AnimationApp, fit_grid, layout_runs, page_ratio, TEXT, CELL,
                         CMP, MATCH, READ_OUTLINE)

# Memory given to each operator (blocks)
M_SELECT = 1
M_JOIN = 3
M_SORT = 3
OUTER_BLOCKS = M_JOIN - 1      # σ(R) blocks the join holds at once
SEL_LIMIT = 25                 # C: R.a <= 25, a in 1..100  ->  selectivity 1/4

R_FILL, S_FILL, J_FILL, FINAL_FILL = "#cfe2ff", "#ffe5cc", "#e1bee7", "#a5d6a7"
USED_FILL, USED_TEXT = "#eeeeee", "#bdbdbd"
FAIL = "#ef9a9a"
BUF_FILL = "#fafafa"
ACTIVE_NODE, IDLE_NODE = "#fff59d", "#eceff1"
RUN_COLORS = ["#ffe0b2", "#c8e6c9", "#f8bbd0", "#d1c4e9", "#b2ebf2", "#fff9c4",
              "#ffccbc", "#dcedc8"]

# Layout regions (x0, y0, x1, y1)
R_DISK = (30, 52, 330, 300)
S_DISK = (30, 360, 330, 600)
SORT_BOX = (370, 20, 830, 230)
JOIN_BOX = (370, 262, 830, 432)
SEL_BOX = (370, 464, 830, 600)
RUNS = (870, 236, 1170, 444)
USER = (860, 482, 1180, 600)

# Base delays in milliseconds at speed x1
AFTER_IO_MS = 120
CHECK_MS = 160
PASS_MS = 260
FAIL_MS = 200
CMP_MS = 90
MATCH_MS = 320
SORT_MS = 500
MERGE_CMP_MS = 200
PICK_MS = 200
TUPLE_FRAMES = 8


def r_txt(t):
    return f"{t[0]},{t[1]}"        # R(a, b)


def s_txt(t):
    return f"{t[0]},{t[1]}"        # S(b, c)


def j_txt(t):
    return f"{t[0]},{t[1]},{t[2]}"  # J(b, a, c)


class PipelineApp(AnimationApp):
    TITLE = "Pipelined query plan: σ → block nested loop join → external sort"
    CANVAS_H = 620

    def __init__(self, root):
        self.user_list = None
        super().__init__(root)

    # ------------------------------------------------------------------ UI
    def build_params(self, bar):
        self.br_var = self.add_spin(bar, "B(R) blocks", 16, 1, 40)
        self.bs_var = self.add_spin(bar, "B(S) blocks", 4, 1, 20)
        self.tpp_var = self.add_spin(bar, "Tuples/block", 4, 1, 6)
        self.key_var = self.add_spin(bar, "Join key range", 8, 1, 50)
        ttk.Label(bar, text=f"    C: R.a ≤ {SEL_LIMIT} (selectivity 1/4)    "
                            f"M: σ = {M_SELECT}, ⋈ = {M_JOIN}, sort = {M_SORT}"
                  ).pack(side="left")

    def build_counters(self, box):
        self.cnt_sel = self.counter_label(box, color="#90caf9")
        self.cnt_join = self.counter_label(box, color="#ffcc80")
        self.cnt_sort = self.counter_label(box, color="#ce93d8")
        self.cnt_tot = self.counter_label(box)
        self.cnt_formula = self.counter_label(box, big=False, color="#a5d6a7",
                                              side="right")

    def generate_data(self):
        br, bs, tpp, keys = self.params
        n = br * tpp
        chosen = set(random.sample(range(n), round(n / 4)))
        flat = [(random.randint(1, SEL_LIMIT) if i in chosen
                 else random.randint(SEL_LIMIT + 1, 100), random.randint(1, keys))
                for i in range(n)]
        self.R = [flat[i * tpp:(i + 1) * tpp] for i in range(br)]
        self.S = [[(random.randint(1, keys), random.choice(string.ascii_uppercase))
                   for _ in range(tpp)] for _ in range(bs)]

    # ---------------------------------------------------------------- cost
    def expected(self):
        br, bs, tpp, _ = self.params
        sel = [t for blk in self.R for t in blk if t[0] <= SEL_LIMIT]
        b_sel = math.ceil(len(sel) / tpp)
        chunks = math.ceil(len(sel) / (OUTER_BLOCKS * tpp))
        T = sum(1 for r in sel for blk in self.S for s in blk if r[1] == s[0])
        b_j = math.ceil(T / tpp)
        cap = M_SORT * tpp
        runs = p = 0
        if T > cap:
            runs = r = math.ceil(T / cap)
            while r > 1:
                r = math.ceil(r / M_SORT)
                p += 1
        e = dict(sel=br, join=chunks * bs, sort=2 * p * b_j, n_sel=len(sel),
                 b_sel=b_sel, chunks=chunks, T=T, b_j=b_j, runs=runs, p=p)
        e["total"] = e["sel"] + e["join"] + e["sort"]
        return e

    def sort_cost(self):
        return self.cost["sort_w"] + self.cost["sort_r"]

    def total_cost(self):
        return self.cost["sel"] + self.cost["join"] + self.sort_cost()

    def update_counters(self):
        br, bs, tpp, _ = self.params
        e = self.exp
        c = self.canvas
        self.cnt_sel.config(text=f"σ: {self.cost['sel']}")
        self.cnt_join.config(text=f"⋈: {self.cost['join']}")
        self.cnt_sort.config(text=f"Sort: {self.sort_cost()}")
        self.cnt_tot.config(text=f"Total disk I/O: {self.total_cost()}")
        c.itemconfig(self.sel_cost_id, text=f"disk I/O: {self.cost['sel']} reads of R")
        c.itemconfig(self.join_cost_id, text=f"disk I/O: {self.cost['join']} reads of S")
        c.itemconfig(self.sort_cost_id,
                     text=f"disk I/O: {self.cost['sort_w']} writes + "
                          f"{self.cost['sort_r']} reads = {self.sort_cost()}")
        c.itemconfig(self.sel_info_id,
                     text=f"checked {self.checked} of {br * tpp} tuples,  "
                          f"passed {self.passed} up to the join")
        c.itemconfig(self.join_info_id,
                     text=f"result tuples passed to the sort: {self.join_out}")
        l1 = (f"Expected:  σ = B(R) = {br}     "
              f"⋈ = ⌈B(σR)/{OUTER_BLOCKS}⌉·B(S) = ⌈{e['b_sel']}/{OUTER_BLOCKS}⌉·{bs}"
              f" = {e['join']}")
        if e["runs"] == 0:
            l2 = (f"Sort: B(J) = {e['b_j']} ≤ M = {M_SORT} → sorted in memory = 0")
        else:
            l2 = (f"Sort: B(J) = {e['b_j']}, {e['runs']} runs, {e['p']} merge "
                  f"pass{'es' * (e['p'] > 1)}: 2·{e['p']}·{e['b_j']} = {e['sort']}")
        self.cnt_formula.config(text=f"{l1}\n{l2}     Total = {e['total']}")

    # ------------------------------------------------------------- drawing
    def frame(self, region, title, outline="#90a4ae", fill="#fafafa", width=1):
        x0, y0, x1, y1 = region
        self.canvas.create_rectangle(x0 - 8, y0 - 30, x1 + 8, y1 + 6, outline=outline,
                                     fill=fill, width=width)
        return self.canvas.create_text((x0 + x1) / 2, y0 - 16, text=title, fill=TEXT,
                                       font=("Helvetica", 13, "bold"))

    def op_box(self, box, title):
        c = self.canvas
        x0, y0, x1, y1 = box
        c.create_rectangle(box, outline="#546e7a", width=2, fill="#f5f9ff")
        c.create_text(x0 + 10, y0 + 13, anchor="w", text=title, fill=TEXT,
                      font=("Helvetica", 12, "bold"))
        return c.create_text(x1 - 10, y0 + 13, anchor="e", text="", fill="#c62828",
                             font=("Helvetica", 12, "bold"))

    def slot(self, box, label):
        c = self.canvas
        c.create_rectangle(box, outline="#1565c0", dash=(4, 3))
        if box[2] - box[0] > 30:
            c.create_text((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, text=label,
                          fill="#9e9e9e", font=("Helvetica", 10))

    def pipe_arrow(self, y_from, y_to, text):
        c = self.canvas
        c.create_line(560, y_from, 560, y_to, arrow="last", width=3, fill="#43a047")
        c.create_text(575, (y_from + y_to) / 2, anchor="w", text=text, fill="#2e7d32",
                      font=("Helvetica", 10, "italic"))

    def draw_plan(self):
        c = self.canvas
        nodes = {"user": (1020, 26, "Output to user"),
                 "sort": (1020, 62, f"τ_b  external sort  (M={M_SORT})"),
                 "join": (1020, 98, f"⋈ R.b=S.b  BNLJ  (M={M_JOIN})"),
                 "sel": (950, 134, f"σ a≤{SEL_LIMIT}  (M={M_SELECT})"),
                 "S": (1110, 134, "S"),
                 "R": (950, 170, "R")}
        for a, b in (("user", "sort"), ("sort", "join"), ("join", "sel"),
                     ("join", "S"), ("sel", "R")):
            c.create_line(nodes[a][0], nodes[a][1], nodes[b][0], nodes[b][1],
                          fill="#78909c", width=2)
        self.plan_nodes = {}
        for key, (x, y, text) in nodes.items():
            w = max(30, len(text) * 7 + 16)
            self.plan_nodes[key] = c.create_rectangle(x - w / 2, y - 12, x + w / 2,
                                                      y + 12, fill=IDLE_NODE,
                                                      outline="#546e7a")
            c.create_text(x, y, text=text, fill=TEXT, font=("Helvetica", 11))
        c.create_text(868, 188, anchor="w", text="Query plan", fill="#78909c",
                      font=("Helvetica", 11, "italic"))
        self.active = None

    def activate(self, op):
        if op == self.active:
            return
        if self.active:
            self.canvas.itemconfig(self.plan_nodes[self.active], fill=IDLE_NODE)
        self.canvas.itemconfig(self.plan_nodes[op], fill=ACTIVE_NODE)
        self.active = op

    def reset_scene(self):
        c = self.canvas
        c.delete("all")
        br, bs, tpp, _ = self.params
        self.exp = self.expected()
        self.ratio = ratio = page_ratio(tpp)
        self.cost = dict(sel=0, join=0, sort_r=0, sort_w=0)
        self.checked = self.passed = self.join_out = 0
        self.outer, self.outer_pages = [], {}
        self.sort_mem, self.sort_pages = [], {}
        self.runs = []
        self.user_out = []

        # Disk: R and S
        self.frame(R_DISK, f"Disk: R(a, b)    B(R) = {br} blocks")
        self.frame(S_DISK, f"Disk: S(b, c)    B(S) = {bs} blocks")
        self.r_pages = [self.draw_page(box, f"R{i + 1}", [r_txt(t) for t in self.R[i]],
                                       R_FILL, f"dR{i}")
                        for i, box in enumerate(fit_grid(br, R_DISK, ratio, 4, max_w=70))]
        self.s_pages = [self.draw_page(box, f"S{i + 1}", [s_txt(t) for t in self.S[i]],
                                       S_FILL, f"dS{i}")
                        for i, box in enumerate(fit_grid(bs, S_DISK, ratio, 4, max_w=70))]

        # Operators in memory (bottom-up like the plan)
        self.sel_cost_id = self.op_box(SEL_BOX, f"σ  Select   C: R.a ≤ {SEL_LIMIT}"
                                                f"    M = {M_SELECT} block")
        self.join_cost_id = self.op_box(JOIN_BOX, f"⋈  Block nested loop join  R.b = S.b"
                                                  f"    M = {M_JOIN} blocks")
        self.sort_cost_id = self.op_box(SORT_BOX, f"τ  External sort on b"
                                                  f"    M = {M_SORT} blocks")
        x0, y0, x1, y1 = SEL_BOX
        self.sel_box = fit_grid(1, (x0 + 16, y0 + 30, x0 + 130, y1 - 8), ratio, 0,
                                max_w=80)[0]
        self.slot(self.sel_box, "R buffer")
        c.create_text(x0 + 160, y0 + 50, anchor="w", fill=TEXT,
                      font=("Helvetica", 15, "bold"), text=f"C:  R.a ≤ {SEL_LIMIT}")
        c.create_text(x0 + 160, y0 + 76, anchor="w", fill="#546e7a",
                      font=("Helvetica", 11),
                      text="selectivity 1/4: one tuple in four passes")
        self.sel_info_id = c.create_text(x0 + 160, y0 + 100, anchor="w", fill=TEXT,
                                         font=("Helvetica", 11))

        x0, y0, x1, y1 = JOIN_BOX
        c.create_text(x0 + 16, y0 + 34, anchor="w", fill="#1565c0",
                      font=("Helvetica", 10),
                      text=f"outer: σ(R), {OUTER_BLOCKS} blocks")
        c.create_text(x0 + 222, y0 + 34, anchor="w", fill="#e65100",
                      font=("Helvetica", 10), text="inner: S, 1 block")
        self.outer_boxes = fit_grid(OUTER_BLOCKS, (x0 + 16, y0 + 44, x0 + 205, y1 - 8),
                                    ratio, 10, max_w=80)
        w = self.outer_boxes[0][2] - self.outer_boxes[0][0]
        self.s_box = (x0 + 225, y0 + 44, x0 + 225 + w, y0 + 44 + w * ratio)
        for i, b in enumerate(self.outer_boxes):
            self.slot(b, f"σR buf {i + 1}")
        self.slot(self.s_box, "S buffer")
        c.create_text(x0 + 330, y0 + 60, anchor="w", fill=TEXT,
                      font=("Helvetica", 15, "bold"), text="R.b = S.b")
        self.join_info_id = c.create_text(x0 + 330, y0 + 88, anchor="nw", fill=TEXT,
                                          font=("Helvetica", 11), width=x1 - x0 - 340)

        x0, y0, x1, y1 = SORT_BOX
        c.create_text(x0 + 16, y0 + 34, anchor="w", fill="#6a1b9a",
                      font=("Helvetica", 10),
                      text=f"sort buffers, {M_SORT} blocks  (J tuples shown as b,a,c)")
        self.sort_boxes = fit_grid(M_SORT, (x0 + 16, y0 + 44, x0 + 300, y1 - 8), ratio,
                                   8, max_w=90)
        for i, b in enumerate(self.sort_boxes):
            self.slot(b, f"buf {i + 1}")
        w = self.sort_boxes[0][2] - self.sort_boxes[0][0]
        ox = x0 + 335
        self.outbuf_box = (ox, y0 + 44, ox + w, y0 + 44 + w * ratio)
        c.create_rectangle(self.outbuf_box, outline="#9e9e9e", dash=(2, 4))
        c.create_text(ox + w / 2, y0 + 34, fill="#757575", font=("Helvetica", 10),
                      text="output buffer")
        c.create_text(ox + w / 2, (self.outbuf_box[1] + self.outbuf_box[3]) / 2,
                      fill="#9e9e9e", font=("Helvetica", 10), justify="center",
                      width=w - 6, text="used only when merging runs;\n"
                                        "separate, not counted in M")
        self.outbuf = None

        self.pipe_arrow(SEL_BOX[1] - 2, JOIN_BOX[3] + 2,
                        "σ passes tuples up in memory: pipelined, no I/O")
        self.pipe_arrow(JOIN_BOX[1] - 2, SORT_BOX[3] + 2,
                        "⋈ passes result tuples up in memory: pipelined, no I/O")

        # Right column: plan, temporary runs of the sort, output to the user
        self.draw_plan()
        self.runs_title = self.frame(RUNS, "Disk: sorted runs written by the sort")
        e = self.exp
        if e["runs"]:
            cap = M_SORT * tpp
            lengths = ([M_SORT] * (e["runs"] - 1)
                       + [math.ceil((e["T"] - cap * (e["runs"] - 1)) / tpp)])
            self.pass1_boxes, self.pass1_labels = layout_runs(RUNS, lengths, ratio,
                                                              max_w=60)
        self.frame(USER, "Output to user   (J sorted on b)")
        if self.user_list is None:
            self.user_list = tk.Listbox(self.root, font=("Menlo", 11), bg="white",
                                        fg=TEXT, activestyle="none",
                                        highlightthickness=1)
        self.user_list.delete(0, "end")
        c.create_window(USER[0], USER[1], anchor="nw", window=self.user_list,
                        width=USER[2] - USER[0], height=USER[3] - USER[1])
        self.update_counters()

    # -------------------------------------------------------------- helpers
    def empty_page(self, box, label, tag):
        return self.draw_page(box, label, [""] * self.params[2], BUF_FILL, tag)

    def set_cell(self, page, k, text, fill):
        self.canvas.itemconfig(page["cells"][k], fill=fill)
        if page["texts"][k] is not None:
            self.canvas.itemconfig(page["texts"][k], text=text)

    def set_used(self, page):
        self.canvas.itemconfig(page["rect"], fill=USED_FILL)
        for t in page["texts"]:
            if t is not None:
                self.canvas.itemconfig(t, fill=USED_TEXT)

    def read_block(self, disk_page, texts, box, label, fill, tag):
        """Animate a block read from disk into a memory buffer; returns the page."""
        c = self.canvas
        c.itemconfig(disk_page["rect"], outline=READ_OUTLINE, width=3)
        yield from self.move_ghost(disk_page["box"], box, fill)
        c.itemconfig(disk_page["rect"], outline="#555", width=1)
        return self.draw_page(box, label, texts, fill, tag)

    def to_user(self, tuples, src):
        self.activate("user")
        yield from self.move_ghost(src, (USER[0] + 20, USER[3] - 30, USER[0] + 60,
                                         USER[3] - 10), FINAL_FILL, frames=10)
        for t in tuples:
            self.user_out.append(t)
            self.user_list.insert("end", f"b={t[0]:<3} a={t[1]:<3} c={t[2]}")
        self.user_list.see("end")
        self.activate("sort")
        yield AFTER_IO_MS

    # ------------------------------------------------------- σ  (select)
    def algorithm(self):
        br, bs, tpp, _ = self.params
        c = self.canvas
        for i in range(br):
            self.activate("sel")
            self.set_status(f"σ: reading R{i + 1} into its 1-block buffer")
            dp = self.r_pages[i]
            page = yield from self.read_block(dp, [r_txt(t) for t in self.R[i]],
                                              self.sel_box, f"R{i + 1}", R_FILL, "selbuf")
            self.set_used(dp)
            self.cost["sel"] += 1
            self.update_counters()
            yield AFTER_IO_MS
            for k, t in enumerate(self.R[i]):
                self.checked += 1
                c.itemconfig(page["cells"][k], fill=CMP)
                self.set_status(f"σ: checking a = {t[0]} ≤ {SEL_LIMIT} ?")
                yield CHECK_MS
                if t[0] <= SEL_LIMIT:
                    self.passed += 1
                    c.itemconfig(page["cells"][k], fill=MATCH)
                    self.set_status(f"σ: a = {t[0]} ≤ {SEL_LIMIT} ✓  tuple ({r_txt(t)}) "
                                    f"goes up to the join in memory: no I/O")
                    self.update_counters()
                    yield PASS_MS
                    yield from self.to_outer(t, c.coords(page["cells"][k]))
                    self.activate("sel")
                else:
                    c.itemconfig(page["cells"][k], fill=FAIL)
                    self.update_counters()
                    yield FAIL_MS
            c.delete("selbuf")
        if self.outer:
            self.set_status("σ: R is used up, so the join processes its last, "
                            "partly filled outer chunk")
            yield 400
            yield from self.join_chunk()
        yield from self.sort_finish()
        self.activate("user")

    # ------------------------------------------------------- ⋈  (BNLJ)
    def to_outer(self, t, src):
        tpp = self.params[2]
        k = len(self.outer)
        slot, ci = divmod(k, tpp)
        if slot not in self.outer_pages:
            self.outer_pages[slot] = self.empty_page(self.outer_boxes[slot], "σR",
                                                     f"outer{slot}")
        page = self.outer_pages[slot]
        yield from self.move_ghost(src, self.canvas.coords(page["cells"][ci]), MATCH,
                                   frames=TUPLE_FRAMES)
        self.set_cell(page, ci, r_txt(t), CELL)
        self.outer.append(t)
        if len(self.outer) == OUTER_BLOCKS * tpp:
            self.activate("join")
            self.set_status(f"⋈: outer buffers full ({OUTER_BLOCKS} blocks of σ(R)): "
                            f"join them with all of S")
            yield 400
            yield from self.join_chunk()

    def join_chunk(self):
        c = self.canvas
        tpp = self.params[2]
        self.activate("join")
        for j in range(len(self.S)):
            self.set_status(f"⋈: reading S{j + 1} into the inner buffer")
            c.delete("sbuf")
            page = yield from self.read_block(self.s_pages[j],
                                              [s_txt(t) for t in self.S[j]], self.s_box,
                                              f"S{j + 1}", S_FILL, "sbuf")
            self.cost["join"] += 1
            self.update_counters()
            yield AFTER_IO_MS
            self.set_status(f"⋈: joining the σ(R) buffers with S{j + 1}")
            for oi, rt in enumerate(self.outer):
                slot, ci = divmod(oi, tpp)
                rcell = self.outer_pages[slot]["cells"][ci]
                for si, st in enumerate(self.S[j]):
                    scell = page["cells"][si]
                    hit = rt[1] == st[0]
                    c.itemconfig(rcell, fill=MATCH if hit else CMP)
                    c.itemconfig(scell, fill=MATCH if hit else CMP)
                    if hit:
                        jt = (rt[1], rt[0], st[1])
                        self.join_out += 1
                        self.set_status(f"⋈: match on b = {rt[1]}: result ({j_txt(jt)}) "
                                        f"goes up to the sort in memory: no I/O")
                        self.update_counters()
                        yield MATCH_MS
                        yield from self.to_sort(jt, c.coords(rcell))
                        self.activate("join")
                        self.set_status(f"⋈: joining the σ(R) buffers with S{j + 1}")
                    else:
                        yield CMP_MS
                    c.itemconfig(rcell, fill=CELL)
                    c.itemconfig(scell, fill=CELL)
        c.delete("sbuf")
        for slot in list(self.outer_pages):
            c.delete(f"outer{slot}")
        self.outer_pages, self.outer = {}, []
        self.update_counters()

    # ------------------------------------------------------- τ  (sort)
    def to_sort(self, jt, src):
        tpp = self.params[2]
        self.activate("sort")
        if len(self.sort_mem) == M_SORT * tpp:
            yield from self.spill()
        k = len(self.sort_mem)
        slot, ci = divmod(k, tpp)
        if slot not in self.sort_pages:
            self.sort_pages[slot] = self.empty_page(self.sort_boxes[slot], "",
                                                    f"sortm{slot}")
        page = self.sort_pages[slot]
        yield from self.move_ghost(src, self.canvas.coords(page["cells"][ci]), J_FILL,
                                   frames=TUPLE_FRAMES)
        self.set_cell(page, ci, j_txt(jt), CELL)
        self.sort_mem.append(jt)
        self.update_counters()

    def clear_sort_mem(self):
        for s in range(M_SORT):
            self.canvas.delete(f"sortm{s}")
        self.sort_pages = {}

    def sort_in_memory(self, color, label):
        """Highlight, sort and redraw the sort buffers; returns the sorted blocks."""
        tpp = self.params[2]
        for p in self.sort_pages.values():
            for cell in p["cells"]:
                self.canvas.itemconfig(cell, fill=CMP)
        yield SORT_MS
        data = sorted(self.sort_mem)
        blocks = [data[i:i + tpp] for i in range(0, len(data), tpp)]
        self.clear_sort_mem()
        for s, blk in enumerate(blocks):
            self.sort_pages[s] = self.draw_page(self.sort_boxes[s], label,
                                                [j_txt(t) for t in blk], color,
                                                f"sortm{s}")
        yield SORT_MS
        return blocks

    def spill(self):
        """Sort memory is full: sort it and write it to disk as a new run."""
        c = self.canvas
        r = len(self.runs)
        color = RUN_COLORS[r % len(RUN_COLORS)]
        self.set_status(f"Sort: memory full ({M_SORT} blocks): sort it and write "
                        f"run {r + 1} to disk")
        blocks = yield from self.sort_in_memory(color, f"run{r + 1}")
        x, y, h = self.pass1_labels[r]
        if h >= 10:
            c.create_text(x + 40, y + min(h / 2, 14), text=f"Run {r + 1}", anchor="e",
                          fill=TEXT, tags="runs",
                          font=("Helvetica", -int(min(12, h * 0.35))))
        for b in self.pass1_boxes[r]:
            c.create_rectangle(b, outline="#b0bec5", dash=(3, 3), tags="runs")
        for s, blk in enumerate(blocks):
            dst = self.pass1_boxes[r][s]
            yield from self.move_ghost(self.sort_boxes[s], dst, color)
            self.draw_page(dst, str(s + 1), [j_txt(t) for t in blk], color, "runs")
            c.delete(f"sortm{s}")
            self.sort_pages.pop(s, None)
            self.cost["sort_w"] += 1
            self.update_counters()
            yield AFTER_IO_MS
        self.runs.append(blocks)
        self.sort_mem = []

    def draw_runs_region(self, in_runs, out_lengths, pass_no):
        c = self.canvas
        c.delete("runs")
        tpp = self.params[2]
        lengths = [len(r) for r in in_runs] + out_lengths
        boxes, labels = layout_runs(RUNS, lengths, self.ratio, max_w=60)
        c.itemconfig(self.runs_title, text=(
            f"Disk: runs read by merge pass {pass_no}" if not out_lengths else
            f"Disk: merge pass {pass_no} reads runs, writes new ones"))
        names = ([f"Run {k + 1}" for k in range(len(in_runs))]
                 + [f"New {k + 1}" for k in range(len(out_lengths))])
        for (x, y, h), name in zip(labels, names):
            if h >= 10:
                c.create_text(x + 40, y + min(h / 2, 14), text=name, anchor="e",
                              fill=TEXT, tags="runs",
                              font=("Helvetica", -int(min(12, h * 0.35))))
        self.run_pages = []
        for k, run in enumerate(in_runs):
            color = RUN_COLORS[k % len(RUN_COLORS)]
            self.run_pages.append([
                self.draw_page(boxes[k][j], str(j + 1), [j_txt(t) for t in blk], color,
                               "runs") for j, blk in enumerate(run)])
        self.new_boxes = boxes[len(in_runs):]
        self.new_written = [0] * len(out_lengths)
        for bxs in self.new_boxes:
            for b in bxs:
                c.create_rectangle(b, outline="#b0bec5", dash=(3, 3), tags="runs")

    def clear_outbuf(self):
        self.canvas.delete("outbuf")
        self.outbuf = self.empty_page(self.outbuf_box, "out", "outbuf")

    def merge_read(self, run_idx, blk_idx, slot, blk):
        page = yield from self.read_block(self.run_pages[run_idx][blk_idx],
                                          [j_txt(t) for t in blk], self.sort_boxes[slot],
                                          f"{run_idx + 1}.{blk_idx + 1}",
                                          RUN_COLORS[run_idx % len(RUN_COLORS)],
                                          f"sortm{slot}")
        self.set_used(self.run_pages[run_idx][blk_idx])
        self.merge_mem[slot] = page
        self.cost["sort_r"] += 1
        self.update_counters()
        yield AFTER_IO_MS

    def write_new_block(self, g, out):
        k = self.new_written[g]
        dst = self.new_boxes[g][k]
        color = RUN_COLORS[g % len(RUN_COLORS)]
        yield from self.move_ghost(self.outbuf_box, dst, color)
        self.draw_page(dst, str(k + 1), [j_txt(t) for t in out], color, "runs")
        self.new_written[g] += 1
        self.cost["sort_w"] += 1
        self.update_counters()
        yield AFTER_IO_MS

    def sort_finish(self):
        c = self.canvas
        tpp = self.params[2]
        self.activate("sort")
        if not self.runs:
            if not self.sort_mem:
                self.set_status("Sort: the join produced no tuples, nothing to output")
                return
            self.set_status(f"Sort: all join results fit in M = {M_SORT} blocks: "
                            f"sorted in memory, no disk I/O")
            yield from self.sort_in_memory(FINAL_FILL, "sorted")
            for k, t in enumerate(sorted(self.sort_mem)):
                slot, ci = divmod(k, tpp)
                page = self.sort_pages[slot]
                yield from self.to_user([t], c.coords(page["cells"][ci]))
                c.itemconfig(page["cells"][ci], fill=USED_FILL)
            self.clear_sort_mem()
            self.sort_mem = []
            return

        if self.sort_mem:
            self.set_status("Sort: the join is finished, so the last partial run is "
                            "written")
            yield 400
            yield from self.spill()
        runs = self.runs
        pass_no = 1
        total_passes = 1 + self.exp["p"]
        while True:
            pass_no += 1
            groups = [runs[i:i + M_SORT] for i in range(0, len(runs), M_SORT)]
            final = len(groups) == 1
            out_lengths = ([] if final else
                           [math.ceil(sum(len(b) for run in g for b in run) / tpp)
                            for g in groups])
            self.clear_sort_mem()
            self.draw_runs_region(runs, out_lengths, pass_no)
            self.set_status(f"Sort pass {pass_no}/{total_passes}: merge {len(runs)} runs "
                            f"({M_SORT} at a time)" +
                            (" straight to the user" if final else " into new runs"))
            yield 500
            new_runs = []
            for g, group in enumerate(groups):
                base = g * M_SORT
                where = "straight to the user" if final else f"into new run {g + 1}"
                msg = (f"Sort pass {pass_no}/{total_passes}: merging runs "
                       f"{base + 1}–{base + len(group)} {where}")
                self.set_status(msg)
                cur = [0] * len(group)
                ptr = [0] * len(group)
                self.merge_mem = {}
                for s, run in enumerate(group):
                    yield from self.merge_read(base + s, 0, s, run[0])
                out, out_blocks = [], []
                self.clear_outbuf()
                while self.merge_mem:
                    active = sorted(self.merge_mem)
                    for s in active:
                        c.itemconfig(self.merge_mem[s]["cells"][ptr[s]], fill=CMP)
                    yield MERGE_CMP_MS
                    smin = min(active, key=lambda s: group[s][cur[s]][ptr[s]])
                    t = group[smin][cur[smin]][ptr[smin]]
                    page = self.merge_mem[smin]
                    c.itemconfig(page["cells"][ptr[smin]], fill=MATCH)
                    yield PICK_MS
                    for s in active:
                        if s != smin:
                            c.itemconfig(self.merge_mem[s]["cells"][ptr[s]], fill=CELL)
                    k = len(out)
                    yield from self.move_ghost(c.coords(page["cells"][ptr[smin]]),
                                               c.coords(self.outbuf["cells"][k]), MATCH,
                                               frames=TUPLE_FRAMES)
                    c.itemconfig(page["cells"][ptr[smin]], fill=USED_FILL)
                    if page["texts"][ptr[smin]] is not None:
                        c.itemconfig(page["texts"][ptr[smin]], fill=USED_TEXT)
                    self.set_cell(self.outbuf, k, j_txt(t), MATCH)
                    out.append(t)
                    ptr[smin] += 1
                    if ptr[smin] == len(group[smin][cur[smin]]):
                        c.delete(f"sortm{smin}")
                        del self.merge_mem[smin]
                        cur[smin] += 1
                        ptr[smin] = 0
                        if cur[smin] < len(group[smin]):
                            yield from self.merge_read(base + smin, cur[smin], smin,
                                                       group[smin][cur[smin]])
                    if len(out) == tpp or (not self.merge_mem and out):
                        if final:
                            self.set_status("Sort: output buffer → user "
                                            "(final result, not written to disk)")
                            yield from self.to_user(out, self.outbuf_box)
                        else:
                            self.set_status(f"Sort: output buffer full → disk "
                                            f"(new run {g + 1})")
                            yield from self.write_new_block(g, out)
                        out_blocks.append(out)
                        out = []
                        self.clear_outbuf()
                        self.set_status(msg)
                new_runs.append(out_blocks)
            if final:
                break
            runs = new_runs
            yield 500
        self.canvas.delete("outbuf")

    def done_message(self):
        return (f"Done: total disk I/O {self.total_cost()} = σ {self.cost['sel']} + "
                f"⋈ {self.cost['join']} + sort {self.sort_cost()}  "
                f"(expected {self.exp['total']});  {len(self.user_out)} tuples output")


def main():
    root = tk.Tk()
    PipelineApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
