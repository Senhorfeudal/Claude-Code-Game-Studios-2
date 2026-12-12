# Local checks mirroring .github/workflows/tests.yml.
#
#   make check      tests + generated-layer drift + shell syntax + port checks
#   make tests      Python regression suite only
#   make port       structural OpenCode port checks
#   make generated  regenerate the OpenCode layer and fail on drift
#   make shell      bash -n on every shell script
#
# The venv is created on first use and lives in .venv/ (gitignored).

VENV ?= .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

.PHONY: check tests port generated shell clean

$(VENV)/.installed: tests/requirements.txt
	python3 -m venv $(VENV)
	$(PIP) install -q -r tests/requirements.txt
	touch $(VENV)/.installed

tests: $(VENV)/.installed
	$(PY) -m unittest discover -s tests -p 'test_*.py'

# Expects a clean tree: it regenerates the layer and fails on any diff.
generated:
	python3 .opencode/scripts/generate-opencode-layer.py
	git diff --exit-code -- .opencode

port:
	python3 .opencode/scripts/verify-port.py

shell:
	find .claude -name '*.sh' -type f -print0 | xargs -0 -n 1 bash -n

check: tests generated shell port

clean:
	rm -r $(VENV)
