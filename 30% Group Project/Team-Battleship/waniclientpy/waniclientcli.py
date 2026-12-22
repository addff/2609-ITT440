"""Battleship terminal client (CMD).

Usage:  python cli_client.py [host] [port]
Needs sfx.py in the same folder for sound effects + announcer voice (optional).
"""
import os
import random
import re
import socket
import sys
import threading
import time

try:                                    # sound is optional - game works without it
    import sfx
    sfx.ensure_sounds()
except Exception:
    sfx = None

HOST = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 9004
GRID = 10
FLEET = [("Carrier", 5), ("Battleship", 4), ("Cruiser", 3), ("Submarine", 3), ("Destroyer", 2)]

# ------------------------------------------------------------------ colours
if sys.platform.startswith("win"):
    os.system("chcp 65001 >nul")        # UTF-8 so the box characters draw properly
    os.system("")                       # switch on ANSI colours in cmd / PowerShell
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

R, B = "\033[0m", "\033[1m"
RED, GRN, YEL, BLU, MAG, CYN, WHT, GRY = ("\033[91m", "\033[92m", "\033[93m", "\033[94m",
                                          "\033[95m", "\033[96m", "\033[97m", "\033[90m")


def clear():
    os.system("cls" if sys.platform.startswith("win") else "clear")


# ------------------------------------------------------------------- state
sock = None
my_name = ""
phase = "NAME"          # NAME / MODE / PLACE / WAIT / PLAY / OVER
own = [['.'] * GRID for _ in range(GRID)]
enemy = [['.'] * GRID for _ in range(GRID)]
own_sunk, enemy_sunk = set(), set()
placed = 0
muted = False
enemy_left = len(FLEET)
log_lock = threading.Lock()
score_done = threading.Event()


def reset_game():
    global placed, enemy_left
    for b in (own, enemy):
        for r in range(GRID):
            for c in range(GRID):
                b[r][c] = '.'
    own_sunk.clear()
    enemy_sunk.clear()
    placed = 0
    enemy_left = len(FLEET)


# --------------------------------------------------------------- sound/voice
def snd(name):
    if sfx and not muted:
        sfx.play(name)


def say(text):
    if sfx and not muted:
        sfx.speak(text)


# ----------------------------------------------------------------- drawing
SUNK_CELL = f"\033[41;97mX{R}"


def cell_str(board, sunk, r, c):
    ch = board[r][c]
    if (r, c) in sunk:
        return SUNK_CELL
    if ch == 'S':
        return f"{WHT}{B}#{R}"
    if ch == 'X':
        return f"{RED}{B}X{R}"
    if ch == 'O':
        return f"{WHT}o{R}"
    return f"{BLU}~{R}"


def show_boards():
    print()
    print(f"      {CYN}{B}YOUR FLEET{R}                      {YEL}{B}ENEMY WATERS{R}")
    head = "    " + " ".join(str(i) for i in range(GRID))
    print(f"{GRY}{head}          {head}{R}")
    for r in range(GRID):
        a = " ".join(cell_str(own, own_sunk, r, c) for c in range(GRID))
        b = " ".join(cell_str(enemy, enemy_sunk, r, c) for c in range(GRID))
        print(f" {GRY}{r}{R}  {a}      {GRY}{r}{R}  {b}")
    print(f"\n {GRY}Legend:{R} {BLU}~{R} water  {WHT}{B}#{R} ship  {RED}{B}X{R} hit  "
          f"{WHT}o{R} miss  {SUNK_CELL} sunk      "
          f"{YEL}Enemy ships left: {enemy_left}{R}\n")


def box(lines, color=CYN, width=46):
    print(f"{color}╔{'═' * width}╗{R}")
    for ln in lines:
        pad = width - len(re.sub(r"\033\[[0-9;]*m", "", ln))
        print(f"{color}║{R}{ln}{' ' * max(pad, 0)}{color}║{R}")
    print(f"{color}╚{'═' * width}╝{R}")


def banner():
    box([f"{YEL}{B}       B A T T L E S H I P{R}",
         f"{GRY}         Network Edition{R}"], CYN)


HOW_TO = f"""
{CYN}{B}══════════════ HOW TO PLAY ══════════════{R}
{YEL}Goal:{R} sink all 5 enemy ships before they sink yours.

{YEL}Your fleet:{R}
  Carrier (5)  Battleship (4)  Cruiser (3)
  Submarine (3)  Destroyer (2)

{YEL}1. Deploy phase{R}
  PLACE <row> <col> <H|V>   e.g.  PLACE 2 3 H
     row/col are numbers 0-9, H = horizontal, V = vertical
  AUTO                      place every remaining ship randomly
  Ships may not touch each other, not even diagonally.

{YEL}2. Attack phase{R}
  FIRE <row> <col>          e.g.  FIRE 4 5      (ATTACK works too)
  {GRN}Hit = shoot again.{R}  {RED}Miss = opponent's turn.{R}

{YEL}Commands anytime{R}
  HELP  this manual      MUTE  sound on/off
  SHOW  redraw boards    MENU  back to main menu
  QUIT  leave the game   (Ctrl+C also works)

{GRY}Legend: ~ water   # ship   X hit   o miss{R}
{CYN}{B}═════════════════════════════════════{R}
"""

MODE_MENU = f"""
{CYN}{B}── CHOOSE A MODE ──{R}
  {YEL}1{R}  Vs Computer (1 player)
  {YEL}2{R}  Vs Player   (2 players, wait for an opponent)
  {YEL}MENU{R} back to main menu
"""

# ------------------------------------------------------------- announcer
HIT_LINES = ["Direct hit!", "Target hit!", "Boom! Good shot!", "You hit them!"]
MISS_LINES = ["You missed!", "Splash. Nothing there.", "Missed. Try again."]
EHIT_LINES = ["They hit your ship!", "Your ship is hit!", "Brace for impact!"]
EMISS_LINES = ["They missed.", "Enemy missed.", "Close one!"]


def prompt():
    txt = {"NAME": "Enter your name: ", "MODE": "Mode (1/2/MENU) > ",
           "PLACE": "Place > ", "PLAY": "Fire > "}.get(phase, "> ")
    print(f"{GRN}{txt}{R}", end="", flush=True)


# ---------------------------------------------------------- server messages
def handle(line):
    global my_name, phase, placed, enemy_left
    with log_lock:
        m = re.match(r"OK Welcome (\S+)!", line)
        if m:
            my_name = m.group(1)
            print(f"\n{GRN}Welcome aboard, Commander {my_name}!{R}")

            if phase == "SCORE":
                send("VIEW_SCORE")

            return
        if line.startswith(("Stats for ", "New player ", "Stats unavailable")):
            print(f"{GRY}{line}{R}")
            return
        if line == "CHOOSE_MODE":
            if phase == "SCORE":
                return
            
            reset_game()
            phase = "MODE"
            print(MODE_MENU)
            prompt()
            return
        if line == "SCORE_BEGIN":
            print()
            print(f"{CYN}{B}YOUR SCORE HISTORY{R}")
            print("-" * 75)
            print(f"{'NAME':<18} {'DATETIME':<22} {'WIN/LOSS':<12} {'SCORE':<10}")
            print("-" * 75)
            return

        if line.startswith("SCORE_ROW|"):
            parts = line.split("|", 4)

            if len(parts) == 5:
                _, name, date, result, score = parts
                print(f"{name:<18} {date:<22} {result:<12} {score:<10}")
            return

        if line.startswith("SCORE_EMPTY"):
            print(f"{YEL}No score records found yet.{R}")
            return

        if line == "SCORE_END":
            print("-" * 75)
            print()
            phase = "SCORE_DONE"
            score_done.set()
            return

        if line.startswith("SCORE_ERROR"):
            print(f"{RED}{line}{R}")
            phase = "SCORE_DONE"
            score_done.set()
            return
        
        m = re.match(r"PLACE_NEXT (\S+) (\d+)", line)
        if m:
            phase = "PLACE"
            show_boards()
            print(f"{YEL}Deploy ship {placed + 1}/{len(FLEET)}:{R} {B}{m.group(1)}{R} "
                  f"(size {m.group(2)})   ->  PLACE <row> <col> <H|V>   or   AUTO")
            prompt()
            return
        m = re.match(r"OK placed \S+\s+(.*)$", line)
        if m:
            for mc in re.finditer(r"(\d+),(\d+)", m.group(1)):
                own[int(mc.group(1))][int(mc.group(2))] = 'S'
            placed += 1
            snd("place")
            return
        if line.startswith("ALL_PLACED"):
            phase = "WAIT"
            show_boards()
            print(f"{GRN}Fleet ready!{R}" +
                  (" Waiting for an opponent..." if "waiting" in line else ""))
            return
        if line.startswith("=== Game started"):
            phase = "PLAY"
            print(f"\n{YEL}{B}{line}{R}")
            say("Battle stations! Game on.")
            return
        if line == "TURN you":
            phase = "PLAY"
            show_boards()
            print(f"{GRN}{B}YOUR TURN{R}  ->  FIRE <row> <col>")
            prompt()
            return
        if line == "TURN opponent":
            phase = "PLAY"
            print(f"{GRY}Opponent's turn...{R}")
            return
        m = re.match(r"RESULT (HIT|MISS) (\d+) (\d+) by (\S+)", line)
        if m:
            hit, r, c, who = m.group(1) == "HIT", int(m.group(2)), int(m.group(3)), m.group(4)
            mine = who == my_name
            (enemy if mine else own)[r][c] = 'X' if hit else 'O'
            snd("fire_hit" if hit else "fire_miss")
            if mine:
                say(random.choice(HIT_LINES if hit else MISS_LINES))
                print(f"{CYN}>>> You fired at ({r},{c}):{R} " +
                      (f"{RED}{B}DIRECT HIT!{R}" if hit else f"{WHT}Miss.{R}"))
            else:
                say(random.choice(EHIT_LINES if hit else EMISS_LINES))
                print(f"{MAG}<<< {who} fired at ({r},{c}):{R} " +
                      (f"{RED}{B}HIT!{R}" if hit else f"{WHT}Miss.{R}"))
            time.sleep(0.9)                 # pacing so computer shots don't flash by
            return
        m = re.match(r"SUNK (\S+) (.*) by (\S+)$", line)
        if m:
            ship, who = m.group(1), m.group(3)
            cells = {(int(a), int(b)) for a, b in re.findall(r"(\d+),(\d+)", m.group(2))}
            snd("sunk")
            if who == my_name:
                enemy_sunk.update(cells)
                enemy_left -= 1
                say(f"You sunk their {ship}!")
                print(f"{YEL}{B}*** You SUNK their {ship}! ***{R}")
            else:
                own_sunk.update(cells)
                say(f"They sunk your {ship}!")
                print(f"{RED}{B}*** {who} sunk your {ship}! ***{R}")
            time.sleep(1.2)
            return
        if line == "WIN":
            phase = "OVER"
            show_boards()
            snd("win")
            say("Victory! You win!")
            box([f"{GRN}{B}            V I C T O R Y !{R}"], GRN)
            time.sleep(2.5)
            return
        if line == "LOSE":
            phase = "OVER"
            show_boards()
            snd("lose")
            say("Defeat. Your fleet is destroyed.")
            box([f"{RED}{B}              D E F E A T{R}"], RED)
            time.sleep(2.5)
            return
        if line.startswith("INFO "):
            print(f"{GRY}{line[5:]}{R}")
            return
        if line.startswith("ERR"):
            print(f"{RED}{line}{R}")
            if phase in ("NAME", "PLACE", "PLAY", "MODE"):
                prompt()
            return
        if line.startswith("***"):
            print(f"{YEL}{line}{R}")
            return
        print(line)


def recv_loop(s):
    buf = ""


    while True:
        try:
            data = s.recv(4096)
        except OSError:
            break
        
        if not data:
            break
        
        buf += data.decode(errors="ignore")

        while "\n" in buf:
            line, buf = buf.split("\n", 1)

            if line.strip():
                handle(line.strip())
    if sock is s:
        print(f"\n{RED}Disconnected from server.{R}")

    if phase == "SCORE":
        score_done.set()
        return

    os._exit(0)


def send(text):
    try:
        sock.sendall((text + "\n").encode())
    except (OSError, AttributeError):
        pass

# ------------------------------------------------------------------ screens
def main_menu():
    global muted
    while True:
        clear()
        banner()
        print(f"""
   {YEL}1{R}  Play
   {YEL}2{R}  How to Play
   {YEL}3{R}  View Score
   {YEL}4{R}  Sound: {(GRN + 'ON') if not muted else (RED + 'OFF')}{R}
   {YEL}5{R}  Quit
   {GRY}Server: {HOST}:{PORT}{R}
""")
        try:
            ch = input(f"{GRN}Select > {R}").strip().upper()
        except (KeyboardInterrupt, EOFError):
            return "quit"
        if ch in ("1", "PLAY"):
            return "play"
        if ch in ("2", "HELP"):
            print(HOW_TO)
            input(f"{GRY}Press Enter to go back...{R}")
        elif ch in ("3", "SCORE", "VIEW SCORE"):
            return "score"
        elif ch in ("4", "MUTE"):
            muted = not muted
        elif ch in ("5", "QUIT", "Q"):
            return "quit"


def play_session():
    """Connect and run one session. Returns 'menu' or 'quit'."""
    global sock, phase, muted
    reset_game()
    phase = "NAME"
    try:
        s = socket.create_connection((HOST, PORT), timeout=5)
        s.settimeout(None)
    except OSError as e:
        print(f"\n{RED}Cannot connect to {HOST}:{PORT} -> {e}{R}")
        print(f"{GRY}Is the server running? Is the port forwarded?{R}")
        input("Press Enter to go back...")
        return "menu"
    sock = s
    threading.Thread(target=recv_loop, args=(s,), daemon=True).start()
    clear()
    banner()
    print(f"\n{GRY}Connected to {HOST}:{PORT}.   (HELP = manual, MENU = main menu, QUIT = exit){R}\n")
    prompt()
    try:
        while True:
            line = input().strip()
            if not line:
                prompt()
                continue
            up = line.upper()
            if up == "HELP":
                print(HOW_TO)
                prompt()
            elif up == "MUTE":
                muted = not muted
                print(f"{GRY}Sound {'OFF' if muted else 'ON'}{R}")
                prompt()
            elif up == "SHOW":
                show_boards()
                prompt()
            elif up == "MENU":
                send("QUIT")
                sock = None
                s.close()
                return "menu"
            elif up == "QUIT":
                send("QUIT")
                sock = None
                s.close()
                return "quit"
            elif phase == "NAME":
                name = re.sub(r"[^A-Za-z0-9_-]", "", line)[:20]
                if name:
                    send(f"NAME {name}")
                else:
                    print(f"{RED}Letters, numbers, _ or - only.{R}")
                    prompt()
            else:
                send(line)
    except (KeyboardInterrupt, EOFError):
        send("QUIT")
        return "quit"


def score_session():
    """Connect briefly, retrieve this player's scores, then return to menu."""
    global sock, phase

    score_done.clear()
    phase = "SCORE"

    try:
        s = socket.create_connection((HOST, PORT), timeout=5)
        s.settimeout(None)
    except OSError as e:
        print(f"\n{RED}Cannot connect to {HOST}:{PORT} -> {e}{R}")
        input("Press Enter to return to the main menu...")
        phase = "NAME"
        return

    sock = s

    print(f"\n{GRY}Connecting to retrieve your score history...{R}")

    threading.Thread(target=recv_loop, args=(s,), daemon=True).start()

    # Wait until SCORE_END or SCORE_ERROR is received.
    completed = score_done.wait(timeout=20)

    # Prevent the receiver thread from treating this intentional
    # disconnect as an unexpected loss of connection.
    sock = None

    try:
        s.close()
    except OSError:
        pass

    if not completed:
        print(f"\n{RED}Timed out while retrieving score history.{R}")

    phase = "NAME"
    input(f"\n{GRY}Press Enter to return to the main menu...{R}")


def main():
    while True:
        choice = main_menu()

        if choice == "quit":
            break

        if choice == "score":
            score_session()
            continue

        if play_session() == "quit":
            break

    print(f"\n{CYN}Fair winds, Commander. Bye!{R}")
    os._exit(0)


if __name__ == "__main__":
    main()
