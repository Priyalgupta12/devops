# QueueFlow

QueueFlow is a tiny persistent job queue API built with Python's standard library and SQLite. It is a hands-on DevOps lab for testing a service, packaging it as a non-root container, running it with Compose, and deploying it with Kubernetes health probes.

It is an educational single-instance example, not a production queue: it has no authentication, worker retry policy, or shared database. Keep it on localhost or inside a trusted cluster. The Kubernetes example stores data in `emptyDir`, so jobs are lost when the pod is replaced.

## Run locally

Requirements: Python 3.12 or Docker with the Compose plugin.

```bash
make test
make run
```

The service listens on <http://localhost:8080>. Compose stores the SQLite database in a named volume. Stop the container with `make down`; remove its stored jobs with `docker compose down --volumes`.

To run without Docker:

```bash
DB_PATH=./queueflow.sqlite3 python app.py
```

## API

Create a job:

```bash
curl -X POST http://localhost:8080/jobs \
  -H 'Content-Type: application/json' \
  -d '{"task":"build the release image"}'
```

Claim the oldest pending job (returns `204 No Content` when the queue is empty):

```bash
curl -X POST http://localhost:8080/jobs/claim
```

Complete a claimed job using its returned ID, list jobs, or filter by `pending`, `running`, and `completed`:

```bash
curl -X POST http://localhost:8080/jobs/1/complete
curl 'http://localhost:8080/jobs?status=completed'
```

`GET /healthz` checks that the process responds. `GET /readyz` checks SQLite availability and is suitable as a readiness probe.

## Container and Kubernetes

```bash
make build
kubectl apply -f k8s/
kubectl rollout status deployment/queueflow
kubectl port-forward service/queueflow 8080:8080
```

Build the `queueflow:local` image in the same container runtime used by the cluster before applying the manifests. The deployment intentionally uses one replica and ephemeral storage because SQLite is not a shared multi-replica datastore. For a durable or scaled deployment, replace it with a managed database and add authentication.

## CI

The GitHub Actions workflow runs the unit tests and builds the container for changes under this project on pushes and pull requests to `main`.
