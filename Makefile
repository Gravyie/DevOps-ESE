# Plumb: one-command lifecycle. `make help` lists targets.
-include .env.mk          # local, git-ignored: e.g. AWS_PROFILE=main
export AWS_PROFILE
VENV    := .venv
PY      ?= $(if $(wildcard $(VENV)/bin/python),$(VENV)/bin/python,python3)
TF      := terraform -chdir=infra
SCENARIO ?= open-ssh
.DEFAULT_GOAL := help

setup: ## create .venv with boto3, pytest, cfn-lint
	python3 -m venv $(VENV) && $(VENV)/bin/pip install -q -r requirements.txt

.PHONY: help setup up down verify-down console demo test lint guard inject campaign report sweep plan

help: ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*## "}{printf "  \033[1m%-14s\033[0m %s\n", $$1, $$2}'

test: ## unit tests (no AWS needed)
	$(PY) -m pytest -q tests

lint: ## terraform fmt/validate + cfn-lint
	$(TF) fmt -check -recursive
	$(TF) init -backend=false -input=false >/dev/null && $(TF) validate
	$(if $(wildcard $(VENV)/bin/cfn-lint),$(VENV)/bin/cfn-lint,cfn-lint) workload/payments-api.yaml

guard: ## policy-as-code gate: good template passes, bad one must fail
	cfn-guard validate -r policies/workload.guard -d workload/payments-api.yaml
	! cfn-guard validate -r policies/workload.guard -d workload/examples/bad-open-ssh.yaml >/dev/null

plan: ## terraform plan
	$(TF) init -input=false >/dev/null && $(TF) plan

up: ## deploy everything (platform + governed workload)
	$(TF) init -input=false >/dev/null
	$(TF) apply -auto-approve
	@echo "\n  Console:  make console\n  Inject:   make inject SCENARIO=open-ssh\n"

down: ## destroy EVERYTHING, then prove nothing is left
	-$(PY) tools/plumbctl.py cleanup
	$(TF) destroy -auto-approve
	./scripts/verify_teardown.sh

verify-down: ## re-run the teardown check
	./scripts/verify_teardown.sh

console: ## live operator console on http://127.0.0.1:8710
	$(PY) console/server.py

demo: ## console with simulated data (no AWS, offline-safe)
	$(PY) console/server.py --demo

inject: ## make inject SCENARIO=open-ssh|public-bucket|suspend-versioning|rate-limit|untag|rogue-sg
	$(PY) tools/plumbctl.py inject $(SCENARIO)

campaign: ## 6 random injections then an MTTD/MTTR report
	$(PY) tools/plumbctl.py campaign --rounds 6 --gap 150

report: ## write docs/evidence/report-*.md from the ledger
	$(PY) tools/plumbctl.py report

sweep: ## trigger a full drift scan now
	$(PY) tools/plumbctl.py sweep
