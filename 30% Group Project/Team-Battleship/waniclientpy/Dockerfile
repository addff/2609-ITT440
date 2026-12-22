FROM python:latest

RUN apt-get update && apt-get install -y python3-tk

WORKDIR /app
COPY waniclientcli.py waniclientgui.py ./

CMD ["python", "waniclientcli.py"]