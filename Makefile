.PHONY: help install test lint typecheck coverage security serve clean

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Install the package in editable mode
	python -m pip install -e .

test: ## Run the full test suite
	python -m unittest discover -s tests -v

lint: ## Run the ruff quality gate
	python -m ruff check src tests

typecheck: ## Run mypy type checking (non-GUI modules)
	mypy src/nexus --ignore-missing-imports

coverage: ## Run tests with coverage and report
	python -m coverage run -m unittest discover -s tests
	python -m coverage report
	python -m coverage html

security: ## Audit installed dependencies for known CVEs
	python -m pip install pip-audit && python -m pip_audit

serve: ## Start the local read-only web console
	python -m nexus.server.app

clean: ## Remove build artifacts and caches
	rm -rf dist/ build/ htmlcov/ .coverage .mypy_cache .ruff_cache
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

verify: lint typecheck test ## Run the full quality gate (lint + types + tests)

all: verify ## Alias for verify
