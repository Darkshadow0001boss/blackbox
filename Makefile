ifeq ($(OS),Windows_NT)
	VENV_BIN := .venv/Scripts
	PYTHON := $(VENV_BIN)/python.exe
	PIP := $(VENV_BIN)/pip.exe
	PYTEST := $(VENV_BIN)/pytest.exe
	UVICORN := $(VENV_BIN)/uvicorn.exe
	SYS_PY := py -3.12
else
	VENV_BIN := .venv/bin
	PYTHON := $(VENV_BIN)/python
	PIP := $(VENV_BIN)/pip
	PYTEST := $(VENV_BIN)/pytest
	UVICORN := $(VENV_BIN)/uvicorn
	SYS_PY := python3
endif

.PHONY: setup server web web-build seed seed-fresh demo test mcp

setup:
	$(SYS_PY) -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -e sdk -e "server[dev]"
	cd web && npm install

server:
	$(UVICORN) blackbox_server.main:app --reload --host 0.0.0.0 --port 8000

web:
	cd web && npm run dev

web-build:
	cd web && npm run build

seed:
	$(PYTHON) examples/seed_demo.py

seed-fresh:
	$(PYTHON) examples/seed_demo.py --fresh

demo: web-build
	$(PYTHON) examples/seed_demo.py --demo

test:
	$(PYTEST) server/tests -v

mcp:
	$(PYTHON) -m blackbox_server.mcp_server
