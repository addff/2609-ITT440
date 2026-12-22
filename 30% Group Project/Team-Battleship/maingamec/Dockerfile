FROM gcc:latest

# Install MySQL development headers
RUN apt-get update && apt-get install -y default-libmysqlclient-dev

WORKDIR /app
COPY server.c .

# Compile the server and link the MySQL client library (-lmysqlclient)
RUN gcc -Wall -o server server.c -lmysqlclient

CMD ["./server"]