.PHONY: help install install-dev lint format test build clean

help: ## Show this help message
	@echo 'Usage: make [target]'
	@echo ''
	@echo 'Targets:'
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / {printf "  %-12s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Install the package in development mode
	pip install -e .

install-dev: ## Install development dependencies and pre-commit hooks
	pip install -e ".[dev]"
	pre-commit install

lint: ## Check lint and formatting (ruff)
	ruff check src tests
	ruff format --check src tests

format: ## Format code (ruff)
	ruff format src tests

test: ## Run the unit test suite (offline; excludes real-LLM integration tests)
	python -m pytest tests --ignore=tests/integration

build: ## Build the wheel and sdist
	python -m build

clean: ## Clean build and cache artifacts
	rm -rf build/ dist/ *.egg-info/
	rm -rf .pytest_cache/ .ruff_cache/ .coverage htmlcov/
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
