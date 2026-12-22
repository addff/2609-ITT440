FROM gcc:latest

WORKDIR /app

# Copy C source code into the container
COPY waniserver.c identity.txt ./

# Compile the C program
RUN gcc -Wall -o waniserver waniserver.c

# Run the bridge
CMD ["./waniserver", "9004", "main-game-c", "9001", "identity.txt"]
