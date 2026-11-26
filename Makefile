.PHONY: install test lint typecheck check demo

install:
	uv sync

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

check: lint typecheck test

demo:
	uv run mpesa-ledger demo --out demo-data
	uv run mpesa-ledger --home demo-data/home import demo-data/messages.xml
	uv run mpesa-ledger --home demo-data/home categorise
	uv run mpesa-ledger --home demo-data/home report --month 2025-02 --synthetic --out demo-data/report.html
	@echo "Open demo-data/report.html"
