import socket
import select
import sys
import os

NAME_LEN = 25
BUF = 1024


# ---------- Stage 1: Identity management ----------

def load_identity(path):
    if not os.path.exists(path):
        return None

    try:
        with open(path, "r") as f:
            username = f.readline().strip()

        return username if username else None

    except OSError:
        return None


def save_identity(path, username):
    try:
        with open(path, "w") as f:
            f.write(username + "\n")
    except OSError as e:
        print(f"[bridge] Error saving identity: {e}")


def get_identity(path):
    username = load_identity(path)

    if username:
        print(f"[bridge] Using saved username: {username}")
        return username

    print("No saved username found.")

    username = input(
        "Enter your username (this cannot be changed later): "
    ).strip()

    if not username:
        return None

    # Match the C program's maximum username buffer.
    username = username[:NAME_LEN - 1]

    save_identity(path, username)

    print(f"[bridge] Saved! You'll always be: {username}")

    return username


# ---------- Networking helpers ----------

def read_one_line(sock):
    data = bytearray()

    while len(data) < BUF - 1:
        chunk = sock.recv(1)

        if not chunk:
            return None

        data.extend(chunk)

        if chunk == b"\n":
            break

    return data.decode("utf-8", errors="replace")


def connect_to():
    host = "main-game-python"
    port = 9002

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(10)
        sock.connect((host, port))
        sock.settimeout(None)

        print(f"[bridge] Connected to {host}:{port}")
        return sock

    except OSError as e:
        print(f"[bridge] Connection failed to {host}:{port}: {e}")
        return None


# ---------- Main program ----------

def main():

    if len(sys.argv) < 4:
        print(
            f"Usage: python {sys.argv[0]} "
            "<listen_port> <maingame_host> "
            "<maingame_port> [identity_file]"
        )
        return

    listen_port = int(sys.argv[1])
    mg_host = sys.argv[2]
    mg_port = int(sys.argv[3])

    identity_path = (
        sys.argv[4] if len(sys.argv) > 4 else "identity.txt"
    )

    # Stage 1: Get username

    username = get_identity(identity_path)

    if not username:
        print("No username, exiting.")
        return

    client_fd = None
    mg_fd = None

    try:

        # ---------- Stage 2: Listen for human client ----------

        listen_fd = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        )

        listen_fd.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1
        )

        listen_fd.bind(("0.0.0.0", listen_port))
        listen_fd.listen(1)

        print(
            f"[bridge] Waiting for your game client "
            f"on port {listen_port}..."
        )

        client_fd, peer = listen_fd.accept()

        print(f"[bridge] Game client connected: {peer}")

        # ---------- Stage 3: Connect to main-game ----------

        mg_fd = connect_to()

        if mg_fd is None:
            return

        # Automatic NAME handshake

        print("[bridge] Waiting for main-game greeting...")

        line = read_one_line(mg_fd)

        if line is None:
            print("[bridge] main-game closed before greeting.")
            return

        msg = f"NAME {username}\n"

        mg_fd.sendall(msg.encode())

        line = read_one_line(mg_fd)

        if line is None:
            print("[bridge] main-game closed during NAME handshake.")
            return

        print(f"[bridge] main-game says: {line}", end="")

        if not line.startswith("OK"):
            print("[bridge] NAME rejected, stopping.")
            return

        client_fd.sendall(line.encode())

        print(
            "[bridge] Handshake done - now relaying. "
            "(Ctrl+C to stop this bridge)"
        )

        # ---------- Stage 4: Relay both directions ----------

        while True:

            readable, _, exceptional = select.select(
                [client_fd, mg_fd],
                [],
                [client_fd, mg_fd]
            )

            if exceptional:
                break

            for source in readable:

                data = source.recv(BUF)

                if not data:
                    if source is client_fd:
                        print("[bridge] Client disconnected.")
                    else:
                        print("[bridge] Main-game disconnected.")
                    return

                if source is client_fd:
                    mg_fd.sendall(data)

                else:
                    client_fd.sendall(data)

    except KeyboardInterrupt:
        print("\n[bridge] Stopping bridge...")

    except OSError as e:
        print(f"[bridge] Network error: {e}")

    finally:

        if client_fd:
            client_fd.close()

        if mg_fd:
            mg_fd.close()

        if 'listen_fd' in locals():
            listen_fd.close()

        print("[bridge] Bridge stopped.")


if __name__ == "__main__":
    main()
