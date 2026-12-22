 #include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <poll.h>
#include <unistd.h>
#include <time.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <ctype.h>
#include <errno.h>
#include <stdarg.h>
#include <mysql/mysql.h>

#define DEFAULT_PORT 9001
#define MAX_CLIENTS 32
#define NAME_LEN 16
#define BUF 256
#define GRID 10

enum
{
    ST_NAME = 0,
    ST_MODE,
    ST_PLACING,
    ST_WAIT,
    ST_PLAYING
};

typedef struct
{
    const char *name;
    int size;
} ShipType;

static const ShipType SHIPS[] = {
    {"Carrier", 5},
    {"Battleship", 4},
    {"Cruiser", 3},
    {"Submarine", 3},
    {"Destroyer", 2}
};

#define NUM_SHIPS (int)(sizeof(SHIPS) / sizeof(SHIPS[0]))

struct client
{
    int fd;
    int state;
    int mode; // 1 == VS Computer, 2 == VS Player

    char name[NAME_LEN + 1];
    char own_board[GRID][GRID];
    char enemy_view[GRID][GRID];

    char ai_board[GRID][GRID];
    char ai_view[GRID][GRID];
    int ai_tried[GRID][GRID];

    int ship_index;
    int is_player;

    int ai_queue_r[100];
    int ai_queue_c[100];
    int ai_qhead;
    int ai_qtail;

    int my_turn;
    int score;
    char in[BUF];
    size_t inlen;
};

static struct client clients[MAX_CLIENTS];
static int player_fd[2] = {-1, -1};
static int num_players = 0;

/* --- DATABASE FUNCTION --- */
static MYSQL *db_connect(void)
{
    MYSQL *conn = mysql_init(NULL);
    if (!conn)
        return NULL;
    /* host, user, password, database */
    if (mysql_real_connect(conn, "mysql-db", "root", "root", "itt440-bship", 0, NULL, 0) == NULL)
    {
        fprintf(stderr, "MySQL connect failed: %s\n", mysql_error(conn));
        mysql_close(conn);
        return NULL;
    }
    return conn;
}

static void update_db(const char *winner_name, const char *loser_name,
                       int winner_score, int loser_score)
{
    MYSQL *conn = db_connect();
    if (!conn) return;
    char query[512];

    if (winner_name && winner_name[0]) {
        snprintf(query, sizeof(query),
            "INSERT INTO players (username, date_played, wins, losses, score) "
            "VALUES ('%s', NOW(), 1, 0, %d)", winner_name, winner_score);
        if (mysql_query(conn, query))
            fprintf(stderr, "Winner DB update failed: %s\n", mysql_error(conn));
    }
    if (loser_name && loser_name[0]) {
        snprintf(query, sizeof(query),
            "INSERT INTO players (username, date_played, wins, losses, score) "
            "VALUES ('%s', NOW(), 0, 1, %d)", loser_name, loser_score);
        if (mysql_query(conn, query))
            fprintf(stderr, "Loser DB update failed: %s\n", mysql_error(conn));
    }
    mysql_close(conn);
}

static void send_line(int ci, const char *fmt, ...)
{
    char out[1024];
    va_list ap;
    int n;

    va_start(ap, fmt);
    n = vsnprintf(out, sizeof(out) - 1, fmt, ap);
    va_end(ap);
    if (n < 0)
        return;
    out[n] = '\n';
    send(clients[ci].fd, out, (size_t)n + 1, 0);
}


/* --- VIEW PLAYER SCORE --- */
static void view_player_score(int ci)
{
    MYSQL *conn = db_connect();
    MYSQL_RES *result;
    MYSQL_ROW row;
    char query[512];
    char escaped_name[NAME_LEN * 2 + 1];

    if (!conn)
    {
        send_line(ci, "SCORE_ERROR Database connection failed");
        return;
    }

    /* Safely escape the player's username */
    mysql_real_escape_string(
        conn, escaped_name, clients[ci].name,
        strlen(clients[ci].name)
    );

    snprintf(query, sizeof(query),
        "SELECT username, "
        "DATE_FORMAT(date_played, '%%Y-%%m-%%d %%H:%%i:%%s'), "
        "CASE "
        "WHEN wins > 0 THEN 'WIN' "
        "WHEN losses > 0 THEN 'LOSS' "
        "ELSE 'UNKNOWN' "
        "END, score "
        "FROM players "
        "WHERE username = '%s' "
        "ORDER BY date_played DESC",
        escaped_name
    );

    if (mysql_query(conn, query))
    {
        fprintf(stderr, "Score query failed: %s\n", mysql_error(conn));
        send_line(ci, "SCORE_ERROR Could not retrieve scores");
        mysql_close(conn);
        return;
    }

    result = mysql_store_result(conn);

    if (!result)
    {
        send_line(ci, "SCORE_ERROR Could not read scores");
        mysql_close(conn);
        return;
    }

    send_line(ci, "SCORE_BEGIN");

    if (mysql_num_rows(result) == 0)
    {
        send_line(ci, "SCORE_EMPTY No records found");
    }
    else
    {
        while ((row = mysql_fetch_row(result)) != NULL)
        {
            send_line(ci, "SCORE_ROW|%s|%s|%s|%s",
                row[0] ? row[0] : "",
                row[1] ? row[1] : "",
                row[2] ? row[2] : "",
                row[3] ? row[3] : "0"
            );
        }
    }

    send_line(ci, "SCORE_END");

    mysql_free_result(result);
    mysql_close(conn);
}


static void broadcast(int skip, const char *fmt, ...)
{
    char out[1024];
    va_list ap;
    int n, i;

    va_start(ap, fmt);
    n = vsnprintf(out, sizeof(out) - 1, fmt, ap);
    va_end(ap);
    if (n < 0)
        return;
    out[n] = '\n';
    for (i = 0; i < MAX_CLIENTS; i++)
        if (clients[i].fd >= 0 && clients[i].name[0] != '\0' && i != skip)
            send(clients[i].fd, out, (size_t)n + 1, 0);
}

static void clear_board(char board[GRID][GRID])
{
    int r, c;
    for (r = 0; r < GRID; r++)
        for (c = 0; c < GRID; c++)
            board[r][c] = '.';
}

static int can_place(char board[GRID][GRID], int row, int col, int len,
                     char orient, int cellsR[5], int cellsC[5])
{
    int i, r, c, dr, dc;

    for (i = 0; i < len; i++)
    {
        r = row + ((orient == 'V') ? i : 0);
        c = col + ((orient == 'H') ? i : 0);
        if (r < 0 || r >= GRID || c < 0 || c >= GRID)
            return 0;
        cellsR[i] = r;
        cellsC[i] = c;
    }
    for (i = 0; i < len; i++)
    {
        for (dr = -1; dr <= 1; dr++)
        {
            for (dc = -1; dc <= 1; dc++)
            {
                r = cellsR[i] + dr;
                c = cellsC[i] + dc;
                if (r >= 0 && r < GRID && c >= 0 && c < GRID)
                    if (board[r][c] == 'S')
                        return 0;
            }
        }
    }
    return 1;
}

static void random_fleet(char board[GRID][GRID])
{
    int s, row, col, cellsR[5], cellsC[5], i;
    char orient;

    clear_board(board);

    for (s = 0; s < NUM_SHIPS; s++)
    {
        for (;;)
        {
            row = rand() % GRID;
            col = rand() % GRID;
            orient = (rand() % 2) ? 'H' : 'V';

            if (can_place(board, row, col, SHIPS[s].size,
                          orient, cellsR, cellsC))
                break;
        }

        for (i = 0; i < SHIPS[s].size; i++)
            board[cellsR[i]][cellsC[i]] = 'S';
    }
}

static void ai_add_target(struct client *c, int r, int col)
{
    if (r < 0 || r >= GRID || col < 0 || col >= GRID)
        return;

    if (c->ai_tried[r][col])
        return;

    if (c->ai_qtail < 100)
    {
        c->ai_queue_r[c->ai_qtail] = r;
        c->ai_queue_c[c->ai_qtail] = col;
        c->ai_qtail++;
    }
}

static int ai_pick_target(struct client *c, int *row, int *col)
{
    int r, cc, tries;

    /* First, try neighbouring cells of previous hits. */
    while (c->ai_qhead < c->ai_qtail)
    {
        r = c->ai_queue_r[c->ai_qhead];
        cc = c->ai_queue_c[c->ai_qhead];
        c->ai_qhead++;

        if (!c->ai_tried[r][cc])
        {
            *row = r;
            *col = cc;
            return 1;
        }
    }

    /* Prefer checkerboard positions. */
    for (tries = 0; tries < 200; tries++)
    {
        r = rand() % GRID;
        cc = rand() % GRID;

        if (!c->ai_tried[r][cc] && (r + cc) % 2 == 0)
        {
            *row = r;
            *col = cc;
            return 1;
        }
    }

    /* Fall back to any remaining position. */
    for (r = 0; r < GRID; r++)
    {
        for (cc = 0; cc < GRID; cc++)
        {
            if (!c->ai_tried[r][cc])
            {
                *row = r;
                *col = cc;
                return 1;
            }
        }
    }

    return 0;
}

static int all_sunk(char board[GRID][GRID])
{
    int r, col;

    for (r = 0; r < GRID; r++)
        for (col = 0; col < GRID; col++)
            if (board[r][col] == 'S')
                return 0;

    return 1;
}

static int opponent_of(int ci)
{
    if (player_fd[0] == clients[ci].fd)
        return player_fd[1];
    if (player_fd[1] == clients[ci].fd)
        return player_fd[0];
    return -1;
}

static int index_of_fd(int fd)
{
    int i;
    for (i = 0; i < MAX_CLIENTS; i++)
        if (clients[i].fd == fd)
            return i;
    return -1;
}

static void start_game_if_ready(void)
{
    int i0, i1;

    if (num_players != 2)
        return;

    i0 = index_of_fd(player_fd[0]);
    i1 = index_of_fd(player_fd[1]);

    if (i0 < 0 || i1 < 0)
        return;

    clients[i0].state = ST_PLAYING;
    clients[i1].state = ST_PLAYING;

    clients[i0].my_turn = 1;
    clients[i1].my_turn = 0;

    send_line(i0, "TURN you");
    send_line(i1, "TURN opponent");

    broadcast(-1, "=== Game started: %s vs %s ===",
              clients[i0].name, clients[i1].name);
}

static void next_ship(int ci)
{
    struct client *c = &clients[ci];

    if (c->ship_index >= NUM_SHIPS)
    {
        send_line(ci, "ALL_PLACED");

        if (c->mode == 1)
        {
            /* Start Vs Computer. */
            random_fleet(c->ai_board);

            c->state = ST_PLAYING;
            c->is_player = 1;
            c->my_turn = 1;

            send_line(ci, "=== Game started: %s vs Computer ===", c->name);
            send_line(ci, "TURN you");
        }
        else
        {
            /* Start or wait for a PvP opponent. */
            c->state = ST_WAIT;
            send_line(ci, "WAITING for opponent");

            if (num_players < 2)
            {
                player_fd[num_players] = c->fd;
                num_players++;
                c->is_player = 1;
            }

            start_game_if_ready();
        }

        return;
    }

    send_line(ci, "PLACE_NEXT %s %d",
              SHIPS[c->ship_index].name,
              SHIPS[c->ship_index].size);
}

static void reset_to_mode(int ci)
{
    struct client *c = &clients[ci];

    c->state = ST_MODE;
    c->mode = 0;
    c->ship_index = 0;
    c->is_player = 0;
    c->my_turn = 0;
    c->score = 0;

    c->ai_qhead = 0;
    c->ai_qtail = 0;

    clear_board(c->own_board);
    clear_board(c->enemy_view);
    clear_board(c->ai_board);
    clear_board(c->ai_view);

    memset(c->ai_tried, 0, sizeof(c->ai_tried));

    send_line(ci, "CHOOSE_MODE");
}

static void next_ship(int ci);

static void handle_mode(int ci, const char *arg)
{
    struct client *c = &clients[ci];
    int mode;

    if (sscanf(arg, "%d", &mode) != 1 || (mode != 1 && mode != 2))
    {
        send_line(ci, "ERR choose MODE 1 or MODE 2");
        return;
    }

    c->mode = mode;
    c->state = ST_PLACING;
    c->ship_index = 0;
    c->score = 0;
    c->is_player = 0;
    c->my_turn = 0;

    clear_board(c->own_board);
    clear_board(c->enemy_view);
    clear_board(c->ai_board);
    clear_board(c->ai_view);

    memset(c->ai_tried, 0, sizeof(c->ai_tried));

    c->ai_qhead = 0;
    c->ai_qtail = 0;

    send_line(ci, "MODE_SELECTED %d", mode);

    if (mode == 1)
        send_line(ci, "Selected: Vs Computer");
    else
        send_line(ci, "Selected: Vs Player");

    next_ship(ci);
}

static void handle_name(int ci, const char *arg)
{
    struct client *c = &clients[ci];
    int i;

    if (arg[0] == '\0')
    {
        send_line(ci, "ERR send: NAME <yourname>");
        return;
    }

    for (i = 0; i < MAX_CLIENTS; i++)
    {
        if (i != ci && clients[i].fd >= 0 &&
            strcmp(clients[i].name, arg) == 0)
        {
            send_line(ci, "ERR that name is taken");
            return;
        }
    }

    strncpy(c->name, arg, NAME_LEN);
    c->name[NAME_LEN] = '\0';

    c->state = ST_MODE;
    c->score = 0;

    send_line(ci, "OK Welcome %s!", c->name);
    send_line(ci, "CHOOSE_MODE");
}

static void handle_place(int ci, char *args)
{
    
    struct client *c = &clients[ci];
    int row, col, cellsR[5], cellsC[5], i;
    char orient;

    if (c->ship_index >= NUM_SHIPS)
    {
        send_line(ci, "ERR all ships already placed");
        return;
    }

    if (sscanf(args, "%d %d %c", &row, &col, &orient) != 3)
    {
        send_line(ci, "ERR usage: PLACE row col H/V");
        return;
    }
    orient = (char)toupper((unsigned char)orient);
    if (!can_place(c->own_board, row, col, SHIPS[c->ship_index].size,
                   orient, cellsR, cellsC))
    {
        send_line(ci, "ERR invalid placement (out of bounds / overlapping / touching)");
        return;
    }
    for (i = 0; i < SHIPS[c->ship_index].size; i++)
        c->own_board[cellsR[i]][cellsC[i]] = 'S';
    {
        char cell_list[128] = "";
        char piece[16];
        for (i = 0; i < SHIPS[c->ship_index].size; i++)
        {
            snprintf(piece, sizeof(piece), " %d,%d", cellsR[i], cellsC[i]);
            strncat(cell_list, piece, sizeof(cell_list) - strlen(cell_list) - 1);
        }
        send_line(ci, "OK placed %s%s", SHIPS[c->ship_index].name, cell_list);
    }
    c->ship_index++;
    next_ship(ci);
}

static void end_game(int winner_fd, int loser_fd)
{
    int wi = index_of_fd(winner_fd), li = index_of_fd(loser_fd);

    if (wi >= 0 && li >= 0)
    {
        update_db(clients[wi].name, clients[li].name, clients[wi].score, clients[li].score);
    }

    if (wi >= 0)
    {
        send_line(wi, "WIN");
        send_line(wi, "SCORE %d", clients[wi].score);
        reset_to_mode(wi);
    }
    if (li >= 0)
    {
        send_line(li, "LOSE");
        send_line(li, "SCORE %d", clients[li].score);
        reset_to_mode(li);
    }
    player_fd[0] = player_fd[1] = -1;
    num_players = 0;
}

static void ai_turn(int ci)
{
    struct client *c = &clients[ci];
    int row, col;

    c->my_turn = 0;
    send_line(ci, "TURN opponent");

    while (ai_pick_target(c, &row, &col))
    {
        c->ai_tried[row][col] = 1;

        if (c->own_board[row][col] == 'S')
        {
            c->own_board[row][col] = 'X';
            c->ai_view[row][col] = 'X';

            send_line(ci, "RESULT HIT %d %d by Computer", row, col);

            /* Add neighbouring cells as possible targets. */
            ai_add_target(c, row - 1, col);
            ai_add_target(c, row + 1, col);
            ai_add_target(c, row, col - 1);
            ai_add_target(c, row, col + 1);

            if (all_sunk(c->own_board))
            {
                send_line(ci, "*** Computer WINS! ***");

                update_db("Computer", c->name, 0, c->score);

                send_line(ci, "LOSE");
                send_line(ci, "SCORE %d", c->score);

                reset_to_mode(ci);
                return;
            }

            /* Computer gets another shot after a hit. */
        }
        else
        {
            c->own_board[row][col] = 'O';
            c->ai_view[row][col] = 'O';

            send_line(ci, "RESULT MISS %d %d by Computer", row, col);

            c->my_turn = 1;
            send_line(ci, "TURN you");
            return;
        }
    }

    /* No available target: return the turn to the player. */
    c->my_turn = 1;
    send_line(ci, "TURN you");
}

static void handle_fire(int ci, char *args)
{
    struct client *c = &clients[ci];
    int row, col, opp_fd, oi, r, cc;
    int any_ship_left;

    if (!c->is_player)
    {
        send_line(ci, "ERR you are not an active player");
        return;
    }

    if (!c->my_turn)
    {
        send_line(ci, "ERR not your turn");
        return;
    }

    if (sscanf(args, "%d %d", &row, &col) != 2 ||
        row < 0 || row >= GRID || col < 0 || col >= GRID)
    {
        send_line(ci, "ERR usage: FIRE row col");
        return;
    }

    if (c->enemy_view[row][col] != '.')
    {
        send_line(ci, "ERR you already fired at that position");
        return;
    }

    /* ---------------- Vs Computer ---------------- */
    if (c->mode == 1)
    {
        if (c->ai_board[row][col] == 'S')
        {
            c->ai_board[row][col] = 'X';
            c->enemy_view[row][col] = 'X';
            c->score += 100;

            send_line(ci, "RESULT HIT %d %d by %s", row, col, c->name);

            if (all_sunk(c->ai_board))
            {
                send_line(ci, "*** %s WINS! ***", c->name);

                update_db(c->name, "Computer", c->score, 0);

                send_line(ci, "WIN");
                send_line(ci, "SCORE %d", c->score);

                reset_to_mode(ci);
            }

            /* A hit allows the player to shoot again. */
        }
        else
        {
            c->ai_board[row][col] = 'O';
            c->enemy_view[row][col] = 'O';
            c->score -= 5;

            send_line(ci, "RESULT MISS %d %d by %s", row, col, c->name);

            ai_turn(ci);
        }

        return;
    }

    /* ---------------- Vs Player ---------------- */
    opp_fd = opponent_of(ci);
    oi = index_of_fd(opp_fd);

    if (oi < 0)
    {
        send_line(ci, "ERR opponent unavailable");
        return;
    }

    if (clients[oi].own_board[row][col] == 'S')
    {
        clients[oi].own_board[row][col] = 'X';
        c->enemy_view[row][col] = 'X';
        c->score += 100;

        broadcast(-1, "RESULT HIT %d %d by %s", row, col, c->name);

        any_ship_left = 0;

        for (r = 0; r < GRID && !any_ship_left; r++)
        {
            for (cc = 0; cc < GRID; cc++)
            {
                if (clients[oi].own_board[r][cc] == 'S')
                {
                    any_ship_left = 1;
                    break;
                }
            }
        }

        if (!any_ship_left)
        {
            broadcast(-1, "*** %s WINS! ***", c->name);
            end_game(c->fd, opp_fd);
        }
    }
    else
    {
        clients[oi].own_board[row][col] = 'O';
        c->enemy_view[row][col] = 'O';
        c->score -= 5;

        broadcast(-1, "RESULT MISS %d %d by %s", row, col, c->name);

        c->my_turn = 0;
        clients[oi].my_turn = 1;

        send_line(ci, "TURN opponent");
        send_line(oi, "TURN you");
    }
}

static void drop_client(int ci)
{
    char name[NAME_LEN + 1];
    int fd = clients[ci].fd;
    int slot = -1;
    int opp_fd = -1;
    int oi = -1;

    strcpy(name, clients[ci].name);

    /* Check whether this client belongs to the PvP pairing. */
    if (player_fd[0] == fd)
    {
        slot = 0;
        opp_fd = player_fd[1];
    }
    else if (player_fd[1] == fd)
    {
        slot = 1;
        opp_fd = player_fd[0];
    }

    close(fd);

    clients[ci].fd = -1;
    clients[ci].inlen = 0;
    clients[ci].name[0] = '\0';
    clients[ci].is_player = 0;

    /*
     * Only handle a forfeit if this client was actually
     * registered in the PvP pairing.
     *
     * Vs Computer players are not in player_fd[].
     */
    if (slot >= 0)
    {
        oi = index_of_fd(opp_fd);

        player_fd[0] = -1;
        player_fd[1] = -1;
        num_players = 0;

        if (oi >= 0)
        {
            broadcast(-1, "*** %s left - %s wins by forfeit! ***",
                      name, clients[oi].name);

            update_db(clients[oi].name, name,
                      clients[oi].score, clients[ci].score);

            send_line(oi, "WIN");
            send_line(oi, "SCORE %d", clients[oi].score);

            reset_to_mode(oi);
        }
    }
}

static void handle_line(int ci, char *line)
{
    struct client *c = &clients[ci];
    char *sp;

    if (line[0] == '\0')
        return;
    sp = strchr(line, ' ');
    if (sp)
        *sp = '\0';

        if (strcasecmp(line, "NAME") == 0 && c->state == ST_NAME)
    {
        handle_name(ci, sp ? sp + 1 : "");
    }
    else if (strcasecmp(line, "MODE") == 0 && c->state == ST_MODE)
    {
        handle_mode(ci, sp ? sp + 1 : "");
    }
    else if (strcasecmp(line, "VIEW_SCORE") == 0 && c->state == ST_MODE)
    {
        view_player_score(ci);
    }
    else if (strcasecmp(line, "PLACE") == 0 && c->state == ST_PLACING)
    {
        handle_place(ci, sp ? sp + 1 : "");
    }
    else if (strcasecmp(line, "FIRE") == 0 && c->state == ST_PLAYING)
    {
        handle_fire(ci, sp ? sp + 1 : "");
    }
    else if (strcasecmp(line, "QUIT") == 0)
    {
        send_line(ci, "Bye!");
        drop_client(ci);
    }
    else
    {
        send_line(ci, "ERR unexpected command for current state");
    }
}

static void read_client(int ci)
{
    struct client *c = &clients[ci];
    ssize_t n = recv(c->fd, c->in + c->inlen, BUF - 1 - c->inlen, 0);

    if (n == 0 || (n < 0 && errno != EINTR && errno != EAGAIN))
    {
        drop_client(ci);
        return;
    }
    if (n < 0)
        return;
    c->inlen += (size_t)n;

    for (;;)
    {
        char line[BUF], *nl = memchr(c->in, '\n', c->inlen);
        size_t len, used;

        if (nl == NULL)
            break;
        len = (size_t)(nl - c->in);
        memcpy(line, c->in, len);
        line[len] = '\0';
        used = len + 1;
        memmove(c->in, c->in + used, c->inlen - used);
        c->inlen -= used;
        while (len > 0 && isspace((unsigned char)line[len - 1]))
            line[--len] = '\0';

        handle_line(ci, line);
        if (c->fd < 0)
            return;
    }
    if (c->inlen >= BUF - 1)
        c->inlen = 0;
}

static void accept_client(int listen_fd)
{
    struct sockaddr_in peer;
    socklen_t plen = sizeof(peer);
    int fd, i;

    fd = accept(listen_fd, (struct sockaddr *)&peer, &plen);
    if (fd < 0)
        return;

    for (i = 0; i < MAX_CLIENTS; i++)
        if (clients[i].fd < 0)
            break;
    if (i == MAX_CLIENTS)
    {
        close(fd);
        return;
    }

    clients[i].fd = fd;
    clients[i].state = ST_NAME;
    clients[i].name[0] = '\0';
    clients[i].inlen = 0;
    clients[i].is_player = 0;
    clients[i].my_turn = 0;
    clients[i].score = 0;
    clients[i].mode = 0;
    clients[i].ai_qhead = 0;
    clients[i].ai_qtail = 0;
    memset(clients[i].ai_tried, 0, sizeof(clients[i].ai_tried));
    clear_board(clients[i].ai_board);
    clear_board(clients[i].ai_view);

    send_line(i, "Welcome! Enter: NAME <yourname>");
}

int main(int argc, char *argv[])
{
    int port = (argc > 1) ? atoi(argv[1]) : DEFAULT_PORT;
    int listen_fd, opt = 1, i;
    struct sockaddr_in addr;
    srand((unsigned int)time(NULL));

    signal(SIGPIPE, SIG_IGN);
    for (i = 0; i < MAX_CLIENTS; i++)
        clients[i].fd = -1;

    /* startup MySQL check */
    {
        MYSQL *test = db_connect();
        if (test)
        {
            printf("MySQL connected OK to ITT440-BSHIP database\n");
            mysql_close(test);
        }
        else
        {
            printf("MySQL connection FAILED (check logs above)\n");
        }
        fflush(stdout);
    }

    listen_fd = socket(AF_INET, SOCK_STREAM, 0);
    setsockopt(listen_fd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons((unsigned short)port);
    bind(listen_fd, (struct sockaddr *)&addr, sizeof(addr));
    listen(listen_fd, 10);
    printf("Battleship C server listening on port %d...\n", port);
    fflush(stdout);

    for (;;)
    {
        struct pollfd pfds[MAX_CLIENTS + 1];
        int owner[MAX_CLIENTS + 1];
        int n = 0, k;

        pfds[n].fd = listen_fd;
        pfds[n].events = POLLIN;
        owner[n] = -1;
        n++;
        for (i = 0; i < MAX_CLIENTS; i++)
        {
            if (clients[i].fd < 0)
                continue;
            pfds[n].fd = clients[i].fd;
            pfds[n].events = POLLIN;
            owner[n] = i;
            n++;
        }

        if (poll(pfds, (nfds_t)n, -1) < 0)
        {
            if (errno == EINTR)
                continue;
            break;
        }
        if (pfds[0].revents & POLLIN)
            accept_client(listen_fd);
        for (k = 1; k < n; k++)
            if (pfds[k].revents & (POLLIN | POLLHUP | POLLERR))
                if (clients[owner[k]].fd == pfds[k].fd)
                    read_client(owner[k]);
    }
    close(listen_fd);
    return 0;
}