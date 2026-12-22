#include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <poll.h>
#include <unistd.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NAME_LEN 25
#define BUF 1024

/* ---------- Stage 1 logic ---------- */

static int load_identity(const char *path, char *out, size_t out_size)
{
    FILE *f = fopen(path, "r");
    if (f == NULL)
        return 0;
    if (fgets(out, (int)out_size, f) == NULL) {
        fclose(f);
        return 0;
    }
    fclose(f);
    out[strcspn(out, "\r\n")] = '\0';
    return out[0] != '\0';
}

static void save_identity(const char *path, const char *name)
{
    FILE *f = fopen(path, "w");
    if (f == NULL) { perror("fopen"); return; }
    fprintf(f, "%s\n", name);
    fclose(f);
}

static void get_identity(const char *path, char *username, size_t size)
{
    if (load_identity(path, username, size)) {
        printf("[bridge] Using saved username: %s\n", username);
        return;
    }
    printf("No saved username found.\n");
    printf("Enter your username (this cannot be changed later): ");
    fflush(stdout);
    if (fgets(username, (int)size, stdin) == NULL) {
        username[0] = '\0';
        return;
    }
    username[strcspn(username, "\r\n")] = '\0';
    save_identity(path, username);
    printf("[bridge] Saved! You'll always be: %s\n", username);
}

/* ---------- Networking helpers ---------- */

static int connect_to(const char *host, int port)
{
    struct sockaddr_in addr;
    struct hostent *he;
    int fd;

    fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) { perror("socket"); return -1; }

    he = gethostbyname(host);
    if (he != NULL) {
        memcpy(&addr.sin_addr, he->h_addr_list[0], (size_t)he->h_length);
    } else if (inet_pton(AF_INET, host, &addr.sin_addr) <= 0) {
        fprintf(stderr, "Cannot resolve host: %s\n", host);
        close(fd);
        return -1;
    }
    addr.sin_family = AF_INET;
    addr.sin_port = htons((unsigned short)port);

    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        perror("connect to main-game");
        close(fd);
        return -1;
    }
    return fd;
}

static int read_one_line(int fd, char *buf, size_t size)
{
    size_t have = 0;
    while (have < size - 1) {
        ssize_t n = recv(fd, buf + have, 1, 0);
        if (n <= 0) return 0;
        have++;
        if (buf[have - 1] == '\n') break;
    }
    buf[have] = '\0';
    return 1;
}

int main(int argc, char *argv[])
{
    if (argc < 4) {
        fprintf(stderr, "Usage: %s <listen_port> <maingame_host> <maingame_port> [identity_file]\n", argv[0]);
        return 1;
    }
    int listen_port = atoi(argv[1]);
    const char *mg_host = argv[2];
    int mg_port = atoi(argv[3]);
    const char *identity_path = (argc > 4) ? argv[4] : "identity.txt";

    char username[NAME_LEN] = "";
    get_identity(identity_path, username, sizeof(username));
    if (username[0] == '\0') {
        fprintf(stderr, "No username, exiting.\n");
        return 1;
    }

    signal(SIGPIPE, SIG_IGN);

    /* --- Stage 2+3: listen for the human client --- */
    int listen_fd = socket(AF_INET, SOCK_STREAM, 0);
    int opt = 1;
    setsockopt(listen_fd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    struct sockaddr_in addr;
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons((unsigned short)listen_port);
    if (bind(listen_fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        perror("bind"); return 1;
    }
    listen(listen_fd, 1);
    printf("[bridge] Waiting for your game client on port %d...\n", listen_port);
    fflush(stdout);

    struct sockaddr_in peer;
    socklen_t plen = sizeof(peer);
    int client_fd = accept(listen_fd, (struct sockaddr *)&peer, &plen);
    if (client_fd < 0) { perror("accept"); return 1; }
    printf("[bridge] Game client connected.\n");

    /* Connect out to main-game as a client ourselves. */
    int mg_fd = connect_to(mg_host, mg_port);
    if (mg_fd < 0) {
        fprintf(stderr, "[bridge] Could not reach main-game at %s:%d\n", mg_host, mg_port);
        close(client_fd);
        return 1;
    }
    printf("[bridge] Connected to main-game at %s:%d\n", mg_host, mg_port);

    /* --- Stage 3: automatic NAME handshake, done by the bridge --- */
    {
        char line[BUF];
        char msg[BUF];
        int len;

        /* main-game greets first with "Welcome! Enter: NAME <yourname>" */
        if (!read_one_line(mg_fd, line, sizeof(line))) {
            fprintf(stderr, "[bridge] main-game closed before greeting.\n");
            close(client_fd); close(mg_fd);
            return 1;
        }

        len = snprintf(msg, sizeof(msg), "NAME %s\n", username);
        send(mg_fd, msg, (size_t)len, 0);

        if (!read_one_line(mg_fd, line, sizeof(line))) {
            fprintf(stderr, "[bridge] main-game closed during NAME handshake.\n");
            close(client_fd); close(mg_fd);
            return 1;
        }
        printf("[bridge] main-game says: %s", line);  /* line already has \n */
        if (strncmp(line, "OK", 2) != 0) {
            fprintf(stderr, "[bridge] NAME rejected, stopping.\n");
            close(client_fd); close(mg_fd);
            return 1;
        }

        send(client_fd, line, strlen(line), 0);
    }

    printf("[bridge] Handshake done - now relaying. (Ctrl+C to stop this bridge)\n");
    fflush(stdout);

    /* --- Stage 4: dumb relay, both directions --- */
    struct pollfd p[2];
    p[0].fd = client_fd; p[0].events = POLLIN;
    p[1].fd = mg_fd;     p[1].events = POLLIN;

    char buf[BUF];
    for (;;) {
        if (poll(p, 2, -1) < 0) break;

        if (p[0].revents & (POLLIN | POLLHUP)) {
            ssize_t n = recv(client_fd, buf, sizeof(buf), 0);
            if (n <= 0) { printf("[bridge] client disconnected.\n"); break; }
            send(mg_fd, buf, (size_t)n, 0);
        }
        if (p[1].revents & (POLLIN | POLLHUP)) {
            ssize_t n = recv(mg_fd, buf, sizeof(buf), 0);
            if (n <= 0) { printf("[bridge] main-game disconnected.\n"); break; }
            send(client_fd, buf, (size_t)n, 0);
        }
    }

    close(client_fd);
    close(mg_fd);
    close(listen_fd);
    return 0;
}