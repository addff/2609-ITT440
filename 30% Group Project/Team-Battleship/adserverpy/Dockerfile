FROM python:latest

WORKDIR /app

# Copy Python source code
COPY adserver.py identity.txt ./

# Run Python bridge
CMD ["python", "adserver.py", "9005", "main-game-python", "9001", "identity.txt"]
