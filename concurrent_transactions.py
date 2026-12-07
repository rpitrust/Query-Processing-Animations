#!/usr/bin/env python3
"""
Animated concurrent execution of transactions with interleaved operations.

Input (typed in the app, or picked from the examples menu):
    Database      x = 100, y = 50
    Transactions  T1: r(x) w(x = x - 10) r(y) w(y = y + 10) c
                  T2: r(x) w(x = x * 2) a
    Schedule      r1(x) r2(x) w1(x) w2(x) r1(y) w1(y) c1 a2

Meaning of the operations of transaction Ti:
    r(x)          read x from disk into Ti's memory
    w(x = expr)   compute expr from the values in Ti's memory and write the result
                  to x on disk  (w(x) alone writes back Ti's copy of x)
    c             commit: Ti's writes become permanent
    a             abort: Ti's writes are undone in reverse order by restoring the
                  values they overwrote (which can wipe out later writes of others)

The schedule must contain every operation exactly once and keep each transaction's
own order. The animation runs the schedule step by step and points out:
    * anomalies: lost update, dirty read, unrepeatable read, dirty write, and the
      effects of an abort (reads of aborted data, wiped-out writes)
    * the conflict (precedence) graph and whether the schedule is
      conflict-serializable (aborted transactions are left out)
    * the final database compared with every serial order of the transactions

Run:  python3 concurrent_transactions.py
"""

import ast
import itertools
import math
import re
import textwrap
import tkinter as tk
from tkinter import ttk

from anim_common import (AnimationApp, run_app, STEP_END, TEXT, CELL, CMP,
                         READ_OUTLINE)

MAX_TX, MAX_ITEMS = 5, 6
TX_COLORS = ["#1e88e5", "#e53935", "#2e7d32", "#8e24aa", "#ef6c00"]
TX_LIGHT = ["#bbdefb", "#ffcdd2", "#c8e6c9", "#e1bee7", "#ffe0b2"]
COMMIT_FILL, ABORT_FILL = "#a5d6a7", "#ef9a9a"
ANOMALY = "#c62828"

PRESETS = {
    "Lost update": (
        "x = 100",
        "T1: r(x) w(x = x - 10) c\n"
        "T2: r(x) w(x = x + 50) c",
        "r1(x) r2(x) w1(x) w2(x) c1 c2"),
    "Dirty read, then abort": (
        "x = 100, y = 50",
        "T1: r(x) w(x = x - 30) r(y) a\n"
        "T2: r(x) w(x = x * 2) c",
        "r1(x) w1(x) r2(x) w2(x) c2 r1(y) a1"),
    "Unrepeatable read": (
        "x = 100, y = 0, z = 0",
        "T1: r(x) w(y = x) r(x) w(z = x) c\n"
        "T2: r(x) w(x = x + 20) c",
        "r1(x) w1(y) r2(x) w2(x) c2 r1(x) w1(z) c1"),
    "Inconsistent total (dirty read)": (
        "x = 100, y = 50, s = 0",
        "T1: r(x) w(x = x - 10) r(y) w(y = y + 10) c\n"
        "T2: r(x) r(y) w(s = x + y) c",
        "r1(x) w1(x) r2(x) r2(y) w2(s) c2 r1(y) w1(y) c1"),
    "Not serializable (cycle)": (
        "x = 10, y = 20",
        "T1: r(x) w(y = x + 1) c\n"
        "T2: r(y) w(x = y + 1) c",
        "r1(x) r2(y) w1(y) w2(x) c1 c2"),
    "Serializable interleaving": (
        "x = 100, y = 50",
        "T1: r(x) w(x = x - 10) r(y) w(y = y + 10) c\n"
        "T2: r(x) w(x = x * 2) r(y) w(y = y * 2) c",
        "r1(x) w1(x) r2(x) w2(x) r1(y) w1(y) c1 r2(y) w2(y) c2"),
    "Three transactions": (
        "x = 10, y = 10, z = 10",
        "T1: r(x) w(x = x + 1) c\n"
        "T2: r(x) r(y) w(y = x + y) c\n"
        "T3: r(y) w(z = y * 2) c",
        "r1(x) r2(x) w1(x) c1 r3(y) r2(y) w2(y) c2 w3(z) c3"),
}


# ======================================================================
# Parsing
# ======================================================================
class ParseError(Exception):
    pass


ALLOWED_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name,
                 ast.Load, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
                 ast.USub, ast.UAdd)


def num(text):
    v = float(text)
    return int(v) if v.is_integer() else v


def fmt(v):
    if isinstance(v, float):
        if abs(v - round(v)) < 1e-9:
            return str(int(round(v)))
        return f"{v:.2f}".rstrip("0").rstrip(".")
    return str(v)


def db_text(db):
    return ", ".join(f"{k}={fmt(v)}" for k, v in db.items())


def parse_db(text):
    db = {}
    for part in re.split(r"[,;\n]", text):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"([A-Za-z_]\w*)\s*=\s*(-?\d+(?:\.\d+)?)", part)
        if not m:
            raise ParseError(f"Database: can't read '{part}' (write it like x = 100)")
        if m.group(1) in db:
            raise ParseError(f"Database: item {m.group(1)} is given twice")
        db[m.group(1)] = num(m.group(2))
    if not db:
        raise ParseError("Database: give at least one item, e.g. x = 100")
    if len(db) > MAX_ITEMS:
        raise ParseError(f"Database: at most {MAX_ITEMS} items")
    return db


def tokenize_ops(text, where):
    """Split '  r1(x) w(x = (x+y)/2), c ' into (kind, number or None, content)."""
    ops, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t,;":
            i += 1
            continue
        if ch not in "rwca":
            raise ParseError(f"{where}: unexpected '{text[i:i + 12].strip()}' "
                             f"(operations are r, w, c, a)")
        kind, i = ch, i + 1
        j = i
        while j < n and text[j].isdigit():
            j += 1
        number = int(text[i:j]) if j > i else None
        i = j
        k = i
        while k < n and text[k] == " ":
            k += 1
        content = None
        if k < n and text[k] == "(":
            depth, start = 0, k + 1
            while k < n:
                if text[k] == "(":
                    depth += 1
                elif text[k] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            if k >= n:
                raise ParseError(f"{where}: missing ')'")
            content = text[start:k].strip()
            i = k + 1
        if i < n and text[i] not in " \t,;":
            raise ParseError(f"{where}: unexpected '{text[i - 1:i + 10].strip()}'")
        ops.append((kind, number, content))
    return ops


def op_label(kind, number, item=None):
    """Short name of an operation in a schedule, e.g. r1(x), c2."""
    return f"{kind}{number}({item})" if item else f"{kind}{number}"


def parse_transactions(text, db):
    txns, seen = [], set()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ParseError("Transactions: write one per line, e.g. T1: r(x) w(x = x + 1) c")
    if len(lines) > MAX_TX:
        raise ParseError(f"Transactions: at most {MAX_TX}")
    for line in lines:
        m = re.fullmatch(r"[Tt](\d+)\s*:\s*(.*)", line)
        if not m:
            raise ParseError(f"Transactions: '{line[:20]}' should start like T1:")
        tid = int(m.group(1))
        if tid in seen:
            raise ParseError(f"Transactions: T{tid} is given twice")
        seen.add(tid)
        where = f"T{tid}"
        ops, read = [], set()
        tokens = tokenize_ops(m.group(2), where)
        if not tokens:
            raise ParseError(f"{where}: no operations")
        for pos, (kind, number, content) in enumerate(tokens):
            if number is not None and number != tid:
                raise ParseError(f"{where}: {kind}{number} belongs to T{number}")
            last = pos == len(tokens) - 1
            if kind in "ca":
                if content:
                    raise ParseError(f"{where}: {kind} takes no item")
                if not last:
                    raise ParseError(f"{where}: nothing may follow "
                                     f"{'commit' if kind == 'c' else 'abort'}")
                ops.append({"kind": kind})
                continue
            if last:
                raise ParseError(f"{where}: must end with c (commit) or a (abort)")
            if not content:
                raise ParseError(f"{where}: {kind}(...) needs an item, e.g. {kind}(x)")
            if kind == "r":
                if content not in db:
                    raise ParseError(f"{where}: r({content}): {content} is not in the "
                                     f"database")
                read.add(content)
                ops.append({"kind": "r", "item": content})
                continue
            body = content.replace(":=", "=")
            item, _, expr = body.partition("=")
            item, expr = item.strip(), expr.strip()
            if item not in db:
                raise ParseError(f"{where}: w({item}): {item} is not in the database")
            if not expr:
                if item not in read:
                    raise ParseError(f"{where}: w({item}) writes back T{tid}'s copy of "
                                     f"{item}, so read it first or give a value: "
                                     f"w({item} = ...)")
                expr = item
            try:
                tree = ast.parse(expr, mode="eval")
            except SyntaxError:
                raise ParseError(f"{where}: can't read the expression '{expr}'")
            for node in ast.walk(tree):
                if not isinstance(node, ALLOWED_NODES) or (
                        isinstance(node, ast.Constant)
                        and not isinstance(node.value, (int, float))):
                    raise ParseError(f"{where}: '{expr}' may only use numbers, items, "
                                     f"+ - * / // % and parentheses")
                if isinstance(node, ast.Name):
                    if node.id not in db:
                        raise ParseError(f"{where}: '{expr}' uses {node.id}, which is not "
                                         f"in the database")
                    if node.id not in read:
                        raise ParseError(f"{where}: '{expr}' uses {node.id} before T{tid} "
                                         f"reads it")
            ops.append({"kind": "w", "item": item, "expr": expr, "tree": tree})
        txns.append({"id": tid, "ops": ops})
    txns.sort(key=lambda t: t["id"])
    return txns


def parse_schedule(text, txns):
    tx = {t["id"]: t for t in txns}
    nxt = {t["id"]: 0 for t in txns}
    schedule = []
    tokens = tokenize_ops(text, "Schedule")
    for step, (kind, number, content) in enumerate(tokens, 1):
        where = f"Schedule step {step}"
        if number is None:
            raise ParseError(f"{where}: '{kind}' needs its transaction number, "
                             f"e.g. {kind}1" + ("(x)" if kind in "rw" else ""))
        if number not in tx:
            raise ParseError(f"{where}: there is no T{number}")
        ops = tx[number]["ops"]
        if nxt[number] >= len(ops):
            raise ParseError(f"{where}: T{number} has no operations left")
        expected = ops[nxt[number]]
        item = None
        if content:
            item = content.replace(":=", "=").partition("=")[0].strip()
        if kind != expected["kind"] or item != expected.get("item"):
            raise ParseError(f"{where}: T{number}'s next operation is "
                             f"{op_label(expected['kind'], number, expected.get('item'))}, "
                             f"not {op_label(kind, number, item)}")
        schedule.append((number, nxt[number]))
        nxt[number] += 1
    missing = [op_label(t["ops"][i]["kind"], tid, t["ops"][i].get("item"))
               for tid, t in tx.items() for i in range(nxt[tid], len(t["ops"]))]
    if missing:
        raise ParseError("Schedule: missing " + " ".join(missing[:6])
                         + (" ..." if len(missing) > 6 else ""))
    return schedule


def serial_schedule_text(txns):
    return " ".join(op_label(op["kind"], t["id"], op.get("item"))
                    for t in txns for op in t["ops"])


# ======================================================================
# Execution and analysis
# ======================================================================
def evaluate(node, env):
    if isinstance(node, ast.Expression):
        return evaluate(node.body, env)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        v = evaluate(node.operand, env)
        return -v if isinstance(node.op, ast.USub) else v
    a, b = evaluate(node.left, env), evaluate(node.right, env)
    op = node.op
    try:
        if isinstance(op, ast.Add):
            return a + b
        if isinstance(op, ast.Sub):
            return a - b
        if isinstance(op, ast.Mult):
            return a * b
        if isinstance(op, ast.Div):
            v = a / b
            return int(v) if float(v).is_integer() else v
        if isinstance(op, ast.FloorDiv):
            return a // b
        return a % b
    except ZeroDivisionError:
        raise ParseError("division by zero")


def substitute(expr, env):
    return re.sub(r"\b([A-Za-z_]\w*)\b",
                  lambda m: fmt(env[m.group(1)]) if m.group(1) in env else m.group(0),
                  expr)


def simulate(txns, schedule, db0):
    """Run a schedule. Returns per-step records plus the final state and analysis."""
    tx = {t["id"]: t for t in txns}
    disk = dict(db0)
    last_writer = {x: None for x in disk}
    status = {t: "active" for t in tx}
    local = {t: {} for t in tx}
    last_read = {t: {} for t in tx}      # item -> step of this txn's latest read
    writes = {x: [] for x in disk}       # item -> [(step, tid)]
    undo_log = {t: [] for t in tx}       # [(item, before, previous writer, value)]
    dirty = []                           # (reader, writer, item)
    history = []                         # (step, tid, kind, item)
    edges = {}                           # (from, to) -> [items]
    steps = []
    for s, (tid, oi) in enumerate(schedule):
        op = tx[tid]["ops"][oi]
        kind, x = op["kind"], op.get("item")
        rec = {"step": s, "tid": tid, "oi": oi, "kind": kind, "item": x,
               "anomalies": [], "new_edges": [], "undo": []}
        if kind in "rw":
            for (s2, t2, k2, x2) in history:
                if x2 == x and t2 != tid and "w" in (kind, k2):
                    items = edges.setdefault((t2, tid), [])
                    if x not in items:
                        items.append(x)
                        rec["new_edges"].append((t2, tid, x))
            history.append((s, tid, kind, x))

        if kind == "r":
            if x in last_read[tid]:
                others = [t2 for (s2, t2) in writes[x]
                          if s2 > last_read[tid][x] and t2 != tid]
                own = any(t2 == tid and s2 > last_read[tid][x] for (s2, t2) in writes[x])
                if others and not own:
                    rec["anomalies"].append((
                        "Unrepeatable read",
                        f"T{tid} reads {x} again and gets {fmt(disk[x])}; the first time "
                        f"it got {fmt(local[tid][x])}. T{others[-1]} wrote {x} in "
                        f"between."))
            w = last_writer[x]
            if w is not None and w != tid and status[w] == "active":
                rec["anomalies"].append((
                    "Dirty read",
                    f"T{tid} reads {x} = {fmt(disk[x])}, written by T{w}, which has "
                    f"not committed."))
                dirty.append((tid, w, x))
            local[tid][x] = disk[x]
            last_read[tid][x] = s
            rec["value"] = disk[x]

        elif kind == "w":
            env = local[tid]
            value = evaluate(op["tree"], env)
            rec["calc"] = (f"{x} = {substitute(op['expr'], env)} = {fmt(value)}"
                           if op["expr"] != x else f"{x} = {fmt(value)}")
            lost = []
            if x in last_read[tid]:
                lost = [t2 for (s2, t2) in writes[x]
                        if s2 > last_read[tid][x] and t2 != tid]
            if lost:
                rec["anomalies"].append((
                    "Lost update",
                    f"T{tid} writes {x} = {fmt(value)} from the {x} it read earlier, "
                    f"overwriting T{lost[-1]}'s update of {x}, which T{tid} never saw."))
            w = last_writer[x]
            if not lost and w is not None and w != tid and status[w] == "active":
                rec["anomalies"].append((
                    "Dirty write",
                    f"T{tid} overwrites {x}, which T{w} wrote but has not committed."))
            undo_log[tid].append((x, disk[x], last_writer[x], value))
            rec["before"], rec["value"] = disk[x], value
            disk[x] = value
            local[tid][x] = value
            last_writer[x] = tid
            writes[x].append((s, tid))

        elif kind == "c":
            status[tid] = "committed"
            for (r, w, item) in dirty:
                if r == tid and status[w] == "active":
                    rec["anomalies"].append((
                        "Commit after dirty read",
                        f"T{tid} commits although it read {item} from T{w}, which has "
                        f"not committed; if T{w} aborts, T{tid} cannot be undone."))

        else:  # abort
            status[tid] = "aborted"
            for (item, before, prev, wrote) in reversed(undo_log[tid]):
                current_writer = last_writer[item]
                wiped = current_writer if current_writer != tid else None
                rec["undo"].append((item, disk[item], before, wiped))
                if wiped is not None:
                    rec["anomalies"].append((
                        "Abort wipes out a write",
                        f"Undoing T{tid}'s write restores {item} = {fmt(before)}, wiping "
                        f"out T{wiped}'s later write ({item} = {fmt(disk[item])})."))
                disk[item] = before
                last_writer[item] = prev
            for (r, w, item) in dirty:
                if w == tid:
                    rec["anomalies"].append((
                        "Read of aborted data",
                        f"T{r} read {item} from T{tid}, which has now aborted: T{r} used "
                        f"a value that never really existed"
                        + (" and has already committed." if status[r] == "committed"
                           else ".")))
        rec["disk"] = dict(disk)
        rec["owner"] = dict(last_writer)
        rec["status"] = dict(status)
        rec["local"] = {t: dict(v) for t, v in local.items()}
        steps.append(rec)
    return {"steps": steps, "final": disk, "edges": edges, "status": status}


def conflict_analysis(txns, edges, status):
    """Cycle check on the committed transactions' precedence graph."""
    nodes = [t["id"] for t in txns if status[t["id"]] == "committed"]
    adj = {n: [b for (a, b) in edges if a == n and b in nodes] for n in nodes}
    indeg = {n: 0 for n in nodes}
    for n in nodes:
        for b in adj[n]:
            indeg[b] += 1
    order, ready = [], sorted(n for n in nodes if indeg[n] == 0)
    while ready:
        n = ready.pop(0)
        order.append(n)
        for b in adj[n]:
            indeg[b] -= 1
            if indeg[b] == 0:
                ready.append(b)
                ready.sort()
    if len(order) == len(nodes):
        return {"serializable": True, "order": order, "cycle": []}
    # Find a cycle among the nodes the sort could not place. Each of them still
    # has a predecessor among them, so walking backwards must repeat a node.
    left = [n for n in nodes if n not in order]
    path, seen, n = [], set(), left[0]
    while n not in seen:
        seen.add(n)
        path.append(n)
        n = next(a for a in left if n in adj[a])
    back = path[path.index(n):] + [n]        # n <- ... <- n
    return {"serializable": False, "order": [], "cycle": back[::-1]}


def serial_outcomes(txns, db0):
    """Final database for every serial order, grouped by outcome."""
    groups = {}
    for perm in itertools.permutations(txns):
        sched = [(t["id"], i) for t in perm for i in range(len(t["ops"]))]
        final = simulate(txns, sched, db0)["final"]
        key = tuple(round(float(final[k]), 9) for k in db0)
        groups.setdefault(key, {"final": final, "orders": []})["orders"].append(
            [t["id"] for t in perm])
    return list(groups.values())


def same_db(a, b):
    return all(abs(float(a[k]) - float(b[k])) < 1e-9 for k in a)


# ======================================================================
# Animation
# ======================================================================
DISK = (28, 52, 330, 250)
TXN = (370, 52, 1180, 250)
SCHED = (28, 300, 1180, 340)
LOG = (28, 392, 560, 600)
GRAPH = (590, 392, 870, 600)
SERIAL = (900, 392, 1180, 600)

STEP_MS = 450
MOVE_FRAMES = 14
ANOMALY_MS = 1600
END_MS = 400


class ConcurrentTxnApp(AnimationApp):
    TITLE = "Concurrent transactions — interleaved execution"
    CANVAS_H = 612
    HAS_STEPS = True         # Step runs one schedule operation at a time

    def __init__(self, root):
        self.log = None
        self.log_entries = []    # (text, colour, kind) with kind op / graph / anomaly
        self.loaded_text = None
        self.data = None
        super().__init__(root)
        self.newdata_btn.config(text="Load ↻")

    # ------------------------------------------------------------------ UI
    def build_params(self, bar):
        box = ttk.Frame(bar)
        box.pack(side="left", fill="x", expand=True)
        ttk.Label(box, text="Example").grid(row=0, column=0, sticky="w")
        self.preset_var = tk.StringVar(value=next(iter(PRESETS)))
        self.preset_box = ttk.Combobox(box, textvariable=self.preset_var, width=30,
                                       values=list(PRESETS), state="readonly")
        self.preset_box.grid(row=0, column=1, sticky="w", padx=4)
        self.preset_box.bind("<<ComboboxSelected>>", lambda e: self.load_preset())
        ttk.Label(box, text="Database").grid(row=0, column=2, sticky="e", padx=(14, 4))
        self.db_entry = ttk.Entry(box, width=40, font=("Menlo", 12))
        self.db_entry.grid(row=0, column=3, sticky="w")
        self.serial_btn = ttk.Button(box, text="Serial schedule",
                                     command=self.fill_serial)
        self.serial_btn.grid(row=0, column=4, sticky="w", padx=8)
        shows = ttk.Frame(box)
        shows.grid(row=0, column=5, sticky="w", padx=(8, 0))
        self.show_graph_var = tk.BooleanVar(value=True)
        self.show_anom_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(shows, text="Show conflict graph", variable=self.show_graph_var,
                        command=self.apply_toggles).pack(side="left")
        ttk.Checkbutton(shows, text="Show anomalies", variable=self.show_anom_var,
                        command=self.apply_toggles).pack(side="left", padx=(8, 0))
        ttk.Label(box, text="Transactions").grid(row=1, column=0, sticky="nw", pady=4)
        self.tx_text = tk.Text(box, width=92, height=3, font=("Menlo", 12),
                               undo=True, wrap="none")
        self.tx_text.grid(row=1, column=1, columnspan=5, sticky="we", pady=4, padx=4)
        ttk.Label(box, text="Schedule").grid(row=2, column=0, sticky="w")
        self.sched_entry = ttk.Entry(box, width=92, font=("Menlo", 12))
        self.sched_entry.grid(row=2, column=1, columnspan=5, sticky="we", padx=4)
        self.load_preset(reload=False)

    def build_counters(self, box):
        self.cnt_step = self.counter_label(box)
        self.cnt_r = self.counter_label(box, color="#90caf9")
        self.cnt_w = self.counter_label(box, color="#ffcc80")
        self.cnt_anom = self.counter_label(box, color="#ef9a9a")
        self.cnt_formula = self.counter_label(box, big=False, color="#a5d6a7",
                                              side="right")

    def set_text(self, db, txt, sched):
        self.db_entry.delete(0, "end")
        self.db_entry.insert(0, db)
        self.tx_text.delete("1.0", "end")
        self.tx_text.insert("1.0", txt)
        self.sched_entry.delete(0, "end")
        self.sched_entry.insert(0, sched)

    def current_text(self):
        return (self.db_entry.get(), self.tx_text.get("1.0", "end").strip(),
                self.sched_entry.get())

    def load_preset(self, reload=True):
        if self.running:
            return
        self.set_text(*PRESETS[self.preset_var.get()])
        if reload:
            self.new_data()

    def fill_serial(self):
        if self.running:
            return
        try:
            db = parse_db(self.db_entry.get())
            txns = parse_transactions(self.tx_text.get("1.0", "end"), db)
        except ParseError as e:
            self.set_status(f"⚠ {e}")
            return
        self.sched_entry.delete(0, "end")
        self.sched_entry.insert(0, serial_schedule_text(txns))
        self.new_data()

    def set_inputs_enabled(self, enabled):
        super().set_inputs_enabled(enabled)
        state = "normal" if enabled else "disabled"
        for w in (self.db_entry, self.sched_entry, self.serial_btn, self.tx_text):
            w.config(state=state)
        self.preset_box.config(state="readonly" if enabled else "disabled")

    # --------------------------------------------------------- data/load
    def new_data(self):
        if self.running:
            return
        db_t, tx_t, sched_t = self.current_text()
        try:
            db = parse_db(db_t)
            txns = parse_transactions(tx_t, db)
            schedule = parse_schedule(sched_t, txns)
            run = simulate(txns, schedule, db)
            serial = serial_outcomes(txns, db)
        except ParseError as e:
            self.set_status(f"⚠ {e}")
            if self.data is None:
                self.canvas.delete("all")
            return False
        self.params = self.read_params()
        self.loaded_text = (db_t, tx_t, sched_t)
        self.data = {"db": db, "txns": txns, "schedule": schedule, "run": run,
                     "serial": serial,
                     "conflict": conflict_analysis(txns, run["edges"], run["status"])}
        self.reset_scene()
        self.set_status("Ready — press Start")
        return True

    def start(self, step=False):
        if self.running:
            self.stop()
        if self.current_text() != self.loaded_text and not self.new_data():
            return
        if self.data is None:
            return
        super().start(step)

    # ------------------------------------------------------------ toggles
    @property
    def show_graph(self):
        return self.show_graph_var.get()

    @property
    def show_anom(self):
        return self.show_anom_var.get()

    def apply_toggles(self):
        """Show or hide the conflict graph and the anomalies right away."""
        if self.data is None:
            return
        self.canvas.itemconfigure("anom", state="normal" if self.show_anom else "hidden")
        self.refill_log()
        self.draw_graph(highlight_cycle=self.cycle_shown)
        self.update_counters()

    # ------------------------------------------------------------- drawing
    def frame(self, region, title):
        x0, y0, x1, y1 = region
        self.canvas.create_rectangle(x0 - 8, y0 - 30, x1 + 8, y1 + 6, outline="#90a4ae",
                                     fill="#fafafa")
        return self.canvas.create_text((x0 + x1) / 2, y0 - 16, text=title, fill=TEXT,
                                       font=("Helvetica", 13, "bold"))

    def tx_index(self, tid):
        return [t["id"] for t in self.data["txns"]].index(tid) % len(TX_COLORS)

    def color(self, tid):
        return TX_COLORS[self.tx_index(tid)]

    def light(self, tid):
        return TX_LIGHT[self.tx_index(tid)]

    def reset_scene(self):
        c = self.canvas
        c.delete("all")
        if self.data is None:
            return
        d = self.data
        self.reads = self.writes = self.anomalies = 0
        self.step_no = 0
        self.disk_now = dict(d["db"])
        self.owner_now = {x: None for x in d["db"]}
        self.status_now = {t["id"]: "active" for t in d["txns"]}
        self.edges_now = {}

        # Database on disk
        self.frame(DISK, "Database on disk")
        x0, y0, x1, y1 = DISK
        items = list(d["db"])
        rh = min(34, (y1 - y0) / len(items))
        self.rows = {}
        for i, x in enumerate(items):
            y = y0 + i * rh
            c.create_text(x0 + 18, y + rh / 2, text=x, fill=TEXT,
                          font=("Menlo", 15, "bold"))
            box = (x0 + 44, y + 3, x0 + 140, y + rh - 3)
            rect = c.create_rectangle(box, fill=CELL, outline="#78909c")
            val = c.create_text((box[0] + box[2]) / 2, y + rh / 2, fill=TEXT,
                                text=fmt(d["db"][x]), font=("Menlo", 14, "bold"))
            owner = c.create_text(x0 + 150, y + rh / 2, anchor="w", fill="#757575",
                                  text="initial value", font=("Helvetica", 11))
            self.rows[x] = {"box": box, "rect": rect, "val": val, "owner": owner}

        # Transactions: operations in their own order, and their memory
        self.frame(TXN, "Transactions: their operations in order, and each one's memory")
        x0, y0, x1, y1 = TXN
        lh = min(40, (y1 - y0) / len(d["txns"]))
        self.lanes, self.chips = {}, {}
        chip_x0, chip_x1, mem_x0 = x0 + 66, x1 - 196, x1 - 186
        for i, t in enumerate(d["txns"]):
            tid, y = t["id"], y0 + i * lh
            label_box = (x0, y + 3, x0 + 58, y + lh - 3)
            lrect = c.create_rectangle(label_box, fill=self.light(tid),
                                       outline=self.color(tid), width=2)
            ltext = c.create_text((label_box[0] + label_box[2]) / 2, y + lh / 2,
                                  text=f"T{tid}", fill=self.color(tid),
                                  font=("Helvetica", 14, "bold"))
            labels = [self.chip_text(op) for op in t["ops"]]
            widths = [len(s) * 7.2 + 14 for s in labels]
            gap = 5
            total = sum(widths) + gap * (len(widths) - 1)
            k = min(1.0, (chip_x1 - chip_x0) / total)
            font = ("Menlo", max(7, int(11 * k)))
            cx = chip_x0
            for oi, (s, w) in enumerate(zip(labels, widths)):
                w *= k
                rect = c.create_rectangle(cx, y + 6, cx + w, y + lh - 6, fill=CELL,
                                          outline="#90a4ae")
                txt = c.create_text(cx + w / 2, y + lh / 2, text=s, fill=TEXT, font=font)
                self.chips[(tid, oi)] = (rect, txt)
                cx += w + gap * k
            mem_box = (mem_x0, y + 4, x1, y + lh - 4)
            c.create_rectangle(mem_box, fill="#fffde7", outline="#bcaaa4")
            mem = c.create_text(mem_box[0] + 6, y + lh / 2, anchor="w", fill=TEXT,
                                text="memory: (empty)", font=("Menlo", 11),
                                width=mem_box[2] - mem_box[0] - 8)
            self.lanes[tid] = {"label": lrect, "ltext": ltext, "mem": mem,
                               "mem_box": mem_box}

        # Schedule
        self.frame(SCHED, "Schedule: the interleaved execution, one step at a time")
        x0, y0, x1, y1 = SCHED
        n = len(d["schedule"])
        gap = 4
        w = min(84, (x1 - x0 - gap * (n - 1)) / n)
        size = 12 if w >= 52 else 10 if w >= 38 else 8
        self.sched_chips = []
        for s, (tid, oi) in enumerate(d["schedule"]):
            op = d["txns"][[t["id"] for t in d["txns"]].index(tid)]["ops"][oi]
            bx = x0 + s * (w + gap)
            rect = c.create_rectangle(bx, y0, bx + w, y1, fill=CELL,
                                      outline=self.color(tid), width=2)
            c.create_text(bx + w / 2, (y0 + y1) / 2, fill=self.color(tid),
                          text=op_label(op["kind"], tid, op.get("item")),
                          font=("Menlo", size, "bold"))
            self.sched_chips.append({"rect": rect, "box": (bx, y0, bx + w, y1)})

        # Log of what happened
        self.frame(LOG, "What happened")
        if self.log is None:
            self.log = tk.Listbox(self.root, font=("Menlo", 11), bg="white", fg=TEXT,
                                  activestyle="none", highlightthickness=1)
        self.log.delete(0, "end")
        self.log_entries = []
        self.cycle_shown = ()
        c.create_window(LOG[0], LOG[1], anchor="nw", window=self.log,
                        width=LOG[2] - LOG[0], height=LOG[3] - LOG[1])

        # Conflict graph
        self.frame(GRAPH, "Conflict graph")
        self.graph_verdict = None
        self.draw_graph()

        # Serial executions
        self.frame(SERIAL, "Serial executions")
        self.draw_serial(final=False)
        self.update_counters()

    @staticmethod
    def chip_text(op):
        if op["kind"] == "r":
            return f"r({op['item']})"
        if op["kind"] == "w":
            return (f"w({op['item']} = {op['expr']})" if op["expr"] != op["item"]
                    else f"w({op['item']})")
        return "commit" if op["kind"] == "c" else "abort"

    def node_positions(self):
        x0, y0, x1, y1 = GRAPH
        ids = [t["id"] for t in self.data["txns"]]
        cx, cy = (x0 + x1) / 2, y0 + 80
        if len(ids) == 1:
            return {ids[0]: (cx, cy)}
        if len(ids) == 2:
            return {ids[0]: (cx - 70, cy), ids[1]: (cx + 70, cy)}
        r = 68
        return {tid: (cx + r * math.cos(-math.pi / 2 + 2 * math.pi * i / len(ids)),
                      cy + r * math.sin(-math.pi / 2 + 2 * math.pi * i / len(ids)))
                for i, tid in enumerate(ids)}

    def draw_graph(self, highlight_cycle=()):
        c = self.canvas
        c.delete("graph")
        if not self.show_graph:
            x0, y0, x1, y1 = GRAPH
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="(hidden)", fill="#9e9e9e",
                          font=("Helvetica", 12, "italic"), tags="graph")
            return
        pos = self.node_positions()
        nr = 17
        cyc = set(zip(highlight_cycle, highlight_cycle[1:]))
        for (a, b), items in self.edges_now.items():
            (ax, ay), (bx, by) = pos[a], pos[b]
            dx, dy = bx - ax, by - ay
            dist = math.hypot(dx, dy) or 1
            ux, uy = dx / dist, dy / dist
            px, py = -uy, ux
            bend = 16 if (b, a) in self.edges_now else 0
            sx, sy = ax + ux * nr + px * bend * 0.4, ay + uy * nr + py * bend * 0.4
            ex, ey = bx - ux * nr + px * bend * 0.4, by - uy * nr + py * bend * 0.4
            mx, my = (ax + bx) / 2 + px * bend, (ay + by) / 2 + py * bend
            gone = self.status_now[a] == "aborted" or self.status_now[b] == "aborted"
            col = ANOMALY if (a, b) in cyc else ("#bdbdbd" if gone else "#455a64")
            c.create_line(sx, sy, mx, my, ex, ey, smooth=True, arrow="last",
                          width=3 if (a, b) in cyc else 2, fill=col, tags="graph")
            c.create_text(mx + px * 10, my + py * 10, text=",".join(items), fill=col,
                          font=("Menlo", 11, "bold"), tags="graph")
        for tid, (x, y) in pos.items():
            st = self.status_now[tid]
            fill = {"active": self.light(tid), "committed": self.light(tid),
                    "aborted": "#eeeeee"}[st]
            c.create_oval(x - nr, y - nr, x + nr, y + nr, fill=fill, tags="graph",
                          outline="#bdbdbd" if st == "aborted" else self.color(tid),
                          width=2, dash=(3, 2) if st == "aborted" else ())
            c.create_text(x, y, text=f"T{tid}", tags="graph",
                          fill="#9e9e9e" if st == "aborted" else self.color(tid),
                          font=("Helvetica", 12, "bold"))
        x0, y0, x1, y1 = GRAPH
        if self.graph_verdict:
            text, col = self.graph_verdict
        else:
            text, col = ("An edge Ti → Tj means an operation of Ti comes before a "
                         "conflicting operation of Tj on the same item.", "#757575")
        c.create_text((x0 + x1) / 2, y1 - 30, text=text, fill=col, width=x1 - x0,
                      justify="center", font=("Helvetica", 11), tags="graph")

    def draw_serial(self, final):
        c = self.canvas
        c.delete("serial")
        d = self.data
        x0, y0, x1, y1 = SERIAL
        groups = list(d["serial"])
        match = None
        if final:
            for g in groups:
                if same_db(g["final"], d["run"]["final"]):
                    match = g
            if match:
                groups.remove(match)
                groups.insert(0, match)
        y = y0 + 2
        shown = 0
        for g in groups:
            if y > y1 - (64 if final else 30):
                c.create_text(x0, y, anchor="nw", fill="#757575", tags="serial",
                              font=("Helvetica", 10),
                              text=f"… {len(groups) - shown} more outcomes")
                break
            orders = ["→".join(f"T{t}" for t in o) for o in g["orders"]]
            more = f"  +{len(orders) - 2}" if len(orders) > 2 else ""
            hit = g is match
            col = "#2e7d32" if hit else TEXT
            c.create_text(x0, y, anchor="nw", fill=col, tags="serial",
                          font=("Menlo", 10, "bold"), text=", ".join(orders[:2]) + more)
            c.create_text(x0 + 8, y + 15, anchor="nw", fill=col, tags="serial",
                          font=("Menlo", 11), text=db_text(g["final"]),
                          width=x1 - x0 - 8)
            if hit:
                c.create_rectangle(x0 - 4, y - 2, x1 + 2, y + 32, outline="#2e7d32",
                                   width=2, tags="serial")
            y += 38
            shown += 1
        if final:
            yb = y1 - 52
            c.create_line(x0, yb - 4, x1, yb - 4, fill="#b0bec5", tags="serial")
            c.create_text(x0, yb, anchor="nw", fill=TEXT, tags="serial",
                          font=("Menlo", 11, "bold"),
                          text="This schedule: " + db_text(d["run"]["final"]),
                          width=x1 - x0)
            c.create_text(x0, yb + 32, anchor="nw", tags="serial",
                          font=("Helvetica", 11, "bold"),
                          fill="#2e7d32" if match else ANOMALY,
                          text=("Same result as a serial order ✓" if match else
                                "No serial order gives this result ✗"))

    def update_counters(self):
        if self.data is None:
            return
        n = len(self.data["schedule"])
        self.cnt_step.config(text=f"Step {self.step_no} / {n}")
        self.cnt_r.config(text=f"Reads: {self.reads}")
        self.cnt_w.config(text=f"Writes: {self.writes}")
        self.cnt_anom.config(text=f"Anomalies: {self.anomalies}" if self.show_anom
                             else "")
        self.cnt_formula.config(text=f"Database now: {db_text(self.disk_now)}")

    # -------------------------------------------------------------- helpers
    def show_disk(self, x, flash=None):
        c = self.canvas
        row = self.rows[x]
        c.itemconfig(row["val"], text=fmt(self.disk_now[x]))
        w = self.owner_now[x]
        if w is None:
            c.itemconfig(row["owner"], text="initial value", fill="#757575")
        else:
            st = self.status_now[w]
            c.itemconfig(row["owner"], fill=self.color(w),
                         text=f"by T{w}" + {"active": " (not committed)",
                                             "committed": " ✓ committed",
                                             "aborted": " (aborted)"}[st])
        if flash:
            c.itemconfig(row["rect"], fill=flash)

    def show_memory(self, tid, local):
        mem = local[tid]
        self.canvas.itemconfig(self.lanes[tid]["mem"],
                               text="memory: " + ("  ".join(f"{k}={fmt(v)}"
                                                            for k, v in mem.items())
                                                  or "(empty)"))

    def log_line(self, text, color=TEXT, kind="op"):
        """Add a line to the log (shown unless its kind is switched off)."""
        self.log_entries.append((text, color, kind))
        if self.visible(kind):
            self.insert_log(text, color)
            self.log.see("end")

    def visible(self, kind):
        return ((kind != "graph" or self.show_graph)
                and (kind != "anomaly" or self.show_anom))

    def insert_log(self, text, color):
        """Insert one entry, wrapping long ones onto indented lines."""
        indent = " " * (len(text) - len(text.lstrip()) + 2)
        for line in textwrap.wrap(text, width=70, subsequent_indent=indent) or [""]:
            self.log.insert("end", line)
            self.log.itemconfig("end", fg=color)

    def refill_log(self):
        self.log.delete(0, "end")
        for text, color, kind in self.log_entries:
            if self.visible(kind):
                self.insert_log(text, color)
        self.log.see("end")

    # ------------------------------------------------------------ algorithm
    def algorithm(self):
        c = self.canvas
        d = self.data
        for rec in d["run"]["steps"]:
            s, tid, oi, kind, x = rec["step"], rec["tid"], rec["oi"], rec["kind"], rec["item"]
            self.step_no = s + 1
            chip = self.sched_chips[s]
            c.itemconfig(chip["rect"], fill=CMP, outline=READ_OUTLINE, width=3)
            trect, _ = self.chips[(tid, oi)]
            c.itemconfig(trect, fill=CMP, outline=READ_OUTLINE, width=2)
            name = op_label(kind, tid, x)
            lane = self.lanes[tid]

            if kind == "r":
                self.set_status(f"{name}: T{tid} reads {x} = {fmt(rec['value'])} from "
                                f"disk into its memory")
                yield from self.move_ghost(self.rows[x]["box"], lane["mem_box"],
                                           self.light(tid), frames=MOVE_FRAMES)
                self.reads += 1
                self.show_memory(tid, rec["local"])
                self.log_line(f"{s + 1:>2}. {name}: T{tid} reads {x} = "
                              f"{fmt(rec['value'])}")
            elif kind == "w":
                self.set_status(f"{name}: T{tid} computes {rec['calc']} and writes it "
                                f"to disk")
                yield STEP_MS
                yield from self.move_ghost(lane["mem_box"], self.rows[x]["box"],
                                           self.light(tid), frames=MOVE_FRAMES)
                self.writes += 1
                self.disk_now[x] = rec["value"]
                self.owner_now[x] = tid
                self.show_disk(x, flash=self.light(tid))
                self.show_memory(tid, rec["local"])
                self.log_line(f"{s + 1:>2}. {name}: {rec['calc']}  (disk: {x} was "
                              f"{fmt(rec['before'])})")
            elif kind == "c":
                self.set_status(f"{name}: T{tid} commits; its writes are permanent")
                self.status_now[tid] = "committed"
                c.itemconfig(lane["label"], fill=COMMIT_FILL)
                c.itemconfig(lane["ltext"], text=f"T{tid} ✓")
                for item in self.rows:
                    self.show_disk(item)
                self.log_line(f"{s + 1:>2}. {name}: T{tid} commits", "#2e7d32")
            else:
                self.set_status(f"{name}: T{tid} aborts; its writes are undone in "
                                f"reverse order")
                self.status_now[tid] = "aborted"
                c.itemconfig(lane["label"], fill=ABORT_FILL)
                c.itemconfig(lane["ltext"], text=f"T{tid} ✗")
                self.log_line(f"{s + 1:>2}. {name}: T{tid} aborts", ANOMALY)
                if not rec["undo"]:
                    self.log_line("     (it wrote nothing, so nothing to undo)", "#757575")
                for (item, current, before, wiped) in rec["undo"]:
                    self.set_status(f"Undo T{tid}'s write of {item}: restore {item} = "
                                    f"{fmt(before)}")
                    yield STEP_MS
                    yield from self.move_ghost(lane["mem_box"], self.rows[item]["box"],
                                               ABORT_FILL, frames=MOVE_FRAMES)
                    self.disk_now[item] = before
                    self.owner_now[item] = rec["owner"][item]
                    self.show_disk(item, flash=ABORT_FILL)
                    self.log_line(f"     undo: {item} = {fmt(current)} → {fmt(before)}",
                                  "#757575")
                for item in self.rows:
                    self.show_disk(item)
            yield STEP_MS

            if rec["new_edges"]:
                for (a, b, item) in rec["new_edges"]:
                    self.edges_now.setdefault((a, b), []).append(item)
                    self.log_line(f"     conflict on {item}: edge T{a} → T{b}", "#455a64",
                                  kind="graph")
                self.draw_graph()
            elif kind in "ca":
                self.draw_graph()

            for (title, text) in rec["anomalies"]:
                self.anomalies += 1
                bx0, by0, bx1, by1 = chip["box"]
                mx = (bx0 + bx1) / 2
                state = "normal" if self.show_anom else "hidden"
                c.create_oval(mx - 8, by1 + 4, mx + 8, by1 + 20, fill=ANOMALY,
                              outline="", tags="anom", state=state)
                c.create_text(mx, by1 + 12, text="!", fill="white", tags="anom",
                              font=("Helvetica", 11, "bold"), state=state)
                self.log_line(f"  ⚠ {title}: {text}", ANOMALY, kind="anomaly")
                self.update_counters()
                if self.show_anom:
                    self.set_status(f"⚠ {title}: {text}")
                    yield ANOMALY_MS

            c.itemconfig(chip["rect"], fill=self.light(tid), outline=self.color(tid),
                         width=2)
            c.itemconfig(trect, fill=self.light(tid), outline="#90a4ae", width=1)
            for item in self.rows:
                c.itemconfig(self.rows[item]["rect"], fill=CELL)
            self.update_counters()
            yield STEP_END

        # Final analysis
        conf = d["conflict"]
        aborted = [f"T{t}" for t, st in d["run"]["status"].items() if st == "aborted"]
        note = f" ({', '.join(aborted)} aborted: left out)" if aborted else ""
        if conf["serializable"]:
            order = " → ".join(f"T{t}" for t in conf["order"]) or "nothing committed"
            match = any(same_db(g["final"], d["run"]["final"]) for g in d["serial"])
            if match:
                self.graph_verdict = (f"No cycle: conflict-serializable, equivalent to "
                                      f"{order}{note}", "#2e7d32")
            else:
                self.graph_verdict = (f"No cycle among committed transactions{note}, "
                                      f"but undoing an abort changed data others had "
                                      f"used, so the result matches no serial order",
                                      "#ef6c00")
            self.draw_graph()
        else:
            cyc = " → ".join(f"T{t}" for t in conf["cycle"])
            self.graph_verdict = (f"Cycle {cyc}: not conflict-serializable{note}",
                                  ANOMALY)
            self.cycle_shown = tuple(conf["cycle"])
            self.draw_graph(highlight_cycle=self.cycle_shown)
        self.draw_serial(final=True)
        yield END_MS

    def done_message(self):
        d = self.data
        match = any(same_db(g["final"], d["run"]["final"]) for g in d["serial"])
        parts = [f"Done: final database {db_text(d['run']['final'])}"]
        if self.show_anom:
            parts.append(f"{self.anomalies} anomal"
                         f"{'y' if self.anomalies == 1 else 'ies'}")
        if self.show_graph:
            parts.append("conflict-serializable" if d["conflict"]["serializable"]
                         else "not conflict-serializable")
        parts.append(f"{'matches' if match else 'matches no'} serial order")
        return "; ".join(parts)


def main():
    run_app(ConcurrentTxnApp)


if __name__ == "__main__":
    main()
