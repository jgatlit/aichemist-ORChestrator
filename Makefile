.PHONY: help install dev test clean build deploy

# Variables
PYTHON := python3.11
POETRY := poetry
DOCKER_COMPOSE := docker-compose
PROJECT_NAME := hybrid-agent-platform

help: ## Show this help message
	@echo "Usage: make [target]"
	@echo ""
	@echo "Available targets:"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

install: ## Install dependencies
	$(POETRY) install --all-extras

dev: ## Start development environment
	$(DOCKER_COMPOSE) up -d postgres neo4j redis
	@echo "Waiting for services to be healthy..."
	@sleep 15
	@echo "Services started! Next steps:"
	@echo "  1. Copy .env.example to .env and configure"
	@echo "  2. Run 'make migrate' to set up databases"
	@echo "  3. Run 'make dev-services' to start application services"
	@echo ""
	@echo "Service URLs:"
	@echo "  PostgreSQL: localhost:5432"
	@echo "  Neo4j Browser: http://localhost:7474"
	@echo "  Redis: localhost:6379"

dev-services: ## Start application services (orchestrator, gateway, worker)
	$(DOCKER_COMPOSE) up -d orchestrator gateway worker
	@echo "Application services starting..."
	@echo "API Gateway: http://localhost:8170"
	@echo "Health check: http://localhost:8000/health"

dev-full: ## Start complete development environment
	$(DOCKER_COMPOSE) up -d
	@echo "Full development environment starting..."
	@sleep 10
	@echo "API Gateway: http://localhost:8170"
	@echo "Neo4j Browser: http://localhost:7474"

test: ## Run tests
	$(POETRY) run pytest tests/unit -v --cov=src --cov-report=term-missing
	$(POETRY) run pytest tests/integration -v

test-unit: ## Run unit tests only
	$(POETRY) run pytest tests/unit -v --cov=src --cov-report=html

test-integration: ## Run integration tests only
	$(POETRY) run pytest tests/integration -v

lint: ## Run linters
	$(POETRY) run black --check src tests
	$(POETRY) run ruff check src tests
	$(POETRY) run mypy src

format: ## Format code
	$(POETRY) run black src tests
	$(POETRY) run ruff check src tests --fix

clean: ## Clean up containers and volumes
	$(DOCKER_COMPOSE) down -v
	docker system prune -f
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	rm -rf .coverage htmlcov .pytest_cache

build: ## Build Docker images
	$(DOCKER_COMPOSE) build --no-cache

migrate: ## Run database migrations
	$(POETRY) run python scripts/init-db.py
	$(POETRY) run alembic upgrade head

rollback: ## Rollback last migration
	$(POETRY) run alembic downgrade -1

shell: ## Open Python shell with project context
	$(POETRY) run ipython

logs: ## Show logs for all services
	$(DOCKER_COMPOSE) logs -f

logs-orchestrator: ## Show orchestrator logs
	$(DOCKER_COMPOSE) logs -f orchestrator

logs-gateway: ## Show gateway logs
	$(DOCKER_COMPOSE) logs -f gateway

logs-worker: ## Show worker logs
	$(DOCKER_COMPOSE) logs -f worker

logs-db: ## Show database logs
	$(DOCKER_COMPOSE) logs -f postgres neo4j redis

status: ## Show service status
	$(DOCKER_COMPOSE) ps

health: ## Check service health
	@echo "Checking service health..."
	@curl -f http://localhost:8170/health 2>/dev/null || echo "Gateway: Not healthy"
	@docker exec agent-postgres pg_isready -U postgres >/dev/null 2>&1 && echo "PostgreSQL: Healthy" || echo "PostgreSQL: Not healthy"
	@docker exec agent-neo4j neo4j status >/dev/null 2>&1 && echo "Neo4j: Healthy" || echo "Neo4j: Not healthy"
	@docker exec agent-redis redis-cli ping >/dev/null 2>&1 && echo "Redis: Healthy" || echo "Redis: Not healthy"

backup: ## Backup databases
	./scripts/backup.sh

restore: ## Restore databases from backup
	./scripts/restore.sh

deploy-staging: ## Deploy to staging
	./scripts/deploy.sh staging

deploy-production: ## Deploy to production
	./scripts/deploy.sh production