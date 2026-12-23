.PHONY: test build run down

test:
	python -m unittest discover -s tests -v

build:
	docker build -t queueflow:local .

run:
	docker compose up --build

down:
	docker compose down
