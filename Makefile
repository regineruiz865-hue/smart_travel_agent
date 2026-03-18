.PHONY: install test lint run clean

install:
	pip install -e ".[dev]"

test:
	pytest tests/ -v --cov=smart_travel --cov-report=term-missing

test-tools:
	pytest tests/test_tools.py -v

lint:
	ruff check smart_travel/ tests/
	ruff format --check smart_travel/ tests/

fmt:
	ruff format smart_travel/ tests/

run:
	uvicorn api.main:app --reload --port 8000

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
	rm -rf .pytest_cache .coverage htmlcov/
