"""Battleship GUI client.   python client.py [host] [port]
Keep sfx.py in the same folder for sound effects + announcer voice."""
import math
import queue
import random
import re
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog

try:
    import sfx
except Exception:
    sfx = None
    print("NOTE: sfx.py not found in this folder -> running without sound/voice.")

HOST = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 9005
GRID, CS, OFF = 10, 36, 26
FLEET = [("Carrier", 5), ("Battleship", 4), ("Cruiser", 3), ("Submarine", 3), ("Destroyer", 2)]

BG, PANEL, CARD, EDGE = "#050d18", "#0b2039", "#0f2d4d", "#1f5688"
GOLD, GREEN, RED, ORANGE = "#f6c945", "#2ecc71", "#ff5a4a", "#ff9f1c"
TXT, MUTED = "#eaf3fc", "#7f9bb8"
FONT, MONO = "Segoe UI", "Consolas"

MANUAL = """\
[1] SHIP PLACEMENT
    Click YOUR board to place the current ship.
    R (or right-click) = rotate  H / V.   AUTO-PLACE = random.
    Command line equivalent:  PLACE row col H/V

[2] GAMEPLAY
    Click a square in ENEMY WATERS on your turn.
    Command line equivalent:  FIRE row col
    A HIT lets you shoot again!  A MISS passes the turn.

[3] YOUR FLEET
    Carrier 5 | Battleship 4 | Cruiser 3 | Submarine 3 | Destroyer 2
    Ships cannot touch each other, not even diagonally.

[4] HOW TO WIN
    Destroy all of your opponent's ships!

    Modes:  VS COMPUTER (1 player)  or  VS PLAYER (2 players)"""


def _hex(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def mixc(a, b, t):
    t = max(0.0, min(1.0, t))
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(_hex(a), _hex(b)))


WATER = [[mixc(mixc("#2273b5", "#12497f", r / (GRID - 1)), "#2f8fd6", ((r * 13 + c * 7) % 5) * 0.035)
          for c in range(GRID)] for r in range(GRID)]


class App:
    def __init__(self, root):
        self.root = root
        root.title("Battleship")
        root.configure(bg=BG)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self._quit)

        self.sock = None
        self.my_name = ""
        self.state = "MENU"
        self.orient = "H"
        self.current_size = 0
        self.placing_name = ""
        self.awaiting_place = False
        self.my_turn = False
        self.sound_on = self.voice_on = True
        self.closing = False
        self.events = queue.Queue()
        self.hold_until = 0.0
        self.hover_own = self.hover_enemy = None
        self.fx, self.fx_running = [], False
        self.overlay = None
        self.menu_keys = {}
        self.end_card_open = False
        self.score_requested = False
        self.score_rows = []
        self.bwaves = {}
        self.scene_waves = []
        self.phase, self.tick, self.pulse = 0.0, 0, False
        self._reset_state()

        self._build_game()
        root.bind("<Key>", self._on_key)
        if sfx:
            threading.Thread(target=sfx.ensure_sounds, daemon=True).start()
        self._main_menu()
        root.after(30, self._pump)
        root.after(90, self._ambient)

    # ------------------------------------------------------------ helpers
    def snd(self, name):
        if sfx and self.sound_on:
            sfx.play(name)

    def say(self, *lines):
        if sfx and self.voice_on:
            sfx.speak(random.choice(lines))

    def _reset_state(self):
        self.own = [['.'] * GRID for _ in range(GRID)]
        self.enemy = [['.'] * GRID for _ in range(GRID)]
        self.own_ships, self.enemy_ships = [], []
        self.own_sunk, self.enemy_sunk = set(), set()
        self.my_turn = self.awaiting_place = False
        self.placing_name = ""
        self.fx = []

    def _btn(self, parent, text, cmd, width=14, big=False, base=CARD):
        b = tk.Button(parent, text=text, command=cmd, width=width, bg=base, fg=TXT,
                      activebackground=EDGE, activeforeground="white", relief="flat",
                      bd=0, cursor="hand2", disabledforeground="#3c566f",
                      highlightthickness=1, highlightbackground=EDGE,
                      font=(FONT, 13 if big else 9, "bold"), pady=8 if big else 4)
        b.bind("<Enter>", lambda e: b.config(bg=EDGE) if str(b["state"]) == "normal" else None)
        b.bind("<Leave>", lambda e: b.config(bg=base))
        return b

    # -------------------------------------------------------------- build
    def _build_game(self):
        g = self.game = tk.Frame(self.root, bg=BG)
        g.pack()
        size = OFF + GRID * CS + 4
        total_w = 2 * (size + 16 + 4 + 20)

        hd = tk.Canvas(g, width=total_w, height=62, bg=BG, highlightthickness=0)
        hd.pack()
        title = "B A T T L E S H I P"
        hd.create_text(total_w / 2 + 2, 31 + 2, text=title, fill="#000000", font=(FONT, 24, "bold"))
        hd.create_text(total_w / 2, 31, text=title, fill=GOLD, font=(FONT, 24, "bold"))
        hd.create_text(total_w / 2 - 190, 31, text="⚓", fill=GOLD, font=(FONT, 22))
        hd.create_text(total_w / 2 + 190, 31, text="⚓", fill=GOLD, font=(FONT, 22))
        hd.create_line(60, 58, total_w - 60, 58, fill=EDGE)

        sf = tk.Frame(g, bg=PANEL, highlightthickness=1, highlightbackground=EDGE)
        sf.pack(fill="x", padx=24, pady=(6, 2))
        self.accent = tk.Frame(sf, bg=GOLD, width=7)
        self.accent.pack(side="left", fill="y")
        self.status = tk.Label(sf, text="", bg=PANEL, fg=TXT, font=(FONT, 13, "bold"), pady=7)
        self.status.pack(side="left", padx=12)
        self.stats = tk.Label(sf, text="", bg=PANEL, fg=MUTED, font=(FONT, 9))
        self.stats.pack(side="right", padx=12)

        boards = tk.Frame(g, bg=BG)
        boards.pack(padx=12, pady=(6, 2))
        self.cv, self.fleet_cv, self.card = {}, {}, {}
        for col, (key, title) in enumerate((("own", "YOUR FLEET"), ("enemy", "ENEMY WATERS"))):
            card = tk.Frame(boards, bg=CARD, highlightthickness=2, highlightbackground=EDGE)
            card.grid(row=0, column=col, padx=10)
            tk.Label(card, text=title, bg=CARD, fg=TXT, font=(FONT, 11, "bold")).pack(pady=(6, 2))
            cv = tk.Canvas(card, width=size, height=size, bg=PANEL, highlightthickness=0)
            cv.pack(padx=8)
            fl = tk.Canvas(card, width=size, height=44, bg=CARD, highlightthickness=0)
            fl.pack(pady=(2, 4))
            self.cv[key], self.fleet_cv[key], self.card[key] = cv, fl, card

        co, ce = self.cv["own"], self.cv["enemy"]
        co.bind("<Motion>", lambda e: self._set_hover("own", self._cell(e)))
        co.bind("<Leave>", lambda e: self._set_hover("own", None))
        co.bind("<Button-1>", self._own_click)
        co.bind("<Button-3>", lambda e: self._rotate())
        ce.bind("<Motion>", lambda e: self._set_hover("enemy", self._cell(e)))
        ce.bind("<Leave>", lambda e: self._set_hover("enemy", None))
        ce.bind("<Button-1>", self._enemy_click)

        self.logbox = tk.Text(g, height=4, bg=PANEL, fg=TXT, font=(MONO, 9), relief="flat",
                              highlightthickness=1, highlightbackground=EDGE, state="disabled", wrap="word")
        self.logbox.pack(fill="x", padx=24, pady=(6, 4))
        for tag, color in (("info", TXT), ("good", GREEN), ("bad", RED), ("gold", GOLD), ("muted", MUTED)):
            self.logbox.tag_config(tag, foreground=color)

        bar = tk.Frame(g, bg=BG)
        bar.pack(pady=(2, 12))
        self.btn_rot = self._btn(bar, "Rotate: H  (R)", self._rotate, 14)
        self.btn_auto = self._btn(bar, "Auto-place", lambda: self._send("AUTO"), 12)
        self.btn_help = self._btn(bar, "How to play", lambda: self._manual(self._clear_overlay), 12)
        self.btn_snd = self._btn(bar, "Sound: ON", self._toggle_sound, 11)
        self.btn_voice = self._btn(bar, "Voice: ON", self._toggle_voice, 11)
        self.btn_quit = self._btn(bar, "Quit", self._quit, 8)
        for b in (self.btn_rot, self.btn_auto, self.btn_help, self.btn_snd, self.btn_voice, self.btn_quit):
            b.pack(side="left", padx=3)
        self._placing_buttons(False)
        self.log("Welcome, Captain. Good luck!", "gold")
        self.redraw()

    def log(self, text, tag="info"):
        t = self.logbox
        t.config(state="normal")
        t.insert("end", text + "\n", tag)
        t.see("end")
        t.config(state="disabled")

    def _set_status(self, text, color=TXT):
        self.status.config(text=text, fg=color)
        self.accent.config(bg=color)

    def _placing_buttons(self, on):
        for b in (self.btn_rot, self.btn_auto):
            b.config(state="normal" if on else "disabled")

    def _rotate(self):
        self.orient = "V" if self.orient == "H" else "H"
        self.btn_rot.config(text=f"Rotate: {self.orient}  (R)")
        self.redraw()

    def _toggle_sound(self):
        self.sound_on = not self.sound_on
        self.btn_snd.config(text="Sound: ON" if self.sound_on else "Sound: OFF")

    def _toggle_voice(self):
        self.voice_on = not self.voice_on
        self.btn_voice.config(text="Voice: ON" if self.voice_on else "Voice: OFF")

    # --------------------------------------------------- ambient animation
    def _ambient(self):
        if self.closing:
            return
        self.phase += 0.35
        self.tick += 1
        try:
            for side, items in self.bwaves.items():
                cv = self.cv[side]
                for (wid, x, y, ph) in items:
                    pts = []
                    for k in range(4):
                        pts += [x + k * 6, y + 1.7 * math.sin(self.phase + ph + k * 0.9)]
                    cv.coords(wid, *pts)
            for (wid, cv, y, amp, spd, ph, W) in self.scene_waves:
                pts = []
                for x in range(-20, W + 40, 20):
                    pts += [x, y + amp * math.sin(x * 0.02 + self.phase * spd + ph)]
                cv.coords(wid, *pts)
            if self.tick % 5 == 0:
                self.pulse = not self.pulse
                self.card["own"].config(highlightbackground=GOLD if self.awaiting_place else EDGE)
                self.card["enemy"].config(highlightbackground=(GREEN if self.pulse else "#1c7a4b")
                                          if self.my_turn and self.overlay is None else EDGE)
        except tk.TclError:
            pass
        self.root.after(90, self._ambient)

    def _shake(self):
        try:
            x, y = self.root.winfo_x(), self.root.winfo_y()
        except tk.TclError:
            return
        offs = [(7, 0), (-7, 2), (5, -2), (-4, 1), (3, 0), (0, 0)]

        def step(i=0):
            if self.closing:
                return
            self.root.geometry(f"+{x + offs[i][0]}+{y + offs[i][1]}")
            if i + 1 < len(offs):
                self.root.after(35, lambda: step(i + 1))
        step()

    # ------------------------------------------------------ menus / cards
    def _clear_overlay(self):
        if self.overlay is not None:
            self.overlay.destroy()
        self.overlay = None
        self.menu_keys = {}
        self.scene_waves = []

    def _scene(self, W, H):
        """Night-sea backdrop with moon, stars, ship silhouette and animated waves."""
        cv = tk.Canvas(self.root, width=W, height=H, bg=BG, highlightthickness=0)
        hz = int(H * 0.60)
        for y in range(0, hz, 4):
            cv.create_rectangle(0, y, W, y + 4, fill=mixc("#040a14", "#154f82", (y / hz) ** 1.5), outline="")
        for y in range(hz, H, 4):
            cv.create_rectangle(0, y, W, y + 4, fill=mixc("#11507f", "#031224", (y - hz) / (H - hz)), outline="")
        rnd = random.Random(7)
        for _ in range(80):
            x, y, s = rnd.randint(0, W), rnd.randint(0, int(hz * .85)), rnd.choice((1, 1, 2))
            cv.create_oval(x, y, x + s, y + s, fill=rnd.choice(("#ffffff", "#cfe6ff", "#9fc3e8")), outline="")
        mx, my = int(W * .82), int(H * .15)
        for k in range(6, 0, -1):
            rad = 16 + k * 9
            cv.create_oval(mx - rad, my - rad, mx + rad, my + rad,
                           fill=mixc("#0a2542", "#7fa6cf", (7 - k) / 15), outline="")
        cv.create_oval(mx - 20, my - 20, mx + 20, my + 20, fill="#f3f7ff", outline="")
        for i in range(7):
            yy = hz + 8 + i * 14
            cv.create_line(mx - 30 + i * 3, yy, mx + 30 - i * 3, yy, fill=mixc("#9cc3e8", "#11507f", i / 7), width=2)
        sx, sy, col, k = 128, hz, "#04090f", 0.68
        cv.create_polygon(sx - 150 * k, sy - 16 * k, sx + 135 * k, sy - 16 * k, sx + 165 * k, sy - 24 * k,
                          sx + 140 * k, sy, sx - 150 * k, sy, fill=col, outline="")
        cv.create_rectangle(sx - 30 * k, sy - 44 * k, sx + 12 * k, sy - 16 * k, fill=col, outline="")
        cv.create_rectangle(sx - 18 * k, sy - 70 * k, sx - 2 * k, sy - 44 * k, fill=col, outline="")
        cv.create_rectangle(sx + 22 * k, sy - 52 * k, sx + 36 * k, sy - 16 * k, fill=col, outline="")
        for tx in (sx - 90 * k, sx + 80 * k):
            cv.create_oval(tx - 14 * k, sy - 32 * k, tx + 14 * k, sy - 12 * k, fill=col, outline="")
            cv.create_line(tx, sy - 22 * k, tx + 34 * k, sy - 28 * k, fill=col, width=4)
        for i in range(9):
            y = hz + 14 + i * (H - hz - 30) / 9
            wid = cv.create_line(0, y, 10, y, 20, y, smooth=True, fill=mixc("#3a94d6", "#10497a", i / 9), width=2)
            self.scene_waves.append((wid, cv, y, 2 + i * .5, 1 + i * .15, i * 1.3, W))
        return cv

    def _show(self, title, sub="", buttons=(), body=None, full=False, tcolor=GOLD, pre=(), post=(), tsize=None):
        self._clear_overlay()
        if full:
            self.root.update_idletasks()
            W, H = self.game.winfo_reqwidth(), self.game.winfo_reqheight()
            cv = self._scene(W, H)
            cv.place(x=0, y=0)
            y = 30 if body else int(H * .10)
            for text, color, size in pre:
                t = cv.create_text(W / 2, y, text=text, fill=color, font=(FONT, size, "bold"), anchor="n")
                y = cv.bbox(t)[3] + 2
            ts = tsize or 46
            cv.create_text(W / 2 + 3, y + 3, text=title, fill="#000000", font=(FONT, ts, "bold"), anchor="n")
            t = cv.create_text(W / 2, y, text=title, fill=tcolor, font=(FONT, ts, "bold"), anchor="n")
            y = cv.bbox(t)[3] + 2
            if sub:
                t = cv.create_text(W / 2, y, text=sub, fill=TXT, font=(FONT, 13, "bold"), anchor="n")
                y = cv.bbox(t)[3] + 14
            for text, color, size in post:
                t = cv.create_text(W / 2, y, text=text, fill=color, font=(FONT, size, "bold"), anchor="n")
                y = cv.bbox(t)[3] + 10
            if body:
                t = cv.create_text(W / 2, y, text=body, fill=TXT, font=(MONO, 10), anchor="n", justify="left")
                y = cv.bbox(t)[3] + 16
            for i, (text, cmd) in enumerate(buttons, 1):
                b = self._btn(cv, text, cmd, 28, big=True, base="#0c2c4b")
                cv.create_window(W / 2, y, window=b, anchor="n")
                y += 54
                self.menu_keys[str(i)] = cmd
            frame = cv
        else:
            frame = tk.Frame(self.root, bg=CARD, highlightbackground=GOLD, highlightthickness=2)
            frame.place(relx=.5, rely=.5, anchor="center")
            inner = tk.Frame(frame, bg=CARD, padx=46, pady=26)
            inner.pack()
            tk.Label(inner, text="⚓", bg=CARD, fg=GOLD, font=(FONT, 20)).pack()
            tk.Label(inner, text=title, bg=CARD, fg=tcolor, font=(FONT, 22, "bold")).pack(pady=(0, 2))
            if sub:
                tk.Label(inner, text=sub, bg=CARD, fg=MUTED, font=(FONT, 11)).pack(pady=(0, 8))
            if body:
                tk.Label(inner, text=body, bg=CARD, fg=TXT, font=(MONO, 10), justify="left").pack(pady=8)
            for i, (text, cmd) in enumerate(buttons, 1):
                self._btn(inner, text, cmd, 28, big=True, base=PANEL).pack(pady=5)
                self.menu_keys[str(i)] = cmd
        if len(buttons) == 1:
            self.menu_keys["\r"] = buttons[0][1]
        self.overlay = frame
        tk.Misc.lift(frame)

    def _on_key(self, e):
        if self.overlay is not None:
            fn = self.menu_keys.get(e.char)
            if fn:
                fn()
        elif e.char in ("r", "R"):
            self._rotate()

    def _main_menu(self):
        self.state = "MENU"
        self._show("BATTLESHIP", "MULTIPLAYER!    BSD SOCKETS EDITION", full=True,
                   pre=[("WELCOME TO", MUTED, 13)],
                   post=[("READY FOR BATTLE?", GREEN, 16), ("MAIN MENU", GOLD, 13)],
                   buttons=[("[1]  START GAME", self._start),
                            ("[2]  HOW TO PLAY", lambda: self._manual(self._main_menu)),
                            ("[3]  VIEW SCORE", self._view_score),
                            ("[4]  EXIT GAME", self._quit)])

    
    def _view_score(self):
        self.score_rows = []
        self.score_requested = True

        # Connect first if the player has not connected yet.
        if self.sock is None:
            try:
                self.sock = socket.create_connection((HOST, PORT), timeout=5)
                self.sock.settimeout(None)
            except OSError as e:
                self.score_requested = False
                messagebox.showerror(
                    "Connection failed",
                    f"Could not connect to {HOST}:{PORT}\n{e}"
                )
                self.sock = None
                return

            threading.Thread(target=self._recv_loop, daemon=True).start()
            self.state = "SCORE_CONNECTING"
            self._show("CONNECTING...", "Retrieving your score history...")
            return

        # Already connected and authenticated.
        self.state = "SCORE"
        self._show("LOADING SCORE HISTORY", "Please wait...")
        self._send("VIEW_SCORE")

    def _show_score_history(self):
        if self.score_rows:
            body = (
                f"{'NAME':<16} {'DATETIME':<20} {'WIN/LOSS':<10} {'SCORE':<8}\n"
                + "-" * 58 + "\n"
                + "\n".join(
                    f"{name:<16} {date:<20} {result:<10} {score:<8}"
                    for name, date, result, score in self.score_rows
                )
            )
        else:
            body = "No score records found yet."

        self.state = "SCORE_DONE"
        self.score_requested = False

        self._show(
            "YOUR SCORE HISTORY",
            "Only your own game records",
            body=body,
            buttons=[("[BACK]  MAIN MENU", self._main_menu)],
            tsize=25
        )


    def _manual(self, back):
        in_menu = self.state == "MENU"
        self._show("BATTLESHIP MANUAL", body=MANUAL, full=in_menu, tsize=26,
                   buttons=[(("BACK" if in_menu else "CLOSE") + "  (Enter)", back)])

    def _mode_menu(self):
        self._show("CHOOSE GAME MODE", f"Captain {self.my_name}",
                   buttons=[("[1]  VS COMPUTER  (1 player)", lambda: self._pick_mode(1)),
                            ("[2]  VS PLAYER  (2 players)", lambda: self._pick_mode(2)),
                            ("[3]  EXIT GAME", self._quit)])

    def _pick_mode(self, n):
        self._clear_overlay()
        self._reset_state()
        self.redraw()
        self._send(f"MODE {n}")
        self._set_status("Setting up your fleet...")
        self.log("Mode: " + ("VS COMPUTER" if n == 1 else "VS PLAYER"), "gold")

    def _end_card(self, win):
        self.end_card_open = True
        self._show("VICTORY!" if win else "DEFEAT",
                   "Well fought, Captain." if win else "The enemy fleet wins this one.",
                   tcolor=GREEN if win else RED,
                   buttons=[("[1]  PLAY AGAIN", self._play_again), ("[2]  EXIT GAME", self._quit)])

    def _play_again(self):
        self.end_card_open = False
        self._mode_menu()

    # ------------------------------------------------------------ network
    
    def _start(self):
        if self.sock is not None and self.my_name:
            self.state = "LOBBY"
            self._mode_menu()
            return
        if self.sock is None:
            try:
                self.sock = socket.create_connection((HOST, PORT), timeout=5)
                self.sock.settimeout(None)
            except OSError as e:
                messagebox.showerror(
                    "Connection failed",
                    f"Could not connect to {HOST}:{PORT}\n{e}"
                )
                self.sock = None
                return

            threading.Thread(target=self._recv_loop, daemon=True).start()

        self.state = "NAME"
        self._show("CONNECTING...", f"{HOST}:{PORT}")
        self.log("Connecting to server bridge...", "gold")


    def _recv_loop(self):
        buf = ""
        while True:
            try:
                data = self.sock.recv(4096)
            except OSError:
                break
            if not data:
                break
            buf += data.decode(errors="ignore")
            while "\n" in buf:
                line, buf = buf.split("\n", 1)
                if line.strip():
                    self.events.put(line.strip())
        self.events.put("__DISCONNECTED__")

    def _send(self, cmd):
        if self.sock:
            try:
                self.sock.sendall((cmd + "\n").encode())
            except OSError:
                pass

    def _pump(self):
        if self.closing:
            return
        if time.time() >= self.hold_until:
            try:
                self._handle(self.events.get_nowait())
            except queue.Empty:
                pass
        if not self.closing:
            self.root.after(30, self._pump)

    def _peek(self):
        q = self.events.queue
        return q[0] if q else ""

    # ----------------------------------------------------- server messages
    def _handle(self, line):
        if line == "__DISCONNECTED__":
            if not self.closing:
                messagebox.showinfo("Disconnected", "Server closed the connection.")
            self.closing = True
            self.root.destroy()
            return

        m = re.match(r"OK Welcome (\S+)!", line)
        if m:
            self.my_name = m.group(1)
            self.state = "LOBBY"

            if self.score_requested:
                self.state = "SCORE"
                self._send("VIEW_SCORE")
                self._show("LOADING SCORE HISTORY", "Please wait...")

            return

        if line.startswith(("Stats for ", "New player ", "Stats unavailable")):
            self.stats.config(text=line)
            return

        if line == "CHOOSE_MODE":
            self.state = "LOBBY"
            if self.score_requested:
                return
            if not self.end_card_open:
                self._reset_state()
                self._placing_buttons(False)
                self.redraw()
                self._mode_menu()
            return

        if line == "SCORE_BEGIN":
            self.score_rows = []
            return

        if line.startswith("SCORE_ROW|"):
            parts = line.split("|", 4)

            if len(parts) == 5:
                self.score_rows.append((
                    parts[1],
                    parts[2],
                    parts[3],
                    parts[4]
                ))
            return

        if line.startswith("SCORE_EMPTY"):
            self.score_rows = []
            return

        if line == "SCORE_END":
            self._show_score_history()
            return

        if line.startswith("SCORE_ERROR"):
            self.score_requested = False
            self.state = "LOBBY"
            self.log(line, "bad")
            self._show(
                "SCORE UNAVAILABLE",
                line,
                buttons=[("[BACK]  MAIN MENU", self._main_menu)]
            )
            return

        m = re.match(r"PLACE_NEXT (\S+) (\d+)", line)
        if m:
            self.state = "PLACING"
            self.placing_name, self.current_size = m.group(1), int(m.group(2))
            self.awaiting_place = True
            self._placing_buttons(True)
            self._set_status(f"Place your {self.placing_name} (size {self.current_size})", GOLD)
            self.redraw()
            return

        m = re.match(r"OK placed (\S+)\s+(.*)$", line)
        if m:
            cells = [(int(a), int(b)) for a, b in re.findall(r"(\d+),(\d+)", m.group(2))]
            for r, c in cells:
                self.own[r][c] = 'S'
            self.own_ships.append({"name": m.group(1), "cells": cells})
            self.awaiting_place = False
            self.snd("place")
            self.redraw()
            return

        if line.startswith("ALL_PLACED"):
            self.state = "WAITING"
            self.awaiting_place = False
            self.placing_name = ""
            self._placing_buttons(False)
            self._set_status("Fleet ready! Waiting for opponent...", TXT)
            self.redraw()
            return

        if line.startswith("=== Game started"):
            self.state = "PLAYING"
            self.log(line.strip("= "), "gold")
            return

        if line == "TURN you":
            self.my_turn = True
            self._set_status("YOUR TURN — click an enemy square", GREEN)
            self.redraw()
            return
        if line == "TURN opponent":
            self.my_turn = False
            self._set_status("Opponent's turn...", TXT)
            self.redraw()
            return

        m = re.match(r"RESULT (HIT|MISS) (\d+) (\d+) by (\S+)", line)
        if m:
            hit, r, c, who = m.group(1) == "HIT", int(m.group(2)), int(m.group(3)), m.group(4)
            mark = 'X' if hit else 'O'
            will_sink = self._peek().startswith("SUNK")
            if who == self.my_name:
                self.enemy[r][c] = mark
                self._fx("enemy", r, c, hit)
                self.log(f"You fired at ({r},{c}) - " + ("HIT!" if hit else "miss."), "good" if hit else "info")
                self._set_status("DIRECT HIT! Shoot again!" if hit else "Splash... you missed.",
                                 GREEN if hit else TXT)
                if not will_sink:
                    self.say(*(("Direct hit!", "Boom! Got him!", "Target hit!") if hit else
                               ("You missed!", "Splash! Nothing there.", "Miss! Try again.")))
            else:
                self.own[r][c] = mark
                self._fx("own", r, c, hit)
                self.log(f"{who} fired at ({r},{c}) - " + ("HIT!" if hit else "miss."),
                         "bad" if hit else "muted")
                self._set_status(f"{who} hit your ship!" if hit else f"{who} missed!", RED if hit else TXT)
                if hit:
                    self._shake()
                if not will_sink:
                    self.say(*(("We've been hit!", "Brace for impact!", "Damage report!") if hit else
                               ("They missed us!", "Phew, that was close.", "Enemy missed!")))
            if not will_sink:
                self.snd("fire_hit" if hit else "fire_miss")
            self.hold_until = time.time() + (0.15 if will_sink else 0.9)
            self.redraw()
            return

        m = re.match(r"SUNK (\S+) (.*) by (\S+)$", line)
        if m:
            ship, who = m.group(1), m.group(3)
            cells = [(int(a), int(b)) for a, b in re.findall(r"(\d+),(\d+)", m.group(2))]
            if who == self.my_name:
                self.enemy_sunk.add(ship)
                self.enemy_ships.append({"name": ship, "cells": cells})
                left = len(FLEET) - len(self.enemy_sunk)
                self.log(f"*** You SUNK the enemy {ship}! ({left} left) ***", "gold")
                self._set_status(f"You sunk their {ship}!", GOLD)
                self.say(f"Enemy {ship} destroyed!")
            else:
                self.own_sunk.add(ship)
                self.log(f"*** {who} sunk your {ship}! ***", "bad")
                self._set_status(f"{who} sunk your {ship}!", RED)
                self._shake()
                self.say(f"We lost our {ship}!")
            self.snd("sunk")
            self.hold_until = time.time() + 1.9
            self.redraw()
            return

        if "WINS" in line or "left -" in line:
            self.log(line.strip("* ").strip(), "gold")
            self._set_status(line.strip("* ").strip(), GOLD)
            return

        if line in ("WIN", "LOSE"):
            self.state = "OVER"
            self.my_turn = False
            win = line == "WIN"
            self.snd("win" if win else "lose")
            self.say("Victory! You win!" if win else "Defeat. You lose.")
            self.redraw()
            self._end_card(win)
            return

        if line.startswith("ERR"):
            if self.state == "NAME":
                self._clear_overlay()
                messagebox.showwarning("Name", line)
                self._main_menu()
                return
            self.log(line, "bad")
            self._set_status(line, RED)

    # ------------------------------------------------------------ drawing
    def redraw(self):
        for side in ("own", "enemy"):
            self._draw_board(side)
            self._draw_fleet(side)

    def _draw_board(self, side):
        cv = self.cv[side]
        board = self.own if side == "own" else self.enemy
        ships = self.own_ships if side == "own" else self.enemy_ships
        sunk_names = self.own_sunk if side == "own" else self.enemy_sunk
        cv.delete("all")
        for i in range(GRID):
            cv.create_text(OFF + i * CS + CS / 2, OFF / 2, text=str(i), fill=MUTED, font=(FONT, 9, "bold"))
            cv.create_text(OFF / 2, OFF + i * CS + CS / 2, text=str(i), fill=MUTED, font=(FONT, 9, "bold"))
        waves = []
        for r in range(GRID):
            for c in range(GRID):
                x0, y0 = OFF + c * CS, OFF + r * CS
                cv.create_rectangle(x0, y0, x0 + CS, y0 + CS, fill=WATER[r][c],
                                    outline=mixc(WATER[r][c], "#06223d", .35))
                if (r * 7 + c * 3) % 3 == 0:
                    wx, wy = x0 + 6 + (r * 5 + c * 3) % 8, y0 + 10 + (r * 3 + c * 5) % 18
                    wid = cv.create_line(wx, wy, wx + 6, wy, wx + 12, wy, wx + 18, wy, smooth=True,
                                         fill=mixc(WATER[r][c], "#bfe3ff", .35), width=1)
                    waves.append((wid, wx, wy, r + c))
        self.bwaves[side] = waves
        for s in ships:
            self._ship(cv, s["name"], s["cells"], s["name"] in sunk_names)
        for r in range(GRID):
            for c in range(GRID):
                ch = board[r][c]
                cx, cy = OFF + c * CS + CS / 2, OFF + r * CS + CS / 2
                if ch == 'X':
                    self._flame(cv, cx, cy)
                elif ch == 'O':
                    cv.create_oval(cx - 9, cy - 9, cx + 9, cy + 9, outline="#cfe8ff", width=2)
                    cv.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, outline="#9fd0f5", width=1)
                    cv.create_oval(cx - 1.5, cy - 1.5, cx + 1.5, cy + 1.5, fill="white", outline="")
        if side == "own" and self.awaiting_place and self.hover_own:
            cells, valid = self._preview(*self.hover_own)
            for r, c in cells:
                x0, y0 = OFF + c * CS, OFF + r * CS
                cv.create_rectangle(x0 + 2, y0 + 2, x0 + CS - 2, y0 + CS - 2, fill=GREEN if valid else RED,
                                    outline="white", stipple="gray50")
        if side == "enemy" and self.my_turn and self.hover_enemy and self.overlay is None:
            r, c = self.hover_enemy
            if self.enemy[r][c] == '.':
                x0, y0 = OFF + c * CS, OFF + r * CS
                cv.create_rectangle(x0 + 1, y0 + 1, x0 + CS - 1, y0 + CS - 1, outline=GOLD, width=3)
                cx, cy = x0 + CS / 2, y0 + CS / 2
                cv.create_oval(cx - 9, cy - 9, cx + 9, cy + 9, outline=GOLD, width=2)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cv.create_line(cx + dx * 5, cy + dy * 5, cx + dx * 14, cy + dy * 14, fill=GOLD, width=2)
        for a in self.fx:
            if a["side"] != side:
                continue
            cx, cy = OFF + a["c"] * CS + CS / 2, OFF + a["r"] * CS + CS / 2
            st = a["step"]
            if a["hit"]:
                if st < 4:
                    rr = 8 + st * 3
                    cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill="#fff2a8", outline="")
                rad = 6 + st * 3.4
                cv.create_oval(cx - rad, cy - rad, cx + rad, cy + rad, outline=ORANGE, width=3)
                for k in range(10):
                    ang = k * 0.628 + 0.2
                    cv.create_line(cx + (rad + 1) * math.cos(ang), cy + (rad + 1) * math.sin(ang),
                                   cx + (rad + 10) * math.cos(ang), cy + (rad + 10) * math.sin(ang),
                                   fill=RED, width=2)
            else:
                for k in (0, 1):
                    rad = 4 + (st - k * 3) * 3
                    if rad > 4:
                        cv.create_oval(cx - rad, cy - rad, cx + rad, cy + rad, outline="#dff0ff", width=2)

    def _flame(self, cv, cx, cy):
        pts = [(0, -15), (6, -6), (9, 3), (5, 10), (0, 12), (-5, 10), (-9, 3), (-6, -6)]
        for s, col in ((1.0, "#e8452c"), (0.68, "#ff9f1c"), (0.36, "#ffe066")):
            flat = []
            for x, y in pts:
                flat += [cx + x * s, cy + y * s + 2]
            cv.create_polygon(*flat, smooth=True, fill=col, outline="")

    def _ship(self, cv, name, cells, sunk):
        rs, cs = [r for r, c in cells], [c for r, c in cells]
        r0, c0, n = min(rs), min(cs), len(cells)
        horiz = len(set(rs)) == 1
        L, h = n * CS - 8, (CS - 12) / 2
        ox, oy = ((OFF + c0 * CS + 4, OFF + r0 * CS + CS / 2) if horiz
                  else (OFF + c0 * CS + CS / 2, OFF + r0 * CS + 4))

        def P(u, v):
            return (ox + u, oy + v) if horiz else (ox + v, oy + u)

        def poly(pts, **kw):
            return cv.create_polygon(*[q for p in pts for q in P(*p)], **kw)

        def line(u0, v0, u1, v1, **kw):
            cv.create_line(*P(u0, v0), *P(u1, v1), **kw)

        def circ(u, v, rad, **kw):
            x, y = P(u, v)
            cv.create_oval(x - rad, y - rad, x + rad, y + rad, **kw)

        def rect(u0, v0, u1, v1, **kw):
            poly([(u0, v0), (u1, v0), (u1, v1), (u0, v1)], **kw)

        if sunk:
            main, dark, deck = "#5a2222", "#2b0c0c", "#6e2f2f"
        elif name == "Submarine":
            main, dark, deck = "#5f7f9e", "#2f465c", "#7da0c2"
        else:
            main, dark, deck = "#8e9db0", "#4a5766", "#b9c6d4"
        bl = min(20, L * .3)
        if name == "Submarine":
            hull = [(2, 0), (6, -h * .7), (L * .2, -h * .95), (L * .8, -h * .95), (L - 6, -h * .6),
                    (L, 0), (L - 6, h * .6), (L * .8, h * .95), (L * .2, h * .95), (6, h * .7)]
            smooth = True
        else:
            hull = [(0, -h * .82), (L - bl, -h), (L, 0), (L - bl, h), (0, h * .82)]
            smooth = False
        poly([(u, v + 3) for u, v in hull], fill="#06213a", outline="", smooth=smooth)
        poly(hull, fill=main, outline=dark, width=2, smooth=smooth)
        if name != "Submarine":
            poly([(5, -h * .6), (L - bl - 2, -h * .72), (L - 10, 0), (L - bl - 2, h * .72), (5, h * .6)],
                 fill=deck, outline="")
        if sunk:
            return

        def turret(u, d=1):
            line(u, 0, u + 11 * d, 0, fill=dark, width=3)
            circ(u, 0, 5, fill="#6b7886", outline=dark)

        def bridge(u, w=7):
            rect(u - 7, -w, u + 7, w, fill=main, outline=dark)
            line(u - 3, 0, u + 3, 0, fill="#ffe066", width=2)

        def funnel(u):
            circ(u, 0, 4, fill=dark, outline="#222c36")

        if name == "Carrier":
            line(10, 0, L - 14, 0, fill="white", dash=(6, 5), width=2)
            rect(L * .6 - 8, -h * .95, L * .6 + 8, -h * .42, fill=main, outline=dark)
            line(L * .6, -h * .95, L * .6, -h * 1.0 - 3, fill=dark, width=2)
        elif name == "Battleship":
            turret(L * .78)
            turret(L * .62)
            bridge(L * .42)
            funnel(L * .28)
            turret(L * .13, -1)
        elif name == "Cruiser":
            turret(L * .76)
            bridge(L * .46)
            funnel(L * .26)
        elif name == "Destroyer":
            turret(L * .72)
            bridge(L * .42, 6)
        elif name == "Submarine":
            rect(L * .42 - 9, -5, L * .42 + 9, 5, fill=main, outline=dark)
            line(L * .42, 0, L * .42, -h * 1.1, fill=dark, width=2)
            line(L * .42, -h * 1.1, L * .42 + 5, -h * 1.1, fill=dark, width=2)

    def _draw_fleet(self, side):
        cv = self.fleet_cv[side]
        cv.delete("all")
        slot = int(cv["width"]) / len(FLEET)
        placed = {s["name"]: s for s in self.own_ships}
        for i, (name, size) in enumerate(FLEET):
            x = i * slot + 6
            sunk = name in (self.own_sunk if side == "own" else self.enemy_sunk)
            cur = side == "own" and self.awaiting_place and name == self.placing_name
            col = RED if sunk else GOLD if cur else TXT
            cv.create_text(x, 9, text=name, anchor="w", font=(FONT, 8, "bold"), fill=col)
            L, y = size * 11, 22
            if sunk:
                fill, out = "#7b1e1e", "#3d0d0d"
            elif side == "own" and name in placed:
                fill, out = "#8e9db0", "#4a5766"
            elif side == "enemy":
                fill, out = "#46586b", "#2c3a49"
            else:
                fill, out = "", (GOLD if cur else "#3c566f")
            cv.create_polygon(x, y, x + L - 6, y, x + L, y + 6, x + L - 6, y + 12, x, y + 12,
                              fill=fill, outline=out, width=1)
            if side == "own" and name in placed and not sunk:
                for k, (r, c) in enumerate(placed[name]["cells"]):
                    if self.own[r][c] == 'X':
                        cv.create_rectangle(x + k * 11 + 1, y + 2, x + k * 11 + 10, y + 10, fill=RED, outline="")

    def _fx(self, side, r, c, hit):
        self.fx.append({"side": side, "r": r, "c": c, "hit": hit, "step": 0})
        if not self.fx_running:
            self.fx_running = True
            self._animate()

    def _animate(self):
        if self.closing:
            return
        for a in self.fx:
            a["step"] += 1
        self.fx = [a for a in self.fx if a["step"] <= 11]
        self.redraw()
        if self.fx:
            self.root.after(40, self._animate)
        else:
            self.fx_running = False

    # ------------------------------------------------------------ mouse
    @staticmethod
    def _cell(e):
        c, r = (e.x - OFF) // CS, (e.y - OFF) // CS
        return (r, c) if e.x >= OFF and e.y >= OFF and 0 <= r < GRID and 0 <= c < GRID else None

    def _set_hover(self, side, cell):
        if side == "own":
            if self.hover_own == cell:
                return
            self.hover_own = cell
        else:
            if self.hover_enemy == cell:
                return
            self.hover_enemy = cell
        self._draw_board(side)

    def _preview(self, r, c):
        cells, valid = [], True
        for i in range(self.current_size):
            rr, cc = r + (i if self.orient == "V" else 0), c + (i if self.orient == "H" else 0)
            if 0 <= rr < GRID and 0 <= cc < GRID:
                cells.append((rr, cc))
            else:
                valid = False
        for rr, cc in cells:
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    nr, nc = rr + dr, cc + dc
                    if 0 <= nr < GRID and 0 <= nc < GRID and self.own[nr][nc] == 'S':
                        valid = False
        return cells, valid

    def _own_click(self, e):
        cell = self._cell(e)
        if cell and self.awaiting_place and self.overlay is None:
            self._send(f"PLACE {cell[0]} {cell[1]} {self.orient}")

    def _enemy_click(self, e):
        cell = self._cell(e)
        if (cell and self.overlay is None and self.state == "PLAYING" and self.my_turn
                and self.enemy[cell[0]][cell[1]] == '.'):
            self.my_turn = False
            self._send(f"FIRE {cell[0]} {cell[1]}")
            self._set_status("Firing...", GOLD)
            self.redraw()

    def _quit(self):
        if self.closing:
            return
        self.closing = True
        self._send("QUIT")
        try:
            self.sock.close()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
