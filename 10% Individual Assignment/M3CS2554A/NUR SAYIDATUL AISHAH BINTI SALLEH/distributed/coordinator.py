"""
ITT440 - Distributed Computing: COORDINATOR (TCP socket server)

The coordinator splits a big job (count primes from 1..N) into many small
tasks. Worker nodes connect over TCP, receive a task, compute it and send
the partial result back. The coordinator combines all partial results.

Protocol (JSON messages, one per line, newline-terminated):
  worker -> coord : {"type": "hello", "worker": "<name>"}
  coord  -> worker: {"type": "task", "id": 3, "start": 1, "end": 50001}
  worker -> coord : {"type": "result", "id": 3, "value": 5133, "elapsed": 0.41}
  coord  -> worker: {"type": "done"}           (no more tasks)
"""
import json
import os
import queue
import socket
import threading
import time

HOST = os.getenv("COORD_HOST", "0.0.0.0")
PORT = int(os.getenv("COORD_PORT", "5050"))
N = int(os.getenv("JOB_N", "2000000"))
TASKS = int(os.getenv("JOB_TASKS", "40"))
EXPECTED_WORKERS = int(os.getenv("EXPECTED_WORKERS", "3"))

task_queue = queue.Queue()
results = {}
per_worker = {}
lock = threading.Lock()
all_done = threading.Event()


def build_tasks():
    step = N // TASKS
    start = 1
    for tid in range(TASKS):
        end = N + 1 if tid == TASKS - 1 else start + step
        task_queue.put({"type": "task", "id": tid, "start": start, "end": end})
        start = end


def send(conn, msg):
    conn.sendall((json.dumps(msg) + "\n").encode())


def handle_worker(conn, addr, start_barrier):
    f = conn.makefile("r")
    hello = json.loads(f.readline())
    name = hello.get("worker", str(addr))
    print(f"[coord] worker '{name}' connected from {addr[0]}:{addr[1]}", flush=True)
    start_barrier.wait()  # start all workers together for a fair timing
    task = None
    try:
        while True:
            try:
                task = task_queue.get_nowait()
            except queue.Empty:
                send(conn, {"type": "done"})
                break
            send(conn, task)
            reply = json.loads(f.readline())
            with lock:
                results[reply["id"]] = reply["value"]
                per_worker[name] = per_worker.get(name, 0) + 1
                if len(results) == TASKS:
                    all_done.set()
    except (ConnectionError, json.JSONDecodeError) as e:
        # Fault tolerance: put the unfinished task back for another worker
        print(f"[coord] worker '{name}' failed ({e}); re-queuing task", flush=True)
        if task is not None:
            task_queue.put(task)
    finally:
        conn.close()


def main():
    build_tasks()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, PORT))
    srv.listen()
    print(f"[coord] listening on {HOST}:{PORT} | job: count primes 1..{N:,} "
          f"in {TASKS} tasks | waiting for {EXPECTED_WORKERS} workers", flush=True)

    # Barrier = all workers + the main thread (which starts the clock)
    barrier = threading.Barrier(EXPECTED_WORKERS + 1)
    for _ in range(EXPECTED_WORKERS):
        conn, addr = srv.accept()
        threading.Thread(target=handle_worker, args=(conn, addr, barrier),
                         daemon=True).start()

    barrier.wait()
    t0 = time.perf_counter()
    all_done.wait()
    elapsed = time.perf_counter() - t0
    total = sum(results.values())

    print("\n========== DISTRIBUTED RESULT ==========", flush=True)
    print(f"Primes between 1 and {N:,} : {total:,}")
    print(f"Workers used           : {EXPECTED_WORKERS}")
    print(f"Wall-clock time        : {elapsed:.3f} s")
    for w, c in sorted(per_worker.items()):
        print(f"  {w:<12} completed {c} tasks")
    print("========================================", flush=True)
    srv.close()


if __name__ == "__main__":
    main()
