FROM python:3.10-slim

RUN pip install mysql-connector-python

WORKDIR /app
COPY server.py sfx.py ./
CMD ["python3", "server.py"]