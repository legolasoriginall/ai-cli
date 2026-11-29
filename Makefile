.PHONY: install test check lint clean

install:
	bash install.sh

check:
	bash -n ai
	python3 -m py_compile ai_engine.py ai_utils.py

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
