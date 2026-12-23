import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import create_server


class QueueFlowApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = str(Path(self.temp_dir.name) / "jobs.sqlite3")
        self.server = create_server("127.0.0.1", 0, database_path)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp_dir.cleanup()

    def request(self, path, method="GET", payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        try:
            response = urlopen(request)
        except HTTPError as error:
            return error.code, json.loads(error.read())
        with response:
            body = response.read()
            return response.status, json.loads(body) if body else None

    def test_job_lifecycle_persists_and_filters_jobs(self):
        status, job = self.request("/jobs", "POST", {"task": "build image"})
        self.assertEqual(status, 201)
        self.assertEqual(job["status"], "pending")

        status, claimed = self.request("/jobs/claim", "POST")
        self.assertEqual(status, 200)
        self.assertEqual(claimed["id"], job["id"])
        self.assertEqual(claimed["status"], "running")

        status, completed = self.request(f"/jobs/{job['id']}/complete", "POST")
        self.assertEqual((status, completed["status"]), (200, "completed"))

        status, jobs = self.request("/jobs?status=completed")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in jobs], [job["id"]])

    def test_invalid_job_and_illegal_transition_are_rejected(self):
        status, error = self.request("/jobs", "POST", {"task": "  "})
        self.assertEqual(status, 400)
        self.assertIn("task", error["error"])

        _, job = self.request("/jobs", "POST", {"task": "deploy"})
        status, error = self.request(f"/jobs/{job['id']}/complete", "POST")
        self.assertEqual(status, 409)
        self.assertIn("running", error["error"])

    def test_empty_queue_and_probes(self):
        self.assertEqual(self.request("/jobs/claim", "POST"), (204, None))
        self.assertEqual(self.request("/healthz"), (200, {"status": "ok"}))
        self.assertEqual(self.request("/readyz"), (200, {"status": "ready"}))


if __name__ == "__main__":
    unittest.main()
