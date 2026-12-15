.PHONY: install test test-all check lint clean hooks coverage

install:
	bash install.sh

check:
	bash -n ai
	bash -n run
	python3 -m py_compile *.py
	python3 scripts/review_gate.py

test: check
	python3 -m pip install -q pytest
	python3 -m pytest -q tests

# Full local gate in one command: lint + types + tests + shell syntax.
# This is the same sequence CI runs (see scripts/review_gate.py).
test-all:
	python3 scripts/review_gate.py

# Coverage report (same flags as the CI coverage step, incl. the 30% gate).
coverage:
	python3 -m pip install -q pytest-cov
	python3 -m pytest tests/ -q --cov=. --cov-report=term-missing --cov-fail-under=30

# Install the pre-commit hook that runs review_gate.py before every commit.
hooks:
	python3 -m pip install -q pre-commit
	pre-commit install

cache:
	ai cache

cache-clear:
	ai cache clear

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	rm -rf .pytest_cache
