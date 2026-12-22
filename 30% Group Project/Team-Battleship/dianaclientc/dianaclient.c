
#include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <poll.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <ctype.h>

#define DEFAULT_PORT 9003
#define GRID 10

static char own_board[GRID][GRID];
static char enemy_view[GRID][GRID];
static char my_name[32] = "";

static int placing = 1;
static int game_over = 0;
static int awaiting_play_again = 0;
static int choosing_mode = 0;
static int mode_selection_requested = 0;

/* -------------------------------------------------- */
/* BOARD FUNCTIONS                                    */
/* -------------------------------------------------- */

static void clear_boards(void)
{
    int r, c;

    for (r = 0; r < GRID; r++)
    {
        for (c = 0; c < GRID; c++)
        {
            own_board[r][c] = '.';
            enemy_view[r][c] = '.';
        }
    }
}

static void print_board(const char *title, char board[GRID][GRID])
{
    int r, c;

    printf("%s\n   ", title);

    for (c = 0; c < GRID; c++)
        printf("%2d", c);

    printf("\n");

    for (r = 0; r < GRID; r++)
    {
        printf("%2d ", r);

        for (c = 0; c < GRID; c++)
            printf(" %c", board[r][c]);

        printf("\n");
    }
}

static void print_both_boards(void)
{
    print_board("Your board (S=ship X=hit O=miss):", own_board);

    if (!placing)
    {
        printf("\n");
        print_board("Enemy view (X=hit O=miss):", enemy_view);
    }

    printf("> ");
    fflush(stdout);
}

/* -------------------------------------------------- */
/* SHIP PLACEMENT DISPLAY                             */
/* -------------------------------------------------- */

static void mark_cells_from_list(const char *list)
{
    int r, c, consumed;
    const char *p = list;

    while (sscanf(p, "%d,%d%n", &r, &c, &consumed) == 2)
    {
        if (r >= 0 && r < GRID && c >= 0 && c < GRID)
            own_board[r][c] = 'S';

        p += consumed;

        while (*p == ' ')
            p++;
    }
}

/* -------------------------------------------------- */
/* GAME MODE MENU                                     */
/* -------------------------------------------------- */

static void show_mode_menu(void)
{
    printf("\n");
    printf("==================================================\n");
    printf("                    GAME MODE\n");
    printf("==================================================\n");
    printf("\n");
    printf("    [1] VS COMPUTER\n");
    printf("    [2] VS PLAYER\n");
    printf("\n");
    printf("--------------------------------------------------\n");
    printf("    Choose your game mode (1-2): ");
    fflush(stdout);
}

/* -------------------------------------------------- */
/* SERVER MESSAGE HANDLER                             */
/* -------------------------------------------------- */

static int handle_server_line(char *line)
{
    char word1[32], kind[8], who[32];
    int row, col;

    printf("%s\n", line);

    if (strncmp(line, "OK placed ", 10) == 0)
    {
        char *rest = line + 10;
        char *sp = strchr(rest, ' ');

        if (sp != NULL)
        {
            mark_cells_from_list(sp + 1);
            return 1;
        }
    }
    else if (sscanf(line, "RESULT %7s %d %d by %31s",
                    kind, &row, &col, who) == 4)
    {
        if (row >= 0 && row < GRID && col >= 0 && col < GRID)
        {
            char mark = (strcmp(kind, "HIT") == 0) ? 'X' : 'O';

            if (strcmp(who, my_name) == 0)
                enemy_view[row][col] = mark;
            else
                own_board[row][col] = mark;

            return 1;
        }
    }
    else if (sscanf(line, "PLACE_NEXT %31s", word1) == 1)
    {
        placing = 1;
        return 1;
    }
    else if (strncmp(line, "ALL_PLACED", 10) == 0)
    {
        placing = 0;
        return 1;
    }
    else if (strncmp(line, "=== Game started", 16) == 0)
    {
        placing = 0;
        return 1;
    }
    else if (strcmp(line, "TURN you") == 0 ||
             strcmp(line, "TURN opponent") == 0)
    {
        return 1;
    }
    else if (strcmp(line, "CHOOSE_MODE") == 0)
    {
        mode_selection_requested = 1;

        if (!awaiting_play_again)
        {
            choosing_mode = 1;
            show_mode_menu();
        }

        return 0;
    }
    else if (strncmp(line, "MODE_SELECTED", 13) == 0)
    {
        return 0;
    }
    else if (strncmp(line, "WAITING", 7) == 0)
    {
        return 0;
    }
    else if (strcmp(line, "WIN") == 0)
    {
        printf("\n*** CONGRATULATIONS! YOU WON! ***\n");

        placing = 0;
        game_over = 1;
        awaiting_play_again = 1;

        return 1;
    }
    else if (strcmp(line, "LOSE") == 0)
    {
        printf("\n*** You lost. Better luck next time! ***\n");

        placing = 0;
        game_over = 1;
        awaiting_play_again = 1;

        return 1;
    }
    else if (strncmp(line, "OK Welcome ", 11) == 0)
    {
        sscanf(line + 11, "%31[^!]", my_name);
        placing = 1;

        printf("Connected as: %s\n", my_name);

        return 0;
    }

    return 0;
}

/* -------------------------------------------------- */
/* VIEW PLAYER SCORE                                  */
/* -------------------------------------------------- */

static void view_player_score(int sock)
{
    char line[1024];
    int received_end = 0;

    printf("\n");
    printf("==================================================\n");
    printf("                  YOUR SCORE HISTORY\n");
    printf("==================================================\n");

    send(sock, "VIEW_SCORE\n", 11, 0);

    while (!received_end)
    {
        size_t len = 0;
        char ch;

        while (len < sizeof(line) - 1)
        {
            ssize_t n = recv(sock, &ch, 1, 0);

            if (n <= 0)
            {
                printf("\nDisconnected from server.\n");
                return;
            }

            if (ch == '\n')
                break;

            if (ch != '\r')
                line[len++] = ch;
        }

        line[len] = '\0';

        if (strcmp(line, "CHOOSE_MODE") == 0)
        {
            mode_selection_requested = 1;
        }
        else if (strncmp(line, "OK Welcome ", 11) == 0)
        {
            handle_server_line(line);
        }
        else if (strcmp(line, "SCORE_BEGIN") == 0)
        {
            printf("\n%-20s %-20s %-12s %-10s\n",
                   "NAME", "DATETIME", "WIN/LOSS", "SCORE");

            printf("----------------------------------------------------------------\n");
        }
        else if (strncmp(line, "SCORE_ROW|", 10) == 0)
        {
            char *name;
            char *datetime;
            char *result;
            char *score;

            name = strtok(line + 10, "|");
            datetime = strtok(NULL, "|");
            result = strtok(NULL, "|");
            score = strtok(NULL, "|");

            if (name && datetime && result && score)
            {
                printf("%-20s %-20s %-12s %-10s\n",
                       name, datetime, result, score);
            }
        }
        else if (strncmp(line, "SCORE_EMPTY", 11) == 0)
        {
            printf("\nNo score records found yet.\n");
        }
        else if (strncmp(line, "SCORE_ERROR", 11) == 0)
        {
            printf("\n%s\n", line);
        }
        else if (strcmp(line, "SCORE_END") == 0)
        {
            received_end = 1;
        }
        else if (line[0] != '\0')
        {
            printf("%s\n", line);
        }
    }

    printf("----------------------------------------------------------------\n");
    printf("\n");
}

/* -------------------------------------------------- */
/* MANUAL                                             */
/* -------------------------------------------------- */

static void print_manual_body(void)
{
    printf("\n");
    printf("==================================================\n");
    printf("             BATTLESHIP GAME MANUAL\n");
    printf("==================================================\n");

    printf("\n[1] SHIP PLACEMENT\n");
    printf("----------------------------------------------\n");
    printf("Command: PLACE row col H/V\n");
    printf("Place your ships on the 10x10 grid.\n");
    printf("H = Horizontal | V = Vertical\n");

    printf("\n[2] GAMEPLAY\n");
    printf("----------------------------------------------\n");
    printf("Take turns attacking your opponent.\n");
    printf("Command: FIRE row col\n");
    printf("X = Hit | O = Miss\n");

    printf("\n[3] HOW TO WIN\n");
    printf("----------------------------------------------\n");
    printf("Destroy all your opponent's ships to win!\n");

    printf("\n[4] ADDITIONAL COMMANDS\n");
    printf("----------------------------------------------\n");
    printf("HELP  - Display available instructions.\n");
    printf("board - Redraw your boards.\n");
    printf("QUIT  - Exit the game.\n");

    printf("\n==================================================\n");
    printf("             GOOD LUCK, CAPTAIN!\n");
    printf("==================================================\n");
}

static void show_welcome(void)
{
    printf("\n");
    printf("==================================================\n");
    printf("       WELCOME TO BATTLESHIP MULTIPLAYER!\n");
    printf("                     C EDITION\n");
    printf("==================================================\n");
    printf("\n");
    printf("                 READY FOR BATTLE?\n");
    printf("\n");
    printf("--------------------------------------------------\n");
    printf("                    MAIN MENU\n");
    printf("--------------------------------------------------\n");
    printf("\n");
    printf("    [1] START GAME\n");
    printf("    [2] HOW TO PLAY\n");
    printf("    [3] VIEW SCORE\n");
    printf("    [4] EXIT GAME\n");
    printf("\n");
    printf("--------------------------------------------------\n");
    printf("    Enter your choice (1-4): ");
    fflush(stdout);
}

static void show_manual_main_menu(void)
{
    print_manual_body();

    printf("\nPress ENTER to return to the main menu...");
    fflush(stdout);

    int c;

    while ((c = getchar()) != '\n' && c != EOF)
    {
    }
}

/* -------------------------------------------------- */
/* MAIN                                               */
/* -------------------------------------------------- */

int main(int argc, char *argv[])
{
    const char *host = (argc > 1) ? argv[1] : "127.0.0.1";
    int port = (argc > 2) ? atoi(argv[2]) : DEFAULT_PORT;

    struct sockaddr_in server;
    struct hostent *he;
    struct pollfd p[2];

    char buf[1024];
    char recv_buf[2048];

    size_t recv_len = 0;
    int sock;

    clear_boards();

    sock = socket(AF_INET, SOCK_STREAM, 0);

    if (sock < 0)
    {
        perror("socket");
        return 1;
    }

    he = gethostbyname(host);

    if (he != NULL)
    {
        memcpy(&server.sin_addr, he->h_addr_list[0], he->h_length);
    }
    else if (inet_pton(AF_INET, host, &server.sin_addr) <= 0)
    {
        fprintf(stderr, "Cannot resolve host: %s\n", host);
        close(sock);
        return 1;
    }

    server.sin_family = AF_INET;
    server.sin_port = htons((unsigned short)port);

    if (connect(sock, (struct sockaddr *)&server, sizeof(server)) < 0)
    {
        perror("connect");
        close(sock);
        return 1;
    }

    /* -------------------------------------------------- */
    /* MAIN MENU                                          */
    /* -------------------------------------------------- */

    int choice = 0;

    for (;;)
    {
        show_welcome();

        char line[8];

        if (fgets(line, sizeof(line), stdin) == NULL)
        {
            close(sock);
            return 0;
        }

        choice = atoi(line);

        if (choice == 1)
            break;

        if (choice == 2)
        {
            show_manual_main_menu();
            continue;
        }

        if (choice == 3)
        {
            view_player_score(sock);
            continue;
        }

        if (choice == 4)
        {
            send(sock, "QUIT\n", 5, 0);
            close(sock);
            return 0;
        }

        printf("Invalid choice.\n");
    }

    printf("\nWhile placing: PLACE row col H/V   (type 'board' or 'help' anytime)\n");
    printf("While playing: FIRE row col | QUIT\n\n");

    if (mode_selection_requested)
    {
        choosing_mode = 1;
        show_mode_menu();
    }

    p[0].fd = STDIN_FILENO;
    p[0].events = POLLIN;

    p[1].fd = sock;
    p[1].events = POLLIN;

    /* -------------------------------------------------- */
    /* GAME LOOP                                          */
    /* -------------------------------------------------- */

    for (;;)
    {
        ssize_t n;

        if (poll(p, 2, -1) < 0)
            break;

        /* RECEIVE SERVER MESSAGES */

        if (p[1].revents & (POLLIN | POLLHUP))
        {
            n = recv(sock, recv_buf + recv_len,
                     sizeof(recv_buf) - 1 - recv_len, 0);

            if (n <= 0)
            {
                printf("\nDisconnected from server.\n");
                break;
            }

            recv_len += (size_t)n;
            recv_buf[recv_len] = '\0';

            int should_redraw = 0;
            char *start = recv_buf;
            char *nl;

            while ((nl = strchr(start, '\n')) != NULL)
            {
                *nl = '\0';

                if (nl > start && nl[-1] == '\r')
                    nl[-1] = '\0';

                if (start[0] != '\0')
                {
                    if (handle_server_line(start))
                        should_redraw = 1;
                }

                start = nl + 1;
            }

            size_t rem = (size_t)(recv_buf + recv_len - start);

            if (rem > 0 && start != recv_buf)
                memmove(recv_buf, start, rem);

            recv_len = rem;
            recv_buf[recv_len] = '\0';

            if (should_redraw)
                print_both_boards();

            if (awaiting_play_again)
            {
                printf("\nPlay again? (y/n): ");
                fflush(stdout);
            }
        }

        /* RECEIVE USER INPUT */

        if (p[0].revents & POLLIN)
        {
            n = read(STDIN_FILENO, buf, sizeof(buf) - 1);

            if (n <= 0)
                break;

            buf[n] = '\0';

            char *cmd_line = strtok(buf, "\n");

            while (cmd_line != NULL)
            {
                size_t clen = strcspn(cmd_line, "\r");
                cmd_line[clen] = '\0';

                /* PLAY AGAIN */

                if (awaiting_play_again)
                {
                    if (cmd_line[0] == 'y' || cmd_line[0] == 'Y')
                    {
                        awaiting_play_again = 0;
                        game_over = 0;
                        placing = 1;

                        clear_boards();

                        printf("\nPreparing a new game...\n");

                        if (mode_selection_requested)
                        {
                            choosing_mode = 1;
                            show_mode_menu();
                        }
                    }
                    else if (cmd_line[0] == 'n' || cmd_line[0] == 'N')
                    {
                        send(sock, "QUIT\n", 5, 0);
                        close(sock);
                        return 0;
                    }
                    else
                    {
                        printf("Please answer y or n: ");
                        fflush(stdout);
                    }
                }

                /* GAME MODE SELECTION */

                else if (choosing_mode)
                {
                    if (strcmp(cmd_line, "1") == 0)
                    {
                        send(sock, "MODE 1\n", 7, 0);

                        choosing_mode = 0;
                        mode_selection_requested = 0;

                        printf("\nSelected: VS COMPUTER\n");
                        printf("Waiting for ship placement instructions...\n");
                    }
                    else if (strcmp(cmd_line, "2") == 0)
                    {
                        send(sock, "MODE 2\n", 7, 0);

                        choosing_mode = 0;
                        mode_selection_requested = 0;

                        printf("\nSelected: VS PLAYER\n");
                        printf("Waiting for ship placement instructions...\n");
                    }
                    else
                    {
                        printf("Invalid choice. Please enter 1 or 2: ");
                        fflush(stdout);
                    }
                }

                /* NORMAL GAME COMMANDS */

                else if (strcasecmp(cmd_line, "board") == 0)
                {
                    print_both_boards();
                }
                else if (strcasecmp(cmd_line, "help") == 0)
                {
                    print_manual_body();
                    print_both_boards();
                }
                else if (cmd_line[0] != '\0')
                {
                    char out[300];

                    int len = snprintf(out, sizeof(out), "%s\n", cmd_line);

                    if (len > 0 && len < (int)sizeof(out))
                        send(sock, out, (size_t)len, 0);
                }

                cmd_line = strtok(NULL, "\n");
            }
        }
    }

    close(sock);
    return 0;
}
