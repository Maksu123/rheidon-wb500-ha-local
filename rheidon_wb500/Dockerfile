# Same image for the add-on and for Docker Compose.
FROM python:3.13-alpine
RUN apk add --no-cache tzdata
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY central.py entities.py main.py protocol.py ./
CMD ["python", "-u", "main.py"]
