FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/queueflow.sqlite3 \
    HOST=0.0.0.0 \
    PORT=8080

WORKDIR /app
COPY app.py .
RUN mkdir /data \
    && useradd --system --uid 10001 --no-create-home queueflow \
    && chown queueflow:queueflow /data

USER 10001:10001
EXPOSE 8080
CMD ["python", "app.py"]
