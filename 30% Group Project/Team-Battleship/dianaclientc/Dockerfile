FROM gcc:latest

WORKDIR /app
COPY dianaclient.c .

RUN gcc -Wall -o dianaclient dianaclient.c

ENTRYPOINT ["./dianaclient"]