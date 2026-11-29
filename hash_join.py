#!/usr/bin/env python3
"""
Animated partitioned (Grace) hash join of R (build side) and S (probe side).

Phase 1, partitioning (memory M = 1 input buffer + M-1 bucket buffers):
    read R one block at a time; send each tuple to bucket h(b) = b mod (M-1).
    When a bucket buffer is full, write it to that bucket on disk. At the end,
    write the partly filled bucket buffers too. Then do the same for S.

Phase 2, joining bucket by bucket (memory M = M-1 blocks for R_i + 1 block of S_i):
    read bucket R_i into memory as a hash table, then read S_i one block at a time
    and look up each S tuple in the hash table. Matching tuples can only be in
    the same bucket, because they have the same hash value.
    If R_i is empty, S_i can't match anything and is skipped.
    If R_i is bigger than M-1 blocks, it is processed in chunks of M-1 blocks and
    S_i is read once per chunk (like a block nested loop join).

Textbook cost:  3 · (B(R) + B(S))     (read, write buckets, read buckets again)
The exact count for given data also includes partly filled bucket blocks and any
skipped or overflowing buckets; both numbers are shown. The joined output is kept
separate and is not counted.

Run:  python3 hash_join.py
"""

import math
import random
import tkinter as tk

from anim_common import (AnimationApp, fit_grid, layout_runs, page_ratio, TEXT, CELL,
                         CMP, MATCH, READ_OUTLINE)

R_FILL, S_FILL = "#cfe2ff", "#ffe5cc"
USED_FILL, USED_TEXT = "#eeeeee", "#bdbdbd"
BUF_FILL = "#fafafa"
BUCKET_COLORS = ["#ffe0b2", "#c8e6c9", "#f8bbd0", "#d1c4e9", "#b2ebf2", "#fff9c4",
                 "#ffccbc", "#dcedc8"]

# Layout regions (x0, y0, x1, y1)
R_DISK = (30, 52, 330, 300)
S_DISK = (30, 360, 330, 600)
MEM = (380, 52, 820, 400)
OUT = (380, 452, 820, 600)
RB_DISK = (870, 52, 1170, 300)
SB_DISK = (870, 360, 1170, 600)

# Base delays in milliseconds at speed x1
AFTER_IO_MS = 120
HASH_MS = 240
TUPLE_FRAMES = 8
PROBE_MS = 200
MATCH_MS = 420


class HashJoinApp(AnimationApp):
    TITLE = "Hash join (partitioned / Grace hash join) — cost animation"
    CANVAS_H = 620

    def __init__(self, root):
        self.output = None
        super().__init__(root)

    # ------------------------------------------------------------------ UI
    def build_params(self, bar):
        self.br_var = self.add_spin(bar, "B(R) blocks", 6, 1, 30)
        self.bs_var = self.add_spin(bar, "B(S) blocks", 8, 1, 30)
        self.m_var = self.add_spin(bar, "Memory M", 4, 3, 9)
        self.tpp_var = self.add_spin(bar, "Tuples/block", 3, 1, 6)
        self.key_var = self.add_spin(bar, "Key range", 30, 1, 99)

    def build_counters(self, box):
        self.cnt_r1 = self.counter_label(box, color="#90caf9")
        self.cnt_w1 = self.counter_label(box, color="#ffcc80")
        self.cnt_p = self.counter_label(box, color="#ce93d8")
        self.cnt_tot = self.counter_label(box)
        self.cnt_formula = self.counter_label(box, big=False, color="#a5d6a7",
                                              side="right")

    def generate_data(self):
        br, bs, m, tpp, keys = self.params
        self.R = [[(random.randint(1, keys), f"R{i + 1}.t{k + 1}") for k in range(tpp)]
                  for i in range(br)]
        self.S = [[(random.randint(1, keys), f"S{i + 1}.t{k + 1}") for k in range(tpp)]
                  for i in range(bs)]

    def h(self, key):
        return key % (self.params[2] - 1)

    # ---------------------------------------------------------------- cost
    def expected(self):
        br, bs, m, tpp, _ = self.params
        k = m - 1
        nR, nS = [0] * k, [0] * k
        for blk in self.R:
            for t in blk:
                nR[self.h(t[0])] += 1
        for blk in self.S:
            for t in blk:
                nS[self.h(t[0])] += 1
        bR = [math.ceil(n / tpp) for n in nR]
        bS = [math.ceil(n / tpp) for n in nS]
        probe = 0
        overflow = []
        for i in range(k):
            if bR[i] == 0:
                continue
            chunks = math.ceil(bR[i] / k)
            if chunks > 1:
                overflow.append(i)
            probe += bR[i] + chunks * bS[i]
        e = dict(read1=br + bs, write1=sum(bR) + sum(bS), probe=probe, bR=bR, bS=bS,
                 overflow=overflow, textbook=3 * (br + bs))
        e["total"] = e["read1"] + e["write1"] + e["probe"]
        return e

    def total_cost(self):
        return self.reads1 + self.writes1 + self.reads2

    def update_counters(self):
        br, bs, m, tpp, _ = self.params
        e = self.exp
        self.cnt_r1.config(text=f"Partition reads: {self.reads1}")
        self.cnt_w1.config(text=f"Partition writes: {self.writes1}")
        self.cnt_p.config(text=f"Join reads: {self.reads2}")
        self.cnt_tot.config(text=f"Total I/O: {self.total_cost()}")
        extra = ""
        if e["overflow"]:
            extra = f"  (buckets {', '.join(map(str, e['overflow']))} overflow M−1)"
        self.cnt_formula.config(
            text=f"Textbook: 3·(B(R)+B(S)) = 3·({br}+{bs}) = {e['textbook']}\n"
                 f"This data: {e['read1']} read + {e['write1']} written + "
                 f"{e['probe']} read back = {e['total']}{extra}")
        self.canvas.itemconfig(self.result_id,
                               text=f"Output: joined tuples  R.b = S.b   "
                                    f"({self.results} so far)")

    # ------------------------------------------------------------- drawing
    def frame(self, region, title, outline="#90a4ae", fill="#fafafa", width=1):
        x0, y0, x1, y1 = region
        self.canvas.create_rectangle(x0 - 8, y0 - 30, x1 + 8, y1 + 6, outline=outline,
                                     fill=fill, width=width)
        return self.canvas.create_text((x0 + x1) / 2, y0 - 16, text=title, fill=TEXT,
                                       font=("Helvetica", 13, "bold"))

    def slot(self, box, label, tags="memarea"):
        c = self.canvas
        c.create_rectangle(box, outline="#1565c0", dash=(4, 3), tags=tags)
        if box[2] - box[0] > 30:
            c.create_text((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, text=label,
                          fill="#9e9e9e", font=("Helvetica", 10), tags=tags,
                          width=box[2] - box[0] - 4, justify="center")

    def reset_scene(self):
        c = self.canvas
        c.delete("all")
        br, bs, m, tpp, _ = self.params
        k = m - 1
        self.exp = e = self.expected()
        self.ratio = ratio = page_ratio(tpp)
        self.reads1 = self.writes1 = self.reads2 = self.results = 0

        # Disk: R and S
        self.frame(R_DISK, f"Disk: R    B(R) = {br} blocks")
        self.frame(S_DISK, f"Disk: S    B(S) = {bs} blocks")
        self.rel_pages = {
            "R": [self.draw_page(box, f"R{i + 1}", [t[0] for t in self.R[i]], R_FILL,
                                 f"dR{i}")
                  for i, box in enumerate(fit_grid(br, R_DISK, ratio, 4, max_w=70))],
            "S": [self.draw_page(box, f"S{i + 1}", [t[0] for t in self.S[i]], S_FILL,
                                 f"dS{i}")
                  for i, box in enumerate(fit_grid(bs, S_DISK, ratio, 4, max_w=70))]}

        # Disk: buckets (labels now; blocks appear as they are written)
        self.bucket_disk_boxes = {}
        self.bucket_pages = {"R": [[] for _ in range(k)], "S": [[] for _ in range(k)]}
        self.bucket_blocks = {"R": [[] for _ in range(k)], "S": [[] for _ in range(k)]}
        for rel, region, lengths in (("R", RB_DISK, e["bR"]), ("S", SB_DISK, e["bS"])):
            self.frame(region, f"Disk: buckets of {rel}   (h(b) = b mod {k})")
            boxes, labels = layout_runs(region, [max(1, L) for L in lengths], ratio,
                                        label_w=40, max_w=55)
            self.bucket_disk_boxes[rel] = boxes
            for i, (x, y, hh) in enumerate(labels):
                c.create_text(x + 34, y + min(hh / 2, 14), anchor="e", fill=TEXT,
                              text=f"{rel}{i}", font=("Helvetica", 12, "bold"))

        # Memory and output
        self.mem_title = self.frame(MEM, "", outline="#546e7a", fill="#f5f9ff", width=2)
        if self.output is None:
            self.output = tk.Listbox(self.root, font=("Menlo", 11), activestyle="none",
                                     bg="white", fg=TEXT, highlightthickness=1)
        self.output.delete(0, "end")
        self.result_id = c.create_text(OUT[0], OUT[1] - 6, anchor="sw", fill=TEXT,
                                       font=("Helvetica", 12, "bold"))
        c.create_window(OUT[0], OUT[1], anchor="nw", window=self.output,
                        width=OUT[2] - OUT[0], height=OUT[3] - OUT[1])
        self.draw_memory("partition", "R")
        self.update_counters()

    def draw_memory(self, phase, rel=None, bucket=None):
        c = self.canvas
        c.delete("memarea")
        br, bs, m, tpp, _ = self.params
        k = m - 1
        x0, y0, x1, y1 = MEM
        top, bottom = y0 + 26, y1 - 50

        def side_by_side(n_left, n_right, left_w, label_l, label_r, left_first):
            """n_left slots in a left area of width left_w, n_right in the rest."""
            if left_first:   # few slots on the left (input), many on the right
                many = fit_grid(n_right, (x0 + left_w + 20, top, x1 - 6, bottom),
                                self.ratio, 10, max_w=85)
                area_l, area_r = (x0 + 6, x0 + left_w), (x0 + left_w + 20, x1 - 6)
                w = many[0][2] - many[0][0]
                cx = (area_l[0] + area_l[1]) / 2
                few = [(cx - w / 2, top, cx + w / 2, top + w * self.ratio)]
            else:            # many slots on the left (R table), few on the right
                many = fit_grid(n_left, (x0 + 6, top, x1 - left_w - 20, bottom),
                                self.ratio, 10, max_w=85)
                area_l, area_r = (x0 + 6, x1 - left_w - 20), (x1 - left_w, x1 - 6)
                w = many[0][2] - many[0][0]
                cx = (area_r[0] + area_r[1]) / 2
                few = [(cx - w / 2, top, cx + w / 2, top + w * self.ratio)]
            split = area_l[1] + 10
            c.create_line(split, y0 + 4, split, bottom, fill="#b0bec5", dash=(3, 3),
                          tags="memarea")
            c.create_text((area_l[0] + area_l[1]) / 2, y0 + 12, text=label_l,
                          fill="#1565c0", font=("Helvetica", 11), tags="memarea")
            c.create_text((area_r[0] + area_r[1]) / 2, y0 + 12, text=label_r,
                          fill="#e65100", font=("Helvetica", 11), tags="memarea")
            return (few, many) if left_first else (many, few)

        if phase == "partition":
            c.itemconfig(self.mem_title, text=f"Main memory: partitioning {rel}   "
                                              f"(M = {m}: 1 input + {k} bucket buffers)")
            few, self.bucket_boxes = side_by_side(1, k, 110, "input buffer",
                                                  "bucket buffers, one per hash value",
                                                  True)
            self.in_box = few[0]
            self.slot(self.in_box, f"input ({rel})")
            for i, b in enumerate(self.bucket_boxes):
                self.slot(b, f"bucket {i}")
            c.create_text((x0 + x1) / 2, y1 - 22, tags="memarea", fill=TEXT,
                          font=("Helvetica", 15, "bold"), text=f"h(b) = b mod {k}")
        else:
            c.itemconfig(self.mem_title, text=f"Main memory: joining bucket {bucket}   "
                                              f"({k} blocks for R{bucket} + 1 for S{bucket})")
            self.r_slots, few = side_by_side(k, 1, 110,
                                             f"hash table on R{bucket} (M−1 = {k} blocks)",
                                             f"S{bucket} buffer", False)
            self.s_slot = few[0]
            for i, b in enumerate(self.r_slots):
                self.slot(b, f"R{bucket} block")
            self.slot(self.s_slot, f"S{bucket} block")
            c.create_text((x0 + x1) / 2, y1 - 22, tags="memarea", fill=TEXT,
                          font=("Helvetica", 13, "bold"),
                          text=f"each S{bucket} tuple is looked up in the hash table "
                               f"on R{bucket}")

    # -------------------------------------------------------------- helpers
    def set_used(self, page):
        self.canvas.itemconfig(page["rect"], fill=USED_FILL)
        for t in page["texts"]:
            if t is not None:
                self.canvas.itemconfig(t, fill=USED_TEXT)

    def read_block(self, disk_page, keys, box, label, fill, tags):
        """Animate a block read from disk into a memory buffer; returns the page."""
        c = self.canvas
        c.itemconfig(disk_page["rect"], outline=READ_OUTLINE, width=3)
        yield from self.move_ghost(disk_page["box"], box, fill)
        c.itemconfig(disk_page["rect"], outline="#555", width=1)
        return self.draw_page(box, label, keys, fill, tags)

    def keys_of(self, tuples):
        """Join keys of a block, padded with blanks if the block is partly filled."""
        return [t[0] for t in tuples] + [""] * (self.params[3] - len(tuples))

    def add_result(self, rt, st):
        self.results += 1
        self.output.insert("end", f"{rt[1]:>7}  ⋈  {st[1]:<7}   key = {rt[0]}")
        if self.output.size() > 1000:
            self.output.delete(0)
        self.output.see("end")

    # ------------------------------------------------- phase 1: partitioning
    def flush_bucket(self, rel, b, tuples):
        n = len(self.bucket_blocks[rel][b])
        dst = self.bucket_disk_boxes[rel][b][n]
        color = BUCKET_COLORS[b % len(BUCKET_COLORS)]
        yield from self.move_ghost(self.bucket_boxes[b], dst, color)
        self.canvas.delete(f"mb{b}")
        page = self.draw_page(dst, str(n + 1), self.keys_of(tuples), color,
                              f"bd{rel}{b}_{n}")
        self.bucket_pages[rel][b].append(page)
        self.bucket_blocks[rel][b].append(list(tuples))
        self.writes1 += 1
        self.update_counters()
        yield AFTER_IO_MS

    def partition(self, rel):
        c = self.canvas
        br, bs, m, tpp, _ = self.params
        k = m - 1
        data = self.R if rel == "R" else self.S
        fill = R_FILL if rel == "R" else S_FILL
        self.draw_memory("partition", rel)
        buffers = [[] for _ in range(k)]
        buf_pages = {}
        for bi, blk in enumerate(data):
            self.set_status(f"Phase 1: reading {rel}{bi + 1} into the input buffer")
            dp = self.rel_pages[rel][bi]
            page = yield from self.read_block(dp, [t[0] for t in blk], self.in_box,
                                              f"{rel}{bi + 1}", fill, ("memarea", "min"))
            self.set_used(dp)
            self.reads1 += 1
            self.update_counters()
            yield AFTER_IO_MS
            for ti, t in enumerate(blk):
                b = self.h(t[0])
                c.itemconfig(page["cells"][ti], fill=CMP)
                self.set_status(f"Phase 1: h({t[0]}) = {t[0]} mod {k} = {b}  →  "
                                f"bucket {b}")
                yield HASH_MS
                if b not in buf_pages:
                    buf_pages[b] = self.draw_page(self.bucket_boxes[b], f"{rel}{b}",
                                                  [""] * tpp, BUF_FILL,
                                                  ("memarea", f"mb{b}"))
                dst_cell = buf_pages[b]["cells"][len(buffers[b])]
                color = BUCKET_COLORS[b % len(BUCKET_COLORS)]
                yield from self.move_ghost(c.coords(page["cells"][ti]), c.coords(dst_cell),
                                           color, frames=TUPLE_FRAMES)
                c.itemconfig(dst_cell, fill=color)
                txt = buf_pages[b]["texts"][len(buffers[b])]
                if txt is not None:
                    c.itemconfig(txt, text=str(t[0]))
                c.itemconfig(page["cells"][ti], fill=USED_FILL)
                if page["texts"][ti] is not None:
                    c.itemconfig(page["texts"][ti], fill=USED_TEXT)
                buffers[b].append(t)
                if len(buffers[b]) == tpp:
                    self.set_status(f"Phase 1: bucket buffer {b} is full → write it to "
                                    f"bucket {rel}{b} on disk")
                    yield from self.flush_bucket(rel, b, buffers[b])
                    del buf_pages[b]
                    buffers[b] = []
            c.delete("min")
        for b in range(k):
            if buffers[b]:
                self.set_status(f"Phase 1: {rel} is used up, so the partly filled "
                                f"bucket buffer {b} is written to {rel}{b}")
                yield 300
                yield from self.flush_bucket(rel, b, buffers[b])
                buf_pages.pop(b, None)
                buffers[b] = []

    # ------------------------------------------------- phase 2: joining
    def join_bucket(self, i):
        c = self.canvas
        k = self.params[2] - 1
        rblocks = self.bucket_blocks["R"][i]
        sblocks = self.bucket_blocks["S"][i]
        if not rblocks:
            self.draw_memory("probe", bucket=i)
            self.set_status(f"Phase 2: bucket R{i} is empty, so nothing in S{i} can "
                            f"match; S{i} is skipped")
            yield 900
            return
        chunks = [list(range(j, min(j + k, len(rblocks))))
                  for j in range(0, len(rblocks), k)]
        for ci, chunk in enumerate(chunks):
            self.draw_memory("probe", bucket=i)
            if len(chunks) > 1:
                self.set_status(f"Phase 2: R{i} has {len(rblocks)} blocks > M−1 = {k}, "
                                f"so it doesn't fit; chunk {ci + 1}/{len(chunks)}, and "
                                f"S{i} is read again for each chunk")
                yield 1200
            rpages = []
            for s, j in enumerate(chunk):
                self.set_status(f"Phase 2: reading R{i} block {j + 1} into memory "
                                f"(building the hash table)")
                dp = self.bucket_pages["R"][i][j]
                color = BUCKET_COLORS[i % len(BUCKET_COLORS)]
                page = yield from self.read_block(dp, self.keys_of(rblocks[j]),
                                                  self.r_slots[s], f"R{i}.{j + 1}", color,
                                                  ("memarea", f"mr{s}"))
                self.set_used(dp)
                rpages.append((page, rblocks[j]))
                self.reads2 += 1
                self.update_counters()
                yield AFTER_IO_MS
            for j, sblk in enumerate(sblocks):
                c.delete("ms")
                self.set_status(f"Phase 2: reading S{i} block {j + 1} into memory")
                dp = self.bucket_pages["S"][i][j]
                spage = yield from self.read_block(dp, self.keys_of(sblk), self.s_slot,
                                                   f"S{i}.{j + 1}",
                                                   BUCKET_COLORS[i % len(BUCKET_COLORS)],
                                                   ("memarea", "ms"))
                self.reads2 += 1
                self.update_counters()
                yield AFTER_IO_MS
                for ti, st in enumerate(sblk):
                    scell = spage["cells"][ti]
                    matches = [(p, a, rt) for p, blk in rpages
                               for a, rt in enumerate(blk) if rt[0] == st[0]]
                    c.itemconfig(scell, fill=MATCH if matches else CMP)
                    for p, a, rt in matches:
                        c.itemconfig(p["cells"][a], fill=MATCH)
                        self.add_result(rt, st)
                    if matches:
                        self.set_status(f"Phase 2: look up key {st[0]} in the hash "
                                        f"table on R{i}: {len(matches)} "
                                        f"match{'es' * (len(matches) > 1)}")
                        self.update_counters()
                        yield MATCH_MS
                    else:
                        self.set_status(f"Phase 2: look up key {st[0]} in the hash "
                                        f"table on R{i}: no match")
                        yield PROBE_MS
                    c.itemconfig(scell, fill=CELL)
                    for p, a, rt in matches:
                        c.itemconfig(p["cells"][a], fill=CELL)
                if ci == len(chunks) - 1:
                    self.set_used(dp)

    def algorithm(self):
        k = self.params[2] - 1
        yield from self.partition("R")
        yield 500
        yield from self.partition("S")
        yield 500
        for i in range(k):
            yield from self.join_bucket(i)
        self.canvas.delete("memarea")

    def done_message(self):
        e = self.exp
        return (f"Done: {self.total_cost()} block I/Os (this data: {e['total']}, "
                f"textbook 3·(B(R)+B(S)) = {e['textbook']}); "
                f"{self.results} result tuples")


def main():
    root = tk.Tk()
    HashJoinApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
