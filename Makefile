# Makefile — local entry points for the skill security scanner.
#
# Mirrors the CI scan workflow: same policy file, same hash-locked deps,
# same --fail-on-severity threshold, same scan-output/<plugin>/findings.json
# layout. A clean local scan should match what CI produces on the same SHA.
#
# Usage:
#   make help                       # show targets
#   make scan PLUGIN=build          # scan one plugin
#   make scan-all                   # scan every plugins/<name>/
#   make scan-clean                 # remove scan-output/
#   make suite                      # run every test and eval together (evals cost money)

SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
MAKEFLAGS += --no-builtin-rules --no-builtin-variables --warn-undefined-variables
.DELETE_ON_ERROR:
.DEFAULT_GOAL := help

include versions.mk

PLUGIN ?=
SCAN_OUTPUT_DIR ?= scan-output
POLICY_FILE ?= policy/skill-scan-policy.yml
REQUIREMENTS_LOCK ?= .github/scripts/requirements.lock
REQUIREMENTS_TXT ?= .github/scripts/requirements.txt
SKILL_SCANNER ?= skill-scanner
FAIL_ON_SEVERITY ?= high

.PHONY: help scan scan-all scan-clean claude suite test

PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
CLAUDE ?= claude
SUITE_OUTPUT_DIR ?= suite-output
EVAL_MAX_USD ?= 20
EVAL_ARGS ?=
# Named explicitly: pytest skips any directory called `build` when it recurses.
TEST_DIRS := plugins/wiki plugins/build $(wildcard scripts)
# importlib: test files in different skills share names. PATH: finds tools
# installed in .venv.
RUN_TESTS = PATH="$(CURDIR)/.venv/bin:$$PATH" $(PYTHON) -m pytest $(TEST_DIRS) --import-mode=importlib -q -rs
EVAL_PLUGINS := $(patsubst %/evals/,%,$(wildcard plugins/*/evals/))

PLUGIN_DIRS := $(wildcard plugins/*)
PLUGIN_DIR_FLAGS := $(addprefix --plugin-dir ,$(PLUGIN_DIRS))
ARGS ?=

help: ## Show this help and exit
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*## / {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

claude: ## Launch claude with every plugins/*/ loaded (ARGS="..." for extra flags)
	@if [[ -z "$(PLUGIN_DIRS)" ]]; then \
		echo "error: no plugins/ subdirectories found" >&2; \
		exit 2; \
	fi
	exec claude $(PLUGIN_DIR_FLAGS) $(ARGS)

test: ## Run every test (free)
	@$(RUN_TESTS)

scan: ## Scan one plugin (PLUGIN=<name> required)
	if [[ -z "$(PLUGIN)" ]]; then \
		echo "error: PLUGIN=<name> is required" >&2; \
		exit 2; \
	fi
	if [[ ! -d "plugins/$(PLUGIN)" ]]; then \
		echo "error: plugins/$(PLUGIN) does not exist" >&2; \
		exit 2; \
	fi
	if [[ -z "$${ANTHROPIC_API_KEY:-}" ]]; then \
		echo "error: ANTHROPIC_API_KEY must be set" >&2; \
		exit 2; \
	fi
	@mkdir -p "$(SCAN_OUTPUT_DIR)/$(PLUGIN)"
	@echo "── prohibited-files check ──"
	@PLUGIN_DIR="plugins/$(PLUGIN)" \
	 POLICY_FILE="$(POLICY_FILE)" \
	 FINDINGS_OUT="$(SCAN_OUTPUT_DIR)/$(PLUGIN)/findings.json" \
		bash .github/scripts/check-prohibited-files.sh
	@echo "── skill-scanner ──"
	SKILL_SCANNER_LLM_MODEL="$(SCAN_MODEL)" \
	SKILL_SCANNER_LLM_API_KEY="$$ANTHROPIC_API_KEY" \
		$(SKILL_SCANNER) scan-all \
			"plugins/$(PLUGIN)" \
			--recursive \
			--use-llm \
			--format json \
			--output "$(SCAN_OUTPUT_DIR)/$(PLUGIN)/findings.json" \
			--fail-on-severity $(FAIL_ON_SEVERITY)
	@echo "findings written to $(SCAN_OUTPUT_DIR)/$(PLUGIN)/findings.json"

scan-all: ## Scan every plugins/<name>/
	@echo "scanning all plugins..."
	@for plugin in plugins/*/; do \
		name=$$(basename $$plugin); \
		echo "── $$name ──"; \
		$(MAKE) --no-print-directory scan PLUGIN="$$name" || true; \
	done
	@# `|| true` above so one plugin's HIGH finding does not abort the rest;
	@# each plugin's exit status is preserved in its findings.json.
	@echo "done. review $(SCAN_OUTPUT_DIR)/<plugin>/findings.json for each plugin."

scan-clean: ## Remove the scan-output tree
	[[ -n "$(SCAN_OUTPUT_DIR)" ]] || { echo "SCAN_OUTPUT_DIR is empty; refusing to rm" >&2; exit 1; }
	rm -rf -- "$(SCAN_OUTPUT_DIR)"
	@echo "removed $(SCAN_OUTPUT_DIR)"

suite: ## Run all tests (in background) and evals; report both (EVAL_ARGS="..." for extra flags)
	@out="$(SUITE_OUTPUT_DIR)/$$(date +%Y-%m-%dT%H-%M-%S)"; \
	mkdir -p "$$out"; \
	$(RUN_TESTS) >"$$out/tests.log" 2>&1 & \
	tests_pid=$$!; \
	eval_summary=""; \
	for plugin in $(EVAL_PLUGINS); do \
		name=$$(basename "$$plugin"); \
		echo "── evals: $$name ──"; \
		rc=0; \
		$(CLAUDE) plugin eval "$$plugin" --ablation none --no-publish \
			--max-cost-usd "$(EVAL_MAX_USD)" \
			--output-dir "$$PWD/$$out/evals/$$name" $(EVAL_ARGS) || rc=$$?; \
		case $$rc in \
			0) result="passed" ;; \
			1) result="failed or did not run (see the table above)" ;; \
			2) result="partial (cost cap or sign-in)" ;; \
			*) result="stopped (exit $$rc)" ;; \
		esac; \
		eval_summary="$$eval_summary  $$name: $$result"$$'\n'; \
	done; \
	tests_rc=0; wait "$$tests_pid" || tests_rc=$$?; \
	echo; echo "── suite summary ──"; \
	echo "Tests: $$(tail -n 1 "$$out/tests.log")"; \
	[[ $$tests_rc -eq 0 ]] || echo "  details: $$out/tests.log"; \
	echo "Evals:"; printf '%s' "$${eval_summary:-  none found$$'\n'}"; \
	echo "Output: $$out"; \
	exit $$tests_rc
	@# Exit status follows the tests only; evals inform and never block.
