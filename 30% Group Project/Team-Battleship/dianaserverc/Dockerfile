FROM gcc:latest

WORKDIR /app

# Copy C source code into the container
COPY dianaserver.c identity.txt ./

# Compile the C program
RUN gcc -Wall -o dianaserver dianaserver.c

# Run the bridge
CMD ["./dianaserver", "9003", "main-game-c", "9001", "identity.txt"]
