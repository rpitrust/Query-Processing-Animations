# Query Processing Animations

Tkinter animations that show the disk I/O cost of database query processing algorithms.
Each one shows blocks moving between disk and memory, with a live cost counter at the bottom.
You can adjust the relation sizes and memory, change the speed, and pause or stop the animation.

| Script | What it shows |
| --- | --- |
| `block_nested_loop_join.py` | Block nested loop join of R (outer) and S (inner). M−1 blocks of R are joined with all of S, read one block at a time. Cost: B(R) + ⌈B(R)/(M−1)⌉·B(S). |
| `external_sort.py` | Multi-pass external merge sort. Pass 1 makes sorted runs using M1 blocks. Later passes merge M2 runs at a time until the relation is sorted. Cost: B(R)·(2·passes − 1). |
| `hash_join.py` | Partitioned (Grace) hash join. Phase 1 hashes R and then S into M−1 buckets on disk, using 1 input buffer and M−1 bucket buffers. Phase 2 reads each bucket R_i into memory as a hash table and looks up each tuple of S_i. Textbook cost: 3·(B(R)+B(S)). The exact count for the data on screen is shown too, including partly filled bucket blocks, skipped empty buckets and buckets too big for memory. |
| `index_scan.py` | B+ tree index scan for `SELECT C FROM R WHERE A = 5 AND B BETWEEN 5 AND 100`, using an unclustered index on R(A, B). It searches from the root down to the leaf for (5, 5), scans the leaves along sibling pointers until it passes (5, 100), and reads each matching tuple's data block. Cost: tree height + extra leaves + matching tuples. |
| `concurrent_transactions.py` | Transactions made of `r(x)`, `w(x = expression)`, commit and abort, run in an interleaved schedule that you type or pick from examples. The database and each transaction's memory change step by step. Anomalies are named as they happen: lost update, dirty read, unrepeatable read, dirty write, and the effects of an abort. A conflict graph shows whether the schedule is conflict-serializable, and the final database is compared with every serial order. |
| `pipelined_query_plan.py` | Pipelined plan: σ (M=1) → block nested loop join (M=3) → external sort (M=3) → user. Shows the disk cost of each operator and the total. Passing tuples between operators costs no I/O. |

`anim_common.py` holds the shared parts: the controls, speed and pause/stop handling, and block drawing.

## Running

Requires Python 3 with Tkinter (included in standard Python installs).

```bash
python3 block_nested_loop_join.py
python3 concurrent_transactions.py
python3 external_sort.py
python3 hash_join.py
python3 index_scan.py
python3 pipelined_query_plan.py
```

### Making them larger

The picture scales to fit the window, so it can be enlarged for a projector:

- Drag the window corner or use full screen.
- Use the **Size −** and **Size +** buttons, or ⌘+ / ⌘− (Ctrl on Windows and Linux). ⌘0 returns to the normal size.
- Start at a larger size with `--scale`, for example `python3 hash_join.py --scale 1.5`.

## Conventions

- The buffer that collects an operator's output (join results, merged sort output) is kept separate and not counted in M. The hash join's bucket buffers are the exception: they are part of M.
- The final output (to the user) is not counted as a disk write.

## License and credits

These animations were written by Claude, an AI model made by Anthropic. Anyone may use,
copy, modify and share them under the [MIT License](LICENSE). They are provided **as is**,
without any guarantee that they are correct or suitable for any purpose.
