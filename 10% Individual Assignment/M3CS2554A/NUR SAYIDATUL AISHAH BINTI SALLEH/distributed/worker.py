"""
ITT440 - Distributed Computing: WORKER (TCP socket client)

Connects to the coordinator, asks for tasks, computes them and
returns the partial result until the coordinator says "done".
"""
import json
import os
import socket
import time

COORD_HOST = os.getenv("COORD_HOST", "127.0.0.1")
COORD_PORT = int(os.getenv("COORD_PORT", "5050"))
NAME = os.getenv("WORKER_NAME", socket.gethostname())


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


def connect_with_retry(retries=30):
    for attempt in range(retries):
        try:
            return socket.create_connection((COORD_HOST, COORD_PORT))
        except OSError:
            print(f"[{NAME}] coordinator not ready, retry {attempt + 1}...", flush=True)
            time.sleep(1)
    raise SystemExit(f"[{NAME}] could not reach coordinator")


def main():
    sock = connect_with_retry()
    f = sock.makefile("r")
    sock.sendall((json.dumps({"type": "hello", "worker": NAME}) + "\n").encode())
    done = 0
    while True:
        msg = json.loads(f.readline())
        if msg["type"] == "done":
            break
        t0 = time.perf_counter()
        value = sum(1 for n in range(msg["start"], msg["end"]) if is_prime(n))
        elapsed = time.perf_counter() - t0
        reply = {"type": "result", "id": msg["id"], "value": value,
                 "elapsed": round(elapsed, 4)}
        sock.sendall((json.dumps(reply) + "\n").encode())
        done += 1
        print(f"[{NAME}] task {msg['id']:>2} [{msg['start']:,}-{msg['end'] - 1:,}]"
              f" -> {value} primes ({elapsed:.2f}s)", flush=True)
    print(f"[{NAME}] finished, {done} tasks completed", flush=True)
    sock.close()


if __name__ == "__main__":
    main()
