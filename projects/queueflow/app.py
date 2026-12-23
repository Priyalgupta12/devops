#!/usr/bin/env python3
"""A small SQLite-backed job queue for learning deployment workflows."""

from __future__ import annotations

import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


VALID_STATUSES = {"pending", "running", "completed"}
MAX_BODY_BYTES = 1_048_576


def connect(database_path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def initialize(database_path: str) -> None:
    with connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed')),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def create_handler(database_path: str) -> type[BaseHTTPRequestHandler]:
    class QueueFlowHandler(BaseHTTPRequestHandler):
        server_version = "QueueFlow/1.0"

        def send_json(self, status: int, body: dict[str, object] | list[dict[str, object]]) -> None:
            encoded = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def read_json(self) -> dict[str, object] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.send_json(400, {"error": "Invalid Content-Length"})
                return None
            if length <= 0 or length > MAX_BODY_BYTES:
                self.send_json(413 if length > MAX_BODY_BYTES else 400, {"error": "Request body must be between 1 byte and 1 MiB"})
                return None
            try:
                value = json.loads(self.rfile.read(length))
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.send_json(400, {"error": "Request body must be valid JSON"})
                return None
            if not isinstance(value, dict):
                self.send_json(400, {"error": "Request body must be a JSON object"})
                return None
            return value

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/healthz":
                self.send_json(200, {"status": "ok"})
                return
            if parsed.path == "/readyz":
                try:
                    with connect(database_path) as connection:
                        connection.execute("SELECT 1")
                except sqlite3.Error:
                    self.send_json(503, {"status": "unavailable"})
                    return
                self.send_json(200, {"status": "ready"})
                return
            if parsed.path != "/jobs":
                self.send_json(404, {"error": "Not found"})
                return

            requested_status = parse_qs(parsed.query).get("status", [None])[0]
            if requested_status is not None and requested_status not in VALID_STATUSES:
                self.send_json(400, {"error": "status must be pending, running, or completed"})
                return
            with connect(database_path) as connection:
                if requested_status:
                    rows = connection.execute(
                        "SELECT id, task, status, created_at, updated_at FROM jobs WHERE status = ? ORDER BY id",
                        (requested_status,),
                    ).fetchall()
                else:
                    rows = connection.execute(
                        "SELECT id, task, status, created_at, updated_at FROM jobs ORDER BY id"
                    ).fetchall()
            self.send_json(200, [dict(row) for row in rows])

        def do_POST(self) -> None:
            if self.path == "/jobs":
                body = self.read_json()
                if body is None:
                    return
                task = body.get("task")
                if not isinstance(task, str) or not task.strip() or len(task) > 500:
                    self.send_json(400, {"error": "task must be a non-empty string of at most 500 characters"})
                    return
                with connect(database_path) as connection:
                    cursor = connection.execute(
                        "INSERT INTO jobs (task, status) VALUES (?, 'pending')",
                        (task.strip(),),
                    )
                    job = connection.execute(
                        "SELECT id, task, status, created_at, updated_at FROM jobs WHERE id = ?",
                        (cursor.lastrowid,),
                    ).fetchone()
                self.send_json(201, dict(job))
                return

            if self.path == "/jobs/claim":
                with connect(database_path) as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    job = connection.execute(
                        "SELECT id, task, status, created_at, updated_at FROM jobs "
                        "WHERE status = 'pending' ORDER BY id LIMIT 1"
                    ).fetchone()
                    if job is None:
                        connection.commit()
                        self.send_response(204)
                        self.end_headers()
                        return
                    connection.execute(
                        "UPDATE jobs SET status = 'running', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (job["id"],),
                    )
                    claimed = connection.execute(
                        "SELECT id, task, status, created_at, updated_at FROM jobs WHERE id = ?",
                        (job["id"],),
                    ).fetchone()
                    connection.commit()
                self.send_json(200, dict(claimed))
                return

            prefix = "/jobs/"
            if self.path.startswith(prefix) and self.path.endswith("/complete"):
                job_id = self.path[len(prefix) : -len("/complete")]
                if not job_id.isdecimal():
                    self.send_json(404, {"error": "Not found"})
                    return
                with connect(database_path) as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    job = connection.execute(
                        "SELECT status FROM jobs WHERE id = ?", (int(job_id),)
                    ).fetchone()
                    if job is None:
                        connection.rollback()
                        self.send_json(404, {"error": "Job not found"})
                        return
                    if job["status"] != "running":
                        connection.rollback()
                        self.send_json(409, {"error": "Only running jobs can be completed"})
                        return
                    connection.execute(
                        "UPDATE jobs SET status = 'completed', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (int(job_id),),
                    )
                    connection.commit()
                self.send_json(200, {"id": int(job_id), "status": "completed"})
                return

            self.send_json(404, {"error": "Not found"})

        def log_message(self, format: str, *args: object) -> None:
            print(f"{self.address_string()} - {format % args}")

    return QueueFlowHandler


def create_server(host: str, port: int, database_path: str) -> ThreadingHTTPServer:
    initialize(database_path)
    return ThreadingHTTPServer((host, port), create_handler(database_path))


if __name__ == "__main__":
    server = create_server(
        os.getenv("HOST", "127.0.0.1"),
        int(os.getenv("PORT", "8080")),
        os.getenv("DB_PATH", "./queueflow.sqlite3"),
    )
    print(f"QueueFlow listening on {server.server_address[0]}:{server.server_address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
