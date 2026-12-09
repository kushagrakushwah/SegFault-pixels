import copy
import os
import sys
import time
from io import StringIO
from parser import parse_file
import vasco_pta
import vasco_pta_naive
import vasco_pta_worklist
import vasco_pta_rohan_original
import vasco_pta_refined_wk_pq


class SuppressOutput:
    def __enter__(self):
        self._orig = sys.stdout
        sys.stdout = StringIO()

    def __exit__(self, *args):
        sys.stdout = self._orig


def make_dirs(path):
    if not os.path.exists(path):
        os.makedirs(path)
    if not os.path.exists(os.path.join(path, "pta")):
        os.makedirs(os.path.join(path, "pta"))


file_name = sys.argv[1] if len(sys.argv) > 1 else "Test_Files/test_vasco_branch_nested_calls.txt"
print(f"\nBenchmarking all 5 VASCO implementations on: {file_name}")
struct_dict, func_dict, global_var_dict = parse_file(file_name)

vasco_pta_worklist.random.seed(42)

variants = [
    ("Original (vasco_pta)",          vasco_pta,                "./results/vasco_original/", False),
    ("Naive (Chaotic)",               vasco_pta_naive,          "./results/vasco_naive/",    True),
    ("Standard Worklist (Random)",    vasco_pta_worklist,       "./results/vasco_worklist/", True),
    ("Refined Worklist (min)",        vasco_pta_rohan_original, "./results/vasco_refined/",  True),
    ("Refined Worklist (PQ / heapq)", vasco_pta_refined_wk_pq,  "./results/vasco_pq/",       True),
]

rows = []
baseline_res = None

for label, mod, out_dir, has_eval_count in variants:
    make_dirs(out_dir)
    if has_eval_count:
        mod.total_eval_count = 0

    with SuppressOutput():
        t0 = time.perf_counter()
        res = mod.perform_vascopta(
            copy.deepcopy(struct_dict),
            copy.deepcopy(func_dict),
            copy.deepcopy(global_var_dict),
            out_dir,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

    if baseline_res is None:
        baseline_res = res
        matched = True
    else:
        matched = vasco_pta_refined_wk_pq.is_equal(baseline_res, res)

    evals = str(mod.total_eval_count) if has_eval_count else "N/A"
    rows.append((label, evals, f"{elapsed_ms:.2f} ms", "OK" if matched else "MISMATCH"))

W_NAME = 31
W_EVAL = 11
W_TIME = 11
W_MATCH = 8

SEP = (
    "+"
    + "-" * (W_NAME + 2)
    + "+"
    + "-" * (W_EVAL + 2)
    + "+"
    + "-" * (W_TIME + 2)
    + "+"
    + "-" * (W_MATCH + 2)
    + "+"
)
THICK = SEP.replace("-", "=")


def fmt_row(a, b, c, d):
    return f"| {a:<{W_NAME}} | {b:>{W_EVAL}} | {c:>{W_TIME}} | {d:>{W_MATCH}} |"


print(THICK)
print(fmt_row("Algorithm", "Evaluations", "Time", "Output"))
print(THICK)
for label, evals, t_str, match_str in rows:
    print(fmt_row(label, evals, t_str, match_str))
    print(SEP)
print()
