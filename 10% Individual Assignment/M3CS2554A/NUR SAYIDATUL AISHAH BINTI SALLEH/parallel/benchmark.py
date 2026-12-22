"""
ITT440 - Parallel Computing Benchmark (single machine)

Compares SERIAL vs PARALLEL execution of two workloads:
  1. Light workload  : cube of every number from 1 to N   (Chapter 8 exercise)
  2. Heavy workload  : count prime numbers from 1 to N     (CPU-bound)

Usage:
    python3 benchmark.py                 # default sizes
    python3 benchmark.py --cube 1000000 --prime 2000000
"""
import argparse
import csv
import multiprocessing as mp
import os
import time


# ---------------- Workloads ----------------
def cube(x):
    return x * x * x


def cube_range(bounds):
    start, end = bounds
    return sum(i * i * i for i in range(start, end))


def is_prime(n):
    if n < 2:
        return False
    if n % 2 == 0:
        return n == 2
    i = 3
    while i * i <= n:
        if n % i == 0:
            return False
        i += 2
    return True


def count_primes(bounds):
    start, end = bounds
    return sum(1 for n in range(start, end) if is_prime(n))


# ---------------- Helpers ----------------
def split_range(n, parts):
    """Split 1..n into `parts` nearly equal [start, end) chunks."""
    step = n // parts
    chunks = []
    start = 1
    for p in range(parts):
        end = n + 1 if p == parts - 1 else start + step
        chunks.append((start, end))
        start = end
    return chunks


def timed(fn, *args):
    t0 = time.perf_counter()
    result = fn(*args)
    return result, time.perf_counter() - t0


def run_serial(func, n):
    return func((1, n + 1))


def run_parallel(func, n, workers):
    # Give each process several chunks so the load stays balanced.
    chunks = split_range(n, workers * 4)
    with mp.Pool(processes=workers) as pool:
        return sum(pool.map(func, chunks))


def naive_parallel_cube(n, workers):
    """The 'wrong' way: one tiny task per number (shows overhead)."""
    with mp.Pool(processes=workers) as pool:
        return sum(pool.map(cube, range(1, n + 1), chunksize=1))


# ---------------- Main ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cube", type=int, default=1_000_000)
    ap.add_argument("--prime", type=int, default=2_000_000)
    ap.add_argument("--out", default="../results/parallel_results.csv")
    args = ap.parse_args()

    cores = os.cpu_count()
    worker_counts = sorted({1, 2, 4, cores})
    print(f"Logical CPU cores detected: {cores}\n")
    rows = []

    for name, func, n in [("cube_sum", cube_range, args.cube),
                          ("prime_count", count_primes, args.prime)]:
        serial_result, t_serial = timed(run_serial, func, n)
        print(f"[{name}] N={n:,}")
        print(f"  serial            : {t_serial:8.3f} s  result={serial_result}")
        rows.append([name, n, "serial", 1, round(t_serial, 4), 1.0, 1.0])

        for w in worker_counts:
            par_result, t_par = timed(run_parallel, func, n, w)
            assert par_result == serial_result, "Parallel result mismatch!"
            speedup = t_serial / t_par
            eff = speedup / w
            print(f"  parallel x{w:<2}      : {t_par:8.3f} s  "
                  f"speedup={speedup:5.2f}x  efficiency={eff*100:5.1f}%")
            rows.append([name, n, "parallel", w, round(t_par, 4),
                         round(speedup, 3), round(eff, 3)])
        print()

    # Demonstrate the overhead of bad task granularity (smaller N to keep it short)
    n_small = 200_000
    ref, t_ref = timed(run_serial, cube_range, n_small)
    naive, t_naive = timed(naive_parallel_cube, n_small, cores)
    assert naive == ref
    print(f"[granularity demo] N={n_small:,}")
    print(f"  serial                 : {t_ref:8.3f} s")
    print(f"  naive parallel (1/task): {t_naive:8.3f} s  "
          f"-> {t_naive / t_ref:.1f}x SLOWER than serial")
    rows.append(["cube_naive", n_small, "serial", 1, round(t_ref, 4), 1.0, 1.0])
    rows.append(["cube_naive", n_small, "naive_parallel", cores,
                 round(t_naive, 4), round(t_ref / t_naive, 3),
                 round(t_ref / t_naive / cores, 3)])

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["workload", "n", "mode", "workers", "time_s",
                    "speedup", "efficiency"])
        w.writerows(rows)
    print(f"\nResults saved to {args.out}")


if __name__ == "__main__":
    main()
