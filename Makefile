# Developer shortcuts. Users only need the `plumb` command (see README). `make help` lists targets.
VENV := .venv
BIN  := $(if $(wildcard $(VENV)/bin/python),$(CURDIR)/$(VENV)/bin/,)
TF   := terraform -chdir=infra
.DEFAULT_GOAL := help
.PHONY: help dev test lint guard site serve-site demo check

help: ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*## "}{printf "  \033[1m%-10s\033[0m %s\n", $$1, $$2}'

dev: ## create .venv with plumb (editable) + test tools
	python3 -m venv $(VENV) && $(VENV)/bin/pip install -q -e ".[dev]"

test: ## unit tests (no AWS needed)
	$(BIN)python -m pytest -q

lint: ## terraform fmt/validate + cfn-lint
	$(TF) fmt -check -recursive
	$(TF) init -backend=false -input=false >/dev/null && $(TF) validate
	$(BIN)cfn-lint workload/payments-api.yaml

guard: ## policy-as-code gate: good template passes, bad one must fail
	cfn-guard validate -r policies/workload.guard -d workload/payments-api.yaml
	! cfn-guard validate -r policies/workload.guard -d workload/examples/bad-open-ssh.yaml >/dev/null

site: ## build the website + docs into _site/
	$(BIN)python site/build.py

serve-site: site ## preview the website on http://127.0.0.1:8000
	cd _site && $(BIN)python -m http.server 8000 --bind 127.0.0.1

demo: ## the web view with made-up data (no AWS needed)
	$(BIN)plumb ui --demo

check: test lint site ## everything CI checks that runs locally
