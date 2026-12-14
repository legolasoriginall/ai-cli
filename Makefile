.PHONY: install test check lint clean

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

cache:
	ai cache

cache-clear:
	ai cache clear

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	rm -rf .pytest_cache
