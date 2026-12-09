.DEFAULT_GOAL := help
.PHONY: help sync lint test test-slow clean

# Variables listed by make help (#> lines).
#> MODULE              test: a core (fir, iir, fft, lms, viterbi, vq_ts)
#> JOBS                parallel pytest workers (default 4)
#> PYTEST_ARGS         pytest options (default -n $(JOBS))
#> UVM_SEED            dv/uvm seed (default random)
#> UVM_ITEMS           dv/uvm items per sequence (default 150)

MODULE ?=
PY = dv scripts

export JOBS ?= 4
export PYTEST_ARGS ?= -n $(JOBS)

UVMTEST = $(wildcard dv/uvm/$(MODULE)/test_*.py)
ifeq ($(MODULE),)
TESTSEL = -m 'not slow'
else ifneq ($(UVMTEST),)
TESTSEL = uvm/$(MODULE) -m 'not slow'
else
TESTSEL = -k "test_$(MODULE)"
endif

help: ## show this help
	@awk '/^[a-z-]+:.*## /{split($$0, a, ":.*## "); printf "  %-10s %s\n", a[1], a[2]} \
		/^#> /{v = v "  " substr($$0, 4) "\n"} END{printf "\nVariables (make <target> VAR=value)\n%s", v}' $(MAKEFILE_LIST)

sync: ## create the Python environment (uv sync)
	uv sync

lint: ## RTL (verilator, plus yosys if installed) and Python (ruff)
	scripts/lint_rtl.sh
	uvx ruff check --quiet $(PY)

test: ## tests of MODULE=<core> (its dv/uvm suite), else everything not marked slow
	cd dv && uv run -m pytest -q $(TESTSEL) $(PYTEST_ARGS)

test-slow: ## every test marked slow
	cd dv && uv run -m pytest -q -m slow $(PYTEST_ARGS)

clean: ## remove simulation outputs
	rm -rf dv/sim_build dv/results.xml dv/.pytest_cache dv/__pycache__ results.xml .pytest_cache
