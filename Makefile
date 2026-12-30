# Makefile — local entry points for the tests, evals and security scan.
#
# Usage:
#   make help                           # show targets
#   make test                           # every test (free)
#   make eval CONFIRM=yes               # evals (paid)
#   make scan CONFIRM=yes               # security scan of every plugin (paid)
#   make scan CONFIRM=yes PLUGIN=build  # security scan of one plugin (paid)
#   make all CONFIRM=yes                # tests, evals and scan, one summary (paid)
#   make scan-clean                     # remove scan-output/
#
# GitHub runs only the free checks. Evals and the scan run here.

SHELL := bash
# .SHELLFLAGS is left unset on purpose. macOS ships Make 3.81, which ignores it, so
# strict flags would apply only elsewhere, and there one failing eval or scan would
# end the recipe before the rest had run. Recipes handle errors explicitly.
MAKEFLAGS += --no-builtin-rules --no-builtin-variables --warn-undefined-variables
.DELETE_ON_ERROR:
.DEFAULT_GOAL := help

include versions.mk

PLUGIN ?=
ARGS ?=
# := so that an exported CONFIRM can't approve spending. Only the command line can.
CONFIRM := no

PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
CLAUDE ?= claude
SKILL_SCANNER ?= skill-scanner

POLICY_FILE ?= policy/skill-scan-policy.yml
FAIL_ON_SEVERITY ?= high
EVAL_MAX_USD ?= 20
EVAL_ARGS ?=

RUN_DIR := suite-output/$(shell date +%Y-%m-%dT%H-%M-%S)
EVAL_OUTPUT_DIR ?= $(RUN_DIR)/evals
SCAN_OUTPUT_DIR ?= scan-output

PLUGIN_DIRS := $(wildcard plugins/*)
PLUGIN_DIR_FLAGS := $(addprefix --plugin-dir ,$(PLUGIN_DIRS))
EVAL_PLUGINS ?= $(patsubst plugins/%/evals/,%,$(wildcard plugins/*/evals/))
SCAN_PLUGINS := $(if $(PLUGIN),$(PLUGIN),$(notdir $(PLUGIN_DIRS)))

# Named explicitly: pytest skips any directory called `build` when it recurses.
TEST_DIRS := plugins/wiki plugins/build tools
# importlib: test files in different skills share names. PATH: finds tools
# installed in .venv.
RUN_TESTS = PATH="$(CURDIR)/.venv/bin:$$PATH" $(PYTHON) -m pytest $(TEST_DIRS) --import-mode=importlib -q -rs
SUMMARIZE := $(PYTHON) tools/summarize_run.py
# `make all` sets this to no and prints one summary itself.
SUMMARY ?= yes

EVAL_PLAN := evals for: $(if $(strip $(EVAL_PLUGINS)),$(EVAL_PLUGINS),none found) (paid, capped at $$$(EVAL_MAX_USD) per plugin)
SCAN_PLAN := security scan of: $(SCAN_PLUGINS) (paid, no cost cap)

# $(call require_confirm,<target>,<what it would run>)
define require_confirm
@if [[ "$(CONFIRM)" != "yes" ]]; then \
	printf '%s\n' 'make $(1) would run:' $(2) 'Nothing was run. To go ahead: make $(1) CONFIRM=yes$(if $(PLUGIN), PLUGIN=$(PLUGIN))' >&2; \
	exit 2; \
fi
endef

.PHONY: help claude test eval scan all scan-clean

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

eval: ## Run the evals (PAID: needs CONFIRM=yes; EVAL_ARGS="..." for extra flags)
	$(call require_confirm,eval,'  $(EVAL_PLAN)')
	@$(PYTHON) tools/build_routing_evals.py $(EVAL_PLUGINS)
	@found="$$($(CLAUDE) --version 2>/dev/null | awk '{print $$1}')"; \
	if [[ "$$found" != "$(CLAUDE_CODE_VERSION)" ]]; then \
		echo "warning: claude is $${found:-missing}, but versions.mk pins $(CLAUDE_CODE_VERSION)" >&2; \
	fi; \
	for name in $(EVAL_PLUGINS); do \
		echo "── evals: $$name ──"; \
		$(CLAUDE) plugin eval "plugins/$$name" --ablation none --no-publish --scaffold \
			--model "$(EVAL_MODEL)" --judge-model "$(JUDGE_MODEL)" \
			--max-cost-usd "$(EVAL_MAX_USD)" \
			--output-dir "$(abspath $(EVAL_OUTPUT_DIR))/$$name" $(EVAL_ARGS) || true; \
	done
	@# The runner exits 1 for both failures and errors, so the summary reads its results.
	@[[ "$(SUMMARY)" != "yes" ]] || $(SUMMARIZE) --evals "$(EVAL_OUTPUT_DIR)" $(EVAL_PLUGINS)

# Scans a copy of the files git doesn't ignore, which is what ships. Caches such
# as .pyc files in the working tree would be reported as prohibited binaries.
scan: ## Security scan of every plugin, or one with PLUGIN=<name> (PAID: needs CONFIRM=yes)
	@if [[ -n "$(PLUGIN)" && ! -d "plugins/$(PLUGIN)" ]]; then \
		echo "error: plugins/$(PLUGIN) does not exist" >&2; \
		exit 2; \
	fi
	$(call require_confirm,scan,'  $(SCAN_PLAN)')
	@out="$(SCAN_OUTPUT_DIR)"; root="$$PWD"; problem=""; \
	for name in $(SCAN_PLUGINS); do rm -rf -- "$${out:?}/$$name"; done; \
	command -v "$(SKILL_SCANNER)" >/dev/null || problem="$(SKILL_SCANNER) is not installed (pip install --require-hashes -r .github/scripts/requirements.lock)"; \
	[[ -n "$${ANTHROPIC_API_KEY:-}" ]] || problem="ANTHROPIC_API_KEY is not set"; \
	if [[ -n "$$problem" ]]; then \
		echo "scan didn't run: $$problem" >&2; \
	else \
		stage="$$(mktemp -d)" || exit 1; \
		trap 'rm -rf -- "$$stage"' EXIT; \
		for name in $(SCAN_PLUGINS); do \
			echo "── scan: $$name ──"; \
			mkdir -p "$$out/$$name"; \
			result="$$(cd "$$out/$$name" && pwd)"; \
			( set -e -o pipefail; \
				git ls-files -coz --exclude-standard -- "plugins/$$name" \
					| while IFS= read -r -d '' f; do [[ ! -e "$$f" ]] || printf '%s\0' "$$f"; done \
					| tar --null -T - -cf - | tar -xf - -C "$$stage"; \
				cd "$$stage"; \
				PLUGIN_DIR="plugins/$$name" POLICY_FILE="$$root/$(POLICY_FILE)" \
					FINDINGS_OUT="$$result/findings.json" \
					bash "$$root/.github/scripts/check-prohibited-files.sh"; \
				SKILL_SCANNER_LLM_MODEL="$(SCAN_MODEL)" \
				SKILL_SCANNER_LLM_API_KEY="$$ANTHROPIC_API_KEY" \
					$(SKILL_SCANNER) scan-all "plugins/$$name" --recursive --use-llm \
					--format json --output "$$result/findings.json" \
					--fail-on-severity $(FAIL_ON_SEVERITY) \
			); \
			echo "$$?" >"$$result/exit-status"; \
		done; \
	fi
	@[[ "$(SUMMARY)" != "yes" ]] || $(SUMMARIZE) --scans "$(SCAN_OUTPUT_DIR)" $(SCAN_PLUGINS)

# Evals and scans inform and never block: the exit status follows the tests only.
all: ## Tests, evals and the security scan, with one summary (PAID: needs CONFIRM=yes)
	$(call require_confirm,all,'  every test (free)' '  $(EVAL_PLAN)' '  $(SCAN_PLAN)')
	@mkdir -p "$(RUN_DIR)"; \
	$(RUN_TESTS) >"$(RUN_DIR)/tests.log" 2>&1 & \
	tests_pid=$$!; \
	$(MAKE) --no-print-directory eval SUMMARY=no EVAL_OUTPUT_DIR="$(RUN_DIR)/evals" || true; \
	$(MAKE) --no-print-directory scan SUMMARY=no SCAN_OUTPUT_DIR="$(RUN_DIR)/scans" || true; \
	tests_rc=0; wait "$$tests_pid" || tests_rc=$$?; \
	$(SUMMARIZE) --tests "$(RUN_DIR)/tests.log" "$$tests_rc" \
		--evals "$(RUN_DIR)/evals" $(EVAL_PLUGINS) \
		--scans "$(RUN_DIR)/scans" $(SCAN_PLUGINS) || true; \
	echo "Output: $(RUN_DIR)"; \
	exit "$$tests_rc"

scan-clean: ## Remove the scan-output tree
	@[[ -n "$(SCAN_OUTPUT_DIR)" ]] || { echo "SCAN_OUTPUT_DIR is empty; refusing to rm" >&2; exit 1; }
	rm -rf -- "$(SCAN_OUTPUT_DIR)"
	@echo "removed $(SCAN_OUTPUT_DIR)"
