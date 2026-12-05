# The dashboard + Python code. The three databases are separate containers (docker-compose.yml).
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV DDB_IN_DOCKER=1 DDB_MODE=docker PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "app.py"]
