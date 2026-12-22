"""
Battleship server  (BSD sockets via Python's socket module + poll())

Flow per client:
  NAME -> MODE (1 = vs Computer, 2 = vs Player) -> PLACING -> WAITING/PLAYING -> back to MODE
Commands (any time): HELP, QUIT
"""
import os
import random
import select
import socket
import time

try:
    import mysql.connector
except ImportError:          # e.g. plain FreeBSD without the connector -> run without stats
    mysql = None

PORT = int(os.getenv("PORT", "9002"))
BUF = 1024
GRID = 10

SHIPS = [
    ("Carrier", 5),
    ("Battleship", 4),
    ("Cruiser", 3),
    ("Submarine", 3),
    ("Destroyer", 2),
]

STATE_NAME = "NAME"
STATE_MODE = "MODE"
STATE_PLACING = "PLACING"
STATE_WAIT = "WAITING"
STATE_PLAYING = "PLAYING"

HELP_LINES = [
    "=== BATTLESHIP MANUAL ===",
    "Fleet (5 ships): Carrier(5), Battleship(4), Cruiser(3), Submarine(3), Destroyer(2)",
    "Deploy phase : PLACE <row> <col> <H|V>   (H = horizontal, V = vertical)",
    "               AUTO  = place all remaining ships randomly",
    "Attack phase : FIRE <row> <col>   (ATTACK works too)",
    "HELP = show this manual, QUIT = leave (Ctrl+C also works)",
    "Ships may not touch each other (not even diagonally). Hit = shoot again!",
]

clients = {}      # fd -> dict
waiting = []      # fds waiting for a 2-player opponent
fd_to_sock = {}
poller = None

# --------------------------------------------------------------- database
DB_CFG = dict(
    host=os.getenv("DB_HOST", "mysql-db"),
    user=os.getenv("DB_USER", "root"),
    password=os.getenv("DB_PASSWORD", "root"),
    database=os.getenv("DB_NAME", "itt440-bship"),
    connection_timeout=3,
)


def get_db():
    if mysql is None or os.getenv("DISABLE_DB") == "1":
        raise RuntimeError("database disabled / connector not installed")
    return mysql.connector.connect(**DB_CFG)


def init_db():
    """Create the table if it does not exist. Retries while MySQL boots."""
    if mysql is None or os.getenv("DISABLE_DB") == "1":
        print("Database disabled - running without stats.", flush=True)
        return False
    for attempt in range(int(os.getenv("DB_RETRIES", "15"))):
        try:
            db = get_db()
            cur = db.cursor()
            cur.execute(
                """CREATE TABLE IF NOT EXISTS players (
                    username VARCHAR(50) NOT NULL,
                    date_played DATETIME NOT NULL,
                    wins INT DEFAULT 0,
                    losses INT DEFAULT 0,
                    score INT DEFAULT NULL,
                    PRIMARY KEY (username, date_played))""")
            db.commit()
            db.close()
            print("Database ready.", flush=True)
            return True
        except Exception as e:
            print(f"DB not ready (try {attempt + 1}): {e}", flush=True)
            time.sleep(2)
    print("WARNING: running without database.", flush=True)
    return False


def get_stats(name):
    db = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute(
            "SELECT COALESCE(SUM(wins),0) AS wins, COALESCE(SUM(losses),0) AS losses "
            "FROM players WHERE username=%s", (name,))
        row = cur.fetchone()
        if not row or (row["wins"] == 0 and row["losses"] == 0):
            return f"New player {name}! No games played yet."
        return f"Stats for {name}: {row['wins']} Wins, {row['losses']} Losses"
    except Exception as e:
        print("DB Error:", e, flush=True)
        return "Stats unavailable (DB Error)"
    finally:
        if db is not None and db.is_connected():
            db.close()


def view_player_score(fd):
    """Retrieve and send only this player's game history."""
    c = clients[fd]
    db = None

    try:
        db = get_db()
        cur = db.cursor()

        cur.execute(
            "SELECT username, date_played, wins, losses, score "
            "FROM players "
            "WHERE username = %s "
            "ORDER BY date_played DESC",
            (c["name"],)
        )

        rows = cur.fetchall()

        send_line(fd, "SCORE_BEGIN")

        if not rows:
            send_line(fd, "SCORE_EMPTY No records found")
        else:
            for username, date_played, wins, losses, score in rows:
                result = "WIN" if wins > 0 else "LOSS"

                if date_played:
                    date_text = date_played.strftime("%Y-%m-%d %H:%M:%S")
                else:
                    date_text = ""

                send_line(
                    fd,
                    f"SCORE_ROW|{username}|{date_text}|{result}|{score or 0}"
                )

        send_line(fd, "SCORE_END")

    except Exception as e:
        print("Score retrieval error:", e, flush=True)
        send_line(fd, "SCORE_ERROR Could not retrieve scores")

    finally:
        if db is not None and db.is_connected():
            db.close()


# def update_db(winner=None, loser=None):
#     db = None
#     try:
#         db = get_db()
#         cur = db.cursor()
#         if winner:
#             cur.execute("UPDATE players SET wins=wins+1, games_played=games_played+1 "
#                         "WHERE username=%s", (winner,))
#         if loser:
#             cur.execute("UPDATE players SET losses=losses+1, games_played=games_played+1 "
#                         "WHERE username=%s", (loser,))
#         db.commit()
#     except Exception as e:
#         print("DB Error:", e, flush=True)
#     finally:
#         if db is not None and db.is_connected():
#             db.close()

def update_db(name, won, score):
    """Insert one history row for this player's just-finished game.
       won: True/False. score: this game's score."""
    if name is None:
        return
    db = None
    try:
        db = get_db()
        cur = db.cursor()
        cur.execute(
            "INSERT INTO players (username, date_played, wins, losses, score) "
            "VALUES (%s, NOW(), %s, %s, %s)",
            (name, 1 if won else 0, 0 if won else 1, score))
        db.commit()
    except Exception as e:
        print("DB Error:", e, flush=True)
    finally:
        if db is not None and db.is_connected():
            db.close()


# ------------------------------------------------------------ helpers
def new_board():
    return [['.' for _ in range(GRID)] for _ in range(GRID)]


def send_line(fd, msg):
    try:
        clients[fd]["sock"].sendall((msg + "\n").encode())
    except Exception:
        pass


def send_game(fd, msg):
    """Send to this player and (if human) the opponent."""
    send_line(fd, msg)
    opp = clients[fd].get("opp") if fd in clients else None
    if opp is not None:
        send_line(opp, msg)


def can_place(board, row, col, length, orient):
    cells = []
    for i in range(length):
        r = row + (i if orient == 'V' else 0)
        c = col + (i if orient == 'H' else 0)
        if not (0 <= r < GRID and 0 <= c < GRID):
            return None
        cells.append((r, c))
    for (r, c) in cells:
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                nr, nc = r + dr, c + dc
                if 0 <= nr < GRID and 0 <= nc < GRID and board[nr][nc] == 'S':
                    return None
    return cells


def add_ship(side, name, cells):
    for (r, c) in cells:
        side["own_board"][r][c] = 'S'
    side["ships"].append({"name": name, "cells": set(cells), "hits": set()})


def random_fleet():
    """Fleet for the computer opponent."""
    while True:
        side = {"own_board": new_board(), "ships": [], "tried": set(), "queue": []}
        ok = True
        for name, size in SHIPS:
            for _ in range(500):
                r, c, o = random.randint(0, 9), random.randint(0, 9), random.choice("HV")
                cells = can_place(side["own_board"], r, c, size, o)
                if cells:
                    add_ship(side, name, cells)
                    break
            else:
                ok = False
                break
        if ok:
            return side


def shoot(side, r, c):
    """Returns None if already shot, else (kind, shipname, cells)."""
    b = side["own_board"]
    if b[r][c] in "XO":
        return None
    if b[r][c] != 'S':
        b[r][c] = 'O'
        return ("MISS", None, None)
    b[r][c] = 'X'
    for ship in side["ships"]:
        if (r, c) in ship["cells"]:
            ship["hits"].add((r, c))
            if ship["hits"] == ship["cells"]:
                return ("SUNK", ship["name"], sorted(ship["cells"]))
            break
    return ("HIT", None, None)


def all_sunk(side):
    return all(s["hits"] == s["cells"] for s in side["ships"])


def cells_str(cells):
    return " ".join(f"{r},{c}" for r, c in cells)


# -------------------------------------------------------------- game flow
def reset_to_mode(fd):
    c = clients[fd]
    c.update(state=STATE_MODE, own_board=None, ships=[], ship_index=0,
             turn=False, opp=None, ai=None)
    send_line(fd, "CHOOSE_MODE")


def handle_name(fd, parts):
    c = clients[fd]
    name = parts[1] if len(parts) > 1 else ""
    ok = (name and len(name) <= 20 and name.lower() != "computer"
          and all(ch.isalnum() or ch in "_-" for ch in name)
          and not any(cl["name"] == name for cl in clients.values() if cl is not c))
    if not ok:
        send_line(fd, "ERR invalid or taken name (letters/numbers/_/- only), try again")
        return
    c["name"] = name
    send_line(fd, f"OK Welcome {name}! Pick a mode.")
    send_line(fd, get_stats(name))
    reset_to_mode(fd)


def handle_mode(fd, choice):
    c = clients[fd]
    if choice not in ("1", "2"):
        send_line(fd, "ERR pick 1 (vs Computer) or 2 (vs Player)")
        return
    c["mode"] = int(choice)
    c["own_board"] = new_board()
    c["ships"] = []
    c["ship_index"] = 0
    c["score"] = 0
    c["state"] = STATE_PLACING
    next_ship(fd)


def next_ship(fd):
    c = clients[fd]
    if c["ship_index"] >= len(SHIPS):
        if c["mode"] == 1:
            send_line(fd, "ALL_PLACED")
            c["ai"] = random_fleet()
            c["state"] = STATE_PLAYING
            c["turn"] = True
            send_line(fd, f"=== Game started: {c['name']} vs Computer ===")
            send_line(fd, "TURN you")
        else:
            send_line(fd, "ALL_PLACED waiting for opponent")
            c["state"] = STATE_WAIT
            if waiting:
                start_pvp(waiting.pop(0), fd)
            else:
                waiting.append(fd)
        return
    name, size = SHIPS[c["ship_index"]]
    send_line(fd, f"PLACE_NEXT {name} {size}")


def start_pvp(first, second):
    a, b = clients[first], clients[second]
    a.update(opp=second, state=STATE_PLAYING, turn=True)
    b.update(opp=first, state=STATE_PLAYING, turn=False)
    for f in (first, second):
        send_line(f, f"=== Game started: {a['name']} vs {b['name']} ===")
    send_line(first, "TURN you")
    send_line(second, "TURN opponent")


def place_ship(fd, cells):
    c = clients[fd]
    name, _ = SHIPS[c["ship_index"]]
    add_ship(c, name, cells)
    c["ship_index"] += 1
    send_line(fd, f"OK placed {name} {cells_str(cells)}")


def handle_place(fd, args):
    c = clients[fd]
    try:
        row, col, orient = int(args[0]), int(args[1]), args[2].upper()
        if orient not in ("H", "V"):
            raise ValueError
    except (IndexError, ValueError):
        send_line(fd, "ERR usage: PLACE row col H/V")
        return
    name, size = SHIPS[c["ship_index"]]
    cells = can_place(c["own_board"], row, col, size, orient)
    if cells is None:
        send_line(fd, "ERR invalid placement (out of bounds / overlapping / touching)")
        return
    place_ship(fd, cells)
    next_ship(fd)


def handle_auto(fd):
    c = clients[fd]
    while c["ship_index"] < len(SHIPS):
        _, size = SHIPS[c["ship_index"]]
        for _ in range(2000):
            r, col, o = random.randint(0, 9), random.randint(0, 9), random.choice("HV")
            cells = can_place(c["own_board"], r, col, size, o)
            if cells:
                place_ship(fd, cells)
                break
        else:
            send_line(fd, "ERR auto-place failed, try PLACE manually")
            return
    next_ship(fd)


def end_game(winner, loser):
    """winner / loser are fds, or None for the computer."""
    wn = clients[winner]["name"] if winner is not None else None
    ln = clients[loser]["name"] if loser is not None else None

    if winner is not None:
        send_line(winner, "WIN")
        send_line(winner, f"SCORE {clients[winner]['score']}")
        update_db(clients[winner]["name"], True, clients[winner]["score"])
    if loser is not None:
        send_line(loser, "LOSE")
        send_line(loser, f"SCORE {clients[loser]['score']}")
        update_db(clients[loser]["name"], False, clients[loser]["score"])
    for f in (winner, loser):
        if f is not None and f in clients:
            reset_to_mode(f)


def ai_pick(ai):
    while ai["queue"]:
        cell = ai["queue"].pop()
        if cell not in ai["tried"]:
            return cell
    cells = [(r, c) for r in range(GRID) for c in range(GRID) if (r, c) not in ai["tried"]]
    parity = [x for x in cells if (x[0] + x[1]) % 2 == 0]
    return random.choice(parity or cells)


def ai_turn(fd):
    c = clients[fd]
    ai = c["ai"]
    c["turn"] = False
    send_line(fd, "TURN opponent")
    while True:
        r, col = ai_pick(ai)
        ai["tried"].add((r, col))
        kind, ship, cells = shoot(c, r, col)
        hit = kind != "MISS"
        send_line(fd, f"RESULT {'HIT' if hit else 'MISS'} {r} {col} by Computer")
        if kind == "SUNK":
            send_line(fd, f"SUNK {ship} {cells_str(cells)} by Computer")
            ai["queue"].clear()
        elif kind == "HIT":
            for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (r + dr, col + dc)
                if 0 <= n[0] < GRID and 0 <= n[1] < GRID and n not in ai["tried"]:
                    ai["queue"].append(n)
        if hit and all_sunk(c):
            send_line(fd, "*** Computer WINS! ***")
            end_game(None, fd)
            return
        if not hit:
            break
    c["turn"] = True
    send_line(fd, "TURN you")


def handle_fire(fd, args):
    c = clients[fd]
    if not c["turn"]:
        send_line(fd, "ERR not your turn")
        return
    try:
        row, col = int(args[0]), int(args[1])
        if not (0 <= row < GRID and 0 <= col < GRID):
            raise ValueError
    except (IndexError, ValueError):
        send_line(fd, "ERR usage: FIRE row col (0-9)")
        return

    opp_fd = c["opp"]
    side = clients[opp_fd] if opp_fd is not None else c["ai"]
    res = shoot(side, row, col)
    if res is None:
        send_line(fd, "ERR you already fired there")
        return
    kind, ship, cells = res
    hit = kind != "MISS"
    c["score"] += 100 if hit else -5
    send_game(fd, f"RESULT {'HIT' if hit else 'MISS'} {row} {col} by {c['name']}")
    if kind == "SUNK":
        send_game(fd, f"SUNK {ship} {cells_str(cells)} by {c['name']}")
    if hit and all_sunk(side):
        send_game(fd, f"*** {c['name']} WINS! ***")
        end_game(fd, opp_fd)
        return
    if hit:                      # hit = shoot again
        send_line(fd, "TURN you")
        return
    if opp_fd is not None:       # miss in PvP -> swap turns
        c["turn"] = False
        clients[opp_fd]["turn"] = True
        send_line(fd, "TURN opponent")
        send_line(opp_fd, "TURN you")
    else:                        # miss vs computer -> computer plays
        ai_turn(fd)


def drop_client(fd):
    c = clients.get(fd)
    if not c:
        return
    name = c["name"] or "?"
    opp = c.get("opp")
    was_playing = c["state"] == STATE_PLAYING
    if fd in waiting:
        waiting.remove(fd)
    try:
        poller.unregister(fd)
    except Exception:
        pass
    try:
        c["sock"].close()
    except Exception:
        pass
    del clients[fd]
    fd_to_sock.pop(fd, None)
    if opp is not None and opp in clients and was_playing:
        winner = clients[opp]["name"]
        send_line(opp, f"*** {name} left - {winner} wins by forfeit! ***")
        send_line(opp, f"SCORE {clients[opp]['score']}")
        update_db(winner, True, clients[opp]["score"])
        send_line(opp, "WIN")
        reset_to_mode(opp)
    print(f"{name} disconnected.", flush=True)


def handle_line(fd, line):
    c = clients.get(fd)
    parts = line.split()
    if not c or not parts:
        return
    cmd = parts[0].upper()

    if cmd == "QUIT":
        send_line(fd, "Bye!")
        drop_client(fd)
        return
    if cmd == "HELP":
        for l in HELP_LINES:
            send_line(fd, "INFO " + l)
        return

    st = c["state"]
    if st == STATE_NAME:
        if cmd == "NAME":
            handle_name(fd, parts)
        else:
            send_line(fd, "ERR send: NAME <yourname>")
    elif st == STATE_MODE:
        if cmd == "VIEW_SCORE":
            view_player_score(fd)
        else:
            choice = parts[1] if cmd == "MODE" and len(parts) > 1 else cmd
            handle_mode(fd, choice)
    elif st == STATE_PLACING:
        if cmd == "PLACE":
            handle_place(fd, parts[1:])
        elif cmd == "AUTO":
            handle_auto(fd)
        else:
            send_line(fd, "ERR still placing ships (PLACE row col H/V  or  AUTO)")
    elif st == STATE_WAIT:
        send_line(fd, "ERR waiting for an opponent...")
    elif st == STATE_PLAYING:
        if cmd in ("FIRE", "ATTACK"):
            handle_fire(fd, parts[1:])
        else:
            send_line(fd, "ERR unknown command")


# -------------------------------------------------------------- main loop
def main():
    global poller
    init_db()
    listen_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listen_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listen_sock.bind(("", PORT))
    listen_sock.listen(5)
    listen_sock.setblocking(False)
    print(f"Battleship server listening on port {PORT}...", flush=True)

    poller = select.poll()
    poller.register(listen_sock.fileno(), select.POLLIN)
    try:
        while True:
            for fd, event in poller.poll():
                if fd == listen_sock.fileno():
                    conn, addr = listen_sock.accept()
                    conn.setblocking(False)
                    nfd = conn.fileno()
                    clients[nfd] = {"sock": conn, "name": None, "state": STATE_NAME,
                                    "own_board": None, "ships": [], "ship_index": 0,
                                    "turn": False, "opp": None, "ai": None,
                                    "mode": 0, "buf": "", "score": 0}
                    fd_to_sock[nfd] = conn
                    poller.register(nfd, select.POLLIN)
                    send_line(nfd, "Welcome! Enter: NAME <yourname>")
                    print(f"New connection from {addr}", flush=True)
                    continue
                sock = fd_to_sock.get(fd)
                if sock is None or fd not in clients:
                    continue
                try:
                    data = sock.recv(BUF)
                except BlockingIOError:
                    continue
                except OSError:
                    drop_client(fd)
                    continue
                if not data:
                    drop_client(fd)
                    continue
                c = clients[fd]
                c["buf"] += data.decode(errors="ignore")
                if len(c["buf"]) > 4096 and "\n" not in c["buf"]:
                    drop_client(fd)
                    continue
                while fd in clients and "\n" in clients[fd]["buf"]:
                    line, clients[fd]["buf"] = clients[fd]["buf"].split("\n", 1)
                    handle_line(fd, line.strip())
    except KeyboardInterrupt:
        print("\nShutting down.", flush=True)
    finally:
        listen_sock.close()


if __name__ == "__main__":
    main()
