FROM python:latest

RUN apt-get update && apt-get install -y python3-tk

WORKDIR /app
COPY adclientcli.py adclientgui.py ./

CMD ["python", "adclientgui.py"]