PYTHON ?= .venv/bin/python
XZPACK = $(PYTHON) src/xzpack.py
N ?= 1

.PHONY: install examples server demo test test-base test-client lint demo-client

install:
	python3 -m venv .venv
	$(PYTHON) -m pip install -r requirements.txt

examples:
	$(XZPACK) results/text.xz < examples/text.txt
	$(XZPACK) results/profiles.xz < examples/profiles.json
	$(XZPACK) results/access.xz < examples/access.csv
	head -c 4096 /dev/urandom | $(XZPACK) results/random.xz
	$(XZPACK) results/empty.xz < /dev/null

server:
	$(PYTHON) src/app.py --interval $(N)

demo:
	$(PYTHON) src/demo.py

test:
	$(PYTHON) -m coverage run -m pytest
	$(PYTHON) -m coverage report --fail-under=100

test-base:
	$(PYTHON) -m coverage run -m pytest --ignore=tests/test_async_client.py
	$(PYTHON) -m coverage report

test-client:
	$(PYTHON) -m pytest -q tests/test_async_client.py

lint:
	$(PYTHON) -m flake8 src tests examples

demo-client:
	PYTHONPATH=src $(PYTHON) examples/demo_client.py
