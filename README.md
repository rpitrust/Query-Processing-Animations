# Query Processing Animations

Tkinter animations that show the disk I/O cost of database query processing algorithms.
Each one shows blocks moving between disk and memory, with a live cost counter at the bottom.
You can adjust the relation sizes and memory, change the speed, and pause or stop the animation.

| Script | What it shows |
| --- | --- |
| `block_nested_loop_join.py` | Block nested loop join of R (outer) and S (inner). M−1 blocks of R are joined with all of S, read one block at a time. Cost: B(R) + ⌈B(R)/(M−1)⌉·B(S). |
| `external_sort.py` | Multi-pass external merge sort. Pass 1 makes sorted runs using M1 blocks. Later passes merge M2 runs at a time until the relation is sorted. Cost: B(R)·(2·passes − 1). |
| `pipelined_query_plan.py` | Pipelined plan: σ (M=1) → block nested loop join (M=3) → external sort (M=3) → user. Shows the disk cost of each operator and the total. Passing tuples between operators costs no I/O. |

`anim_common.py` holds the shared parts: the controls, speed and pause/stop handling, and block drawing.

## Running

Requires Python 3 with Tkinter (included in standard Python installs).

```bash
python3 block_nested_loop_join.py
python3 external_sort.py
python3 pipelined_query_plan.py
```

## Conventions

- Memory M counts the input buffers only. The output buffer is kept separate.
- The final output (to the user) is not counted as a disk write.
