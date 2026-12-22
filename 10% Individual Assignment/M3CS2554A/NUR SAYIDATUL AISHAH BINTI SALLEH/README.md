# NUR SAYIDATUL AISHAH BINTI SALLEH
## 2024299202
## M3CS2554A

# PARALLEL AND DISTRIBUTED COMPUTING

**Parallel and distributed computing means dividing one big job into small parts, so that many processors or many computers can work on it at the same time.**

## Why Do We Need It?

In the past, programs became faster because processors became faster. In 1988 a processor ran at about 40 MHz, and by 2002 it ran at about 2.0 GHz. After that, clock speed stopped rising, because very small transistors produce too much heat and current leakage. A 2005 Intel processor ran at 3.8 GHz, but a 2016 Intel processor ran at only 3.2 GHz.

Instead of faster cores, manufacturers now give us **more cores**. A normal program only uses one core, so to use all of them we must divide the work. This is parallel computing.

## Serial vs Parallel vs Distributed

| | Serial | Parallel | Distributed |
|---|---|---|---|
| Processors | One | Many, in one computer | Many, in many computers |
| Memory | One memory | Shared memory | Each computer has its own memory |
| Communication | Not needed | Through shared memory (fast) | Through the network (slower) |
| Example | A normal Python loop | Python `multiprocessing` | Hadoop, Spark, SETI@home |

Imagine marking 300 exam papers. One lecturer marking all of them is **serial**. Three lecturers in the same room sharing one pile is **parallel**. Three lecturers in different campuses, receiving papers by post, is **distributed**.

## Where It Is Used

- **Engineering:** simulating aircraft wings, engines and circuits.
- **Science:** analysing the human genome and forecasting weather.
- **Business:** bank transactions and data mining.
- **Computer systems:** network security and large websites that serve millions of users.

## Speedup

We measure the result using **speedup**:

```
Speedup = time with 1 worker / time with many workers
```

If 2 workers make the program 2 times faster, the speedup is 2x. In practice, speedup is usually a little lower, because the computers must spend time communicating.

## My Program

My program uses **TCP socket programming** in Python to build a small distributed system.

- The **server** (`coordinator.py`) splits a big job into 40 small tasks.
- Each **client** (`worker.py`) connects to the server, receives a task, computes it and sends the answer back.
- The server adds all the answers together and shows the total time.

The job is to **count the prime numbers from 1 to 2,000,000**. Each task is one range, for example 1 to 50,000.

```
                 +---------------------+
                 |  SERVER (port 5050) |
                 |  coordinator.py     |
                 +----------+----------+
                            |  TCP
        +-------------------+-------------------+
        |                   |                   |
  +-----+------+      +-----+------+      +-----+------+
  |  CLIENT 1  |      |  CLIENT 2  |      |  CLIENT 3  |
  |  worker.py |      |  worker.py |      |  worker.py |
  +------------+      +------------+      +------------+
```

### How the Server and Client Talk

Each message is one line of JSON text.

| From | Message | Meaning |
|---|---|---|
| Client → Server | `{"type": "hello", "worker": "worker-1"}` | "I am ready" |
| Server → Client | `{"type": "task", "id": 3, "start": 150001, "end": 200001}` | "Please do this range" |
| Client → Server | `{"type": "result", "id": 3, "value": 4128}` | "Here is my answer" |
| Server → Client | `{"type": "done"}` | "No more work, you can stop" |

A fast client finishes its task sooner and asks for the next one, so the work is shared fairly.

### Files

| File | Description |
|---|---|
| `distributed/coordinator.py` | TCP server on port 5050 |
| `distributed/worker.py` | TCP client that connects to the server |
| `parallel/benchmark.py` | Extra: serial vs parallel on one computer |

## Video Demonstration

The video demonstration can be viewed at this link: [Parallel and Distributed Computing Video Demonstration](https://youtu.be/BtmhxL_JHTs)

## How to Run

You only need **Python 3** (already installed on Ubuntu). I ran this demonstration on Ubuntu using WSL (Windows Subsystem for Linux).

Open **four terminals** inside the `distributed` folder. Start the server first.

Terminal 1 (server):

```bash
python3 coordinator.py
```

Terminal 2, 3 and 4 (clients):

```bash
WORKER_NAME=worker-1 python3 worker.py
```
```bash
WORKER_NAME=worker-2 python3 worker.py
```
```bash
WORKER_NAME=worker-3 python3 worker.py
```

### Expected output

Client:

```
[worker-1] task  2 [100,001-150,000] -> 4256 primes (0.17s)
[worker-1] task  5 [250,001-300,000] -> 3953 primes (0.16s)
...
[worker-1] finished, 13 tasks completed
```

Server:

```
========== DISTRIBUTED RESULT ==========
Primes between 1 and 2,000,000 : 148,933
Workers used           : 3
Wall-clock time        : 3.601 s
  worker-1     completed 13 tasks
  worker-2     completed 14 tasks
  worker-3     completed 13 tasks
========================================
```

## Result

I ran the program on **Ubuntu (WSL)** on my laptop, which has **12 CPU cores**. I tested it with 1, 2 and 3 clients.

| Clients | Time (s) | Speedup |
|---|---|---|
| 1 | 3.610 | 1.00x |
| 2 | 2.077 | 1.74x |
| 3 | 1.510 | 2.39x |

```
Speedup with 3 clients = 3.610 / 1.510 = 2.39x
```

Every time I added a client, the program became faster. With 3 clients, it was **2.39 times faster** than with 1 client. All runs gave the same correct answer (148,933 primes), and the server shared the tasks fairly (13, 13 and 14 tasks).

The speedup is good but not perfect (the ideal is 2x for 2 clients and 3x for 3 clients). This is because:

- Each task is small (about 0.1 seconds), so the time spent **sending messages** between the server and the clients becomes noticeable.
- The server must wait for the **slowest client** to finish its last task before it can show the result.
- Starting the job and adding the answers together is done by the server alone, so this part cannot be shared.

My laptop has 12 cores, so adding more clients would most likely make the program even faster.

## Running on Two Computers

Because the program uses TCP sockets, a client can run on another computer on the same Wi-Fi.

On the server computer:

```bash
hostname -I                              # shows the IP, e.g. 192.168.1.10
EXPECTED_WORKERS=2 python3 coordinator.py
```

On the other computer:

```bash
COORD_HOST=192.168.1.10 WORKER_NAME=laptop-2 python3 worker.py
```

## Running with Docker (Optional)

The same program can run in Docker containers, where each container acts like a separate computer.

```bash
cd distributed
docker compose up --build
```

## Limitation

All clients must be connected before the work starts, and the program only solves one type of problem (counting primes). Sending messages over the network also takes time, so for very small jobs a normal serial program is faster.

## References

- Barney, B. (n.d.). *Introduction to parallel computing tutorial*. Lawrence Livermore National Laboratory. https://hpc.llnl.gov/documentation/tutorials/introduction-parallel-computing-tutorial
- COMSOL. (n.d.). *Why haven't CPU clock speeds increased in the last few years?* https://www.comsol.com/blogs/havent-cpu-clock-speeds-increased-last-years/
- Python Software Foundation. (n.d.). *socket — Low-level networking interface*. https://docs.python.org/3/library/socket.html
- Python Software Foundation. (n.d.). *multiprocessing — Process-based parallelism*. https://docs.python.org/3/library/multiprocessing.html
