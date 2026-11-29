#!/usr/bin/env python3
"""
Animated B+ tree index scan.

Query:   SELECT C FROM R WHERE A = 5 AND B BETWEEN 5 AND 100
Index:   B+ tree on R(A, B), unclustered (data blocks hold tuples in no order)

1. Search the tree from the root down to the leaf for the key (5, 5): one block read
   per level.
2. Scan the leaf entries from the first one >= (5, 5), following sibling pointers
   to the next leaf, until an entry is past (5, 100): one block read per extra leaf.
3. For every matching entry, follow its record id to the data block of R and read
   the tuple to return C. The last data block read stays in memory, so if the next
   matching entry points to the same block it costs no extra I/O.

Cost = height of the tree + extra leaves scanned + data block reads
       (data block reads = matching tuples, minus those whose block was already in
        memory because the previous match was in the same block)

Run:  python3 index_scan.py
"""

import random
import tkinter as tk

from anim_common import (AnimationApp, fit_grid, page_ratio, TEXT, CELL, CMP, MATCH,
                         READ_OUTLINE)

A_VALUE, B_LOW, B_HIGH = 5, 5, 100
SEARCH_KEY = (A_VALUE, B_LOW)
END_KEY = (A_VALUE, B_HIGH)

NODE_FILL, LEAF_FILL = "#e3f2fd", "#e8f5e9"
CURRENT_FILL, VISITED_FILL = "#fff59d", "#ffe0b2"
SKIP_FILL, STOP_FILL = "#e0e0e0", "#ef9a9a"
DATA_FILL, DATA_READ = "#cfe2ff", "#7fb2fb"
IN_MEMORY = "#2e7d32"         # outline of the data block held in memory

# Layout regions (x0, y0, x1, y1)
TREE = (20, 78, 1180, 362)
DATA = (30, 412, 810, 600)
RESULT = (850, 412, 1180, 600)

# Base delays in milliseconds at speed x1
READ_MS = 450
KEY_MS = 260
FETCH_FRAMES = 12
AFTER_IO_MS = 200


def split_even(items, cap):
    """Split items into the fewest groups of at most cap, sizes differing by <= 1."""
    groups = -(-len(items) // cap)
    base, extra = divmod(len(items), groups)
    out, i = [], 0
    for g in range(groups):
        size = base + (1 if g < extra else 0)
        out.append(items[i:i + size])
        i += size
    return out


def fmt(key):
    return f"{key[0]},{key[1]}"


class IndexScanApp(AnimationApp):
    TITLE = "B+ tree index scan — cost animation"
    CANVAS_H = 620

    def __init__(self, root):
        self.result_list = None
        super().__init__(root)

    # ------------------------------------------------------------------ UI
    def build_params(self, bar):
        self.n_var = self.add_spin(bar, "Tuples in R", 48, 4, 80)
        self.leaf_var = self.add_spin(bar, "Entries per leaf", 4, 2, 6)
        self.fan_var = self.add_spin(bar, "Fan-out", 3, 2, 5)
        self.tpp_var = self.add_spin(bar, "Tuples per data block", 4, 1, 6)

    def build_counters(self, box):
        self.cnt_path = self.counter_label(box, color="#90caf9")
        self.cnt_leaf = self.counter_label(box, color="#a5d6a7")
        self.cnt_data = self.counter_label(box, color="#ffcc80")
        self.cnt_tot = self.counter_label(box)
        self.cnt_formula = self.counter_label(box, big=False, color="#a5d6a7",
                                              side="right")

    def generate_data(self):
        n, leaf_cap, fan, tpp = self.params
        pairs = set()
        while len(pairs) < n:
            a = A_VALUE if random.random() < 0.35 else random.choice(
                [x for x in range(1, 10) if x != A_VALUE])
            pairs.add((a, random.randint(1, 150)))
        tuples = [(a, b, random.randint(100, 999)) for a, b in pairs]
        random.shuffle(tuples)                       # unclustered: no order on disk
        self.blocks = [tuples[i:i + tpp] for i in range(0, n, tpp)]
        self.rid = {(t[0], t[1]): (bi, si)
                    for bi, blk in enumerate(self.blocks) for si, t in enumerate(blk)}

        # Bulk-load the B+ tree bottom-up. Entries and children are spread evenly
        # over the fewest nodes that hold them, so no node is left nearly empty.
        keys = sorted(self.rid)
        level = [{"keys": grp, "children": None, "min": grp[0]}
                 for grp in split_even(keys, leaf_cap)]
        self.levels = [level]
        while len(level) > 1:
            parents = []
            for kids in split_even(list(range(len(level))), fan):
                parents.append({"keys": [level[k]["min"] for k in kids[1:]],
                                "children": kids, "min": level[kids[0]]["min"]})
            level = parents
            self.levels.append(level)
        self.levels.reverse()                        # levels[0] = [root], last = leaves

    # ---------------------------------------------------------------- cost
    def expected(self):
        height = len(self.levels)
        leaves = self.levels[-1]
        start = 0
        while start < len(leaves) - 1 and leaves[start + 1]["min"] <= SEARCH_KEY:
            start += 1
        # leaves read: from the start leaf until one holds an entry past END_KEY
        last = start
        while last < len(leaves) - 1 and leaves[last]["keys"][-1] <= END_KEY:
            last += 1
        found = sorted(k for k in self.rid if SEARCH_KEY <= k <= END_KEY)
        blocks = [self.rid[k][0] for k in found]
        data = sum(1 for i, b in enumerate(blocks) if i == 0 or b != blocks[i - 1])
        return dict(height=height, extra=last - start, matches=len(found), data=data,
                    total=height + (last - start) + data)

    def total_cost(self):
        return self.path_reads + self.leaf_reads + self.data_reads

    def update_counters(self):
        e = self.exp
        self.cnt_path.config(text=f"Root → leaf: {self.path_reads}")
        self.cnt_leaf.config(text=f"Sibling leaves: {self.leaf_reads}")
        self.cnt_data.config(text=f"Data block reads: {self.data_reads}"
                                  + (f" ({self.reused} in memory)" if self.reused else ""))
        self.cnt_tot.config(text=f"Total I/O: {self.total_cost()}")
        self.cnt_formula.config(
            text=f"Expected = tree height + extra leaves + data block reads\n"
                 f"= {e['height']} + {e['extra']} + ({e['matches']} matches − "
                 f"{e['matches'] - e['data']} already in memory) = {e['total']}")
        self.canvas.itemconfig(self.result_title,
                               text=f"Output to user: C   ({len(self.results)} tuples)")

    # ------------------------------------------------------------- drawing
    def reset_scene(self):
        c = self.canvas
        c.delete("all")
        n, leaf_cap, fan, tpp = self.params
        self.path_reads = self.leaf_reads = self.data_reads = self.reused = 0
        self.mem_block = None        # the data block currently held in memory
        self.results = []
        self.exp = self.expected()

        c.create_text(20, 18, anchor="w", fill=TEXT, font=("Menlo", 15, "bold"),
                      text=f"SELECT C FROM R WHERE A = {A_VALUE} AND B BETWEEN "
                           f"{B_LOW} AND {B_HIGH}")
        c.create_text(20, 44, anchor="w", fill="#546e7a", font=("Helvetica", 12),
                      text=f"B+ tree index on R(A, B), {len(self.levels)} levels. "
                           f"Search for {fmt(SEARCH_KEY)}, then scan the leaves "
                           f"until an entry is past {fmt(END_KEY)}.")
        self.draw_tree()

        x0, y0, x1, y1 = DATA
        c.create_rectangle(x0 - 8, y0 - 30, x1 + 8, y1 + 6, outline="#90a4ae",
                           fill="#fafafa")
        c.create_text((x0 + x1) / 2, y0 - 16, fill=TEXT, font=("Helvetica", 13, "bold"),
                      text=f"Disk: data blocks of R(A, B, C), {len(self.blocks)} blocks "
                           f"(unclustered: tuples in no particular order)")
        ratio = page_ratio(tpp)
        self.data_pages = [
            self.draw_page(box, f"D{i + 1}", [f"{t[0]},{t[1]},{t[2]}" for t in blk]
                           + [""] * (tpp - len(blk)), DATA_FILL, f"d{i}")
            for i, (box, blk) in enumerate(zip(fit_grid(len(self.blocks), DATA, ratio, 5,
                                                        max_w=80), self.blocks))]
        # shrink the tuple text so "A,B,C" fits inside the cells
        for page in self.data_pages:
            x0c, _, x1c, _ = c.coords(page["cells"][0])
            for t in page["texts"]:
                if t is not None:
                    size = int(min(13, (x1c - x0c - 4) / (9 * 0.62)))
                    c.itemconfig(t, font=("Menlo", -size))

        x0, y0, x1, y1 = RESULT
        self.result_title = c.create_text(x0, y0 - 8, anchor="sw", fill=TEXT,
                                          font=("Helvetica", 13, "bold"))
        if self.result_list is None:
            self.result_list = tk.Listbox(self.root, font=("Menlo", 11), bg="white",
                                          fg=TEXT, activestyle="none",
                                          highlightthickness=1)
        self.result_list.delete(0, "end")
        c.create_window(x0, y0, anchor="nw", window=self.result_list,
                        width=x1 - x0, height=y1 - y0)
        self.update_counters()

    def draw_tree(self):
        c = self.canvas
        n, leaf_cap, fan, tpp = self.params
        x0, y0, x1, y1 = TREE
        leaves = self.levels[-1]
        nl = len(leaves)
        gap = 14 if nl < 20 else 8
        w = min(100, (x1 - x0 - gap * (nl - 1)) / nl)
        rh = 15 if w >= 40 else 11
        font = ("Menlo", -int(rh * 0.78))
        leaf_h = leaf_cap * rh + 6
        node_h = (fan - 1) * rh + 6
        nlev = len(self.levels)
        free = (y1 - y0) - leaf_h - (nlev - 1) * node_h
        vgap = free / (nlev - 1) if nlev > 1 else 0
        total_w = nl * w + (nl - 1) * gap
        lx0 = x0 + (x1 - x0 - total_w) / 2

        # x positions bottom-up: leaves evenly spread, parents centred on children
        centers = [[lx0 + i * (w + gap) + w / 2 for i in range(nl)]]
        for lev in range(nlev - 2, -1, -1):
            below = centers[0]
            centers.insert(0, [(below[nd["children"][0]] + below[nd["children"][-1]]) / 2
                               for nd in self.levels[lev]])
        ys, y = [], y0
        for lev in range(nlev):
            ys.append(y)
            y += node_h + vgap

        self.node_items = []
        for lev, level in enumerate(self.levels):
            is_leaf = lev == nlev - 1
            rows = leaf_cap if is_leaf else fan - 1
            items = []
            for i, nd in enumerate(level):
                cx, ty = centers[lev][i], ys[lev]
                nw = w if is_leaf else max(w, 46)
                box = (cx - nw / 2, ty, cx + nw / 2, ty + rows * rh + 6)
                rect = c.create_rectangle(box, fill=LEAF_FILL if is_leaf else NODE_FILL,
                                          outline="#546e7a", width=1)
                cells, texts = [], []
                for r in range(rows):
                    cy = ty + 3 + r * rh
                    cells.append(c.create_rectangle(box[0] + 3, cy, box[2] - 3, cy + rh,
                                                    fill=CELL, outline="#b0bec5"))
                    key = nd["keys"][r] if r < len(nd["keys"]) else None
                    texts.append(c.create_text(cx, cy + rh / 2, font=font, fill=TEXT,
                                               text=fmt(key) if key else ""))
                items.append({"rect": rect, "cells": cells, "texts": texts, "box": box,
                              "edges": []})
            self.node_items.append(items)
        if nlev > 1:
            c.create_text(self.node_items[0][0]["box"][2] + 6,
                          self.node_items[0][0]["box"][1] + 8, anchor="w", text="root",
                          fill="#78909c", font=("Helvetica", 11, "italic"))

        # child pointers
        for lev in range(nlev - 1):
            for i, nd in enumerate(self.levels[lev]):
                pb = self.node_items[lev][i]["box"]
                for k, ch in enumerate(nd["children"]):
                    cb = self.node_items[lev + 1][ch]["box"]
                    px = pb[0] + (pb[2] - pb[0]) * (k + 0.5) / len(nd["children"])
                    self.node_items[lev][i]["edges"].append(
                        c.create_line(px, pb[3], (cb[0] + cb[2]) / 2, cb[1],
                                      fill="#90a4ae", width=1))
        # sibling pointers between leaves
        self.sibling_arrows = []
        for i in range(nl - 1):
            a, b = self.node_items[-1][i]["box"], self.node_items[-1][i + 1]["box"]
            ym = a[1] + 6
            self.sibling_arrows.append(c.create_line(a[2], ym, b[0], ym, arrow="last",
                                                     fill="#78909c", width=1))

    # -------------------------------------------------------------- helpers
    def read_node(self, lev, i, kind):
        """Highlight a tree node being read from disk (one block read)."""
        c = self.canvas
        item = self.node_items[lev][i]
        c.itemconfig(item["rect"], outline=READ_OUTLINE, width=3, fill=CURRENT_FILL)
        if kind == "path":
            self.path_reads += 1
        else:
            self.leaf_reads += 1
        self.update_counters()
        yield READ_MS
        return item

    def done_node(self, item):
        self.canvas.itemconfig(item["rect"], outline="#546e7a", width=2,
                               fill=VISITED_FILL)

    def fetch(self, entry_cell, key):
        """Follow the record id of a matching leaf entry to its data block."""
        c = self.canvas
        bi, si = self.rid[key]
        page = self.data_pages[bi]
        ex0, ey0, ex1, ey1 = c.coords(entry_cell)
        tx0, ty0, tx1, ty1 = c.coords(page["cells"][si])
        arrow = c.create_line((ex0 + ex1) / 2, ey1, (tx0 + tx1) / 2, ty0, arrow="last",
                              fill=READ_OUTLINE, width=2, dash=(6, 3))
        if bi == self.mem_block:
            self.set_status(f"Leaf entry ({fmt(key)}) points to D{bi + 1}, slot {si + 1}: "
                            f"D{bi + 1} is still in memory from the previous match, "
                            f"so no I/O")
            yield KEY_MS
            c.itemconfig(page["cells"][si], fill=MATCH)
            self.reused += 1
            self.update_counters()
            yield READ_MS
        else:
            self.set_status(f"Leaf entry ({fmt(key)}) points to D{bi + 1}, slot {si + 1}: "
                            f"read that data block to get C")
            yield KEY_MS
            if self.mem_block is not None:      # the old block leaves memory
                c.itemconfig(self.data_pages[self.mem_block]["rect"], outline="#555",
                             width=1)
            c.itemconfig(page["rect"], outline=READ_OUTLINE, width=3, fill=DATA_READ)
            c.itemconfig(page["cells"][si], fill=MATCH)
            self.data_reads += 1
            self.mem_block = bi
            self.update_counters()
            yield READ_MS
        t = self.blocks[bi][si]
        rx0, ry0, rx1, ry1 = RESULT
        yield from self.move_ghost((tx0, ty0, tx1, ty1),
                                   (rx0 + 10, ry1 - 26, rx0 + 70, ry1 - 8), MATCH,
                                   frames=FETCH_FRAMES)
        self.results.append(t)
        self.result_list.insert("end", f"C = {t[2]}    (A={t[0]}, B={t[1]}, from D{bi + 1})")
        self.result_list.see("end")
        c.delete(arrow)
        # keep a green outline on the block while it stays in memory
        c.itemconfig(page["rect"], outline=IN_MEMORY, width=3)
        c.itemconfig(page["cells"][si], fill="#c8e6c9")
        self.update_counters()
        yield AFTER_IO_MS

    # ------------------------------------------------------------ algorithm
    def algorithm(self):
        c = self.canvas
        nlev = len(self.levels)
        # 1. root to leaf
        i = 0
        for lev in range(nlev - 1):
            nd = self.levels[lev][i]
            self.set_status(f"Read {'the root' if lev == 0 else 'an internal node'} "
                            f"(level {lev + 1}) and compare its keys with "
                            f"{fmt(SEARCH_KEY)}")
            item = yield from self.read_node(lev, i, "path")
            k = 0
            for r, key in enumerate(nd["keys"]):
                ge = SEARCH_KEY >= key
                c.itemconfig(item["cells"][r], fill=MATCH if ge else CMP)
                self.set_status(f"{fmt(SEARCH_KEY)} {'≥' if ge else '<'} {fmt(key)}"
                                + ("" if ge else "  →  stop: follow the pointer left "
                                                 "of this key"))
                yield KEY_MS
                if not ge:
                    break
                k = r + 1
            else:
                self.set_status(f"{fmt(SEARCH_KEY)} is ≥ every key here → follow the "
                                f"last pointer")
                yield KEY_MS
            for cell in item["cells"]:
                c.itemconfig(cell, fill=CELL)
            c.itemconfig(item["edges"][k], fill=READ_OUTLINE, width=3)
            yield KEY_MS
            self.done_node(item)
            i = nd["children"][k]

        # 2. scan leaves using sibling pointers
        leaves = self.levels[-1]
        self.set_status(f"Read the leaf where {fmt(SEARCH_KEY)} belongs")
        item = yield from self.read_node(nlev - 1, i, "path")
        started = False
        while True:
            stop = False
            for r, key in enumerate(leaves[i]["keys"]):
                cell = item["cells"][r]
                c.itemconfig(cell, fill=CMP)
                yield KEY_MS
                if key < SEARCH_KEY:
                    c.itemconfig(cell, fill=SKIP_FILL)
                    self.set_status(f"({fmt(key)}) < {fmt(SEARCH_KEY)}: before the range, "
                                    f"skip")
                    yield KEY_MS
                elif key <= END_KEY:
                    started = True
                    c.itemconfig(cell, fill=MATCH)
                    self.set_status(f"({fmt(key)}) matches A = {A_VALUE} and "
                                    f"{B_LOW} ≤ B ≤ {B_HIGH}")
                    yield KEY_MS
                    yield from self.fetch(cell, key)
                else:
                    c.itemconfig(cell, fill=STOP_FILL)
                    self.set_status(f"({fmt(key)}) is past {fmt(END_KEY)}: the scan "
                                    f"stops here")
                    yield READ_MS
                    stop = True
                    break
            self.done_node(item)
            if stop:
                break
            if i == len(leaves) - 1:
                self.set_status("Reached the last leaf: the scan stops")
                yield READ_MS
                break
            c.itemconfig(self.sibling_arrows[i], fill=READ_OUTLINE, width=3)
            self.set_status("End of this leaf: follow the sibling pointer to the "
                            "next leaf" + ("" if started else
                                           f" (the range may start there)"))
            yield KEY_MS
            i += 1
            item = yield from self.read_node(nlev - 1, i, "leaf")

    def done_message(self):
        return (f"Done: {self.total_cost()} block I/Os = {self.path_reads} root→leaf + "
                f"{self.leaf_reads} sibling leaves + {self.data_reads} data blocks "
                f"(expected {self.exp['total']}); {len(self.results)} tuples returned")


def main():
    root = tk.Tk()
    IndexScanApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
