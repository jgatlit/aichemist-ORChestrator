# Project Scaffold
## Hybrid AI Agent Platform - Complete Project Structure

### Directory Structure
```
hybrid-agent-platform/
├── .github/
│   └── workflows/
│       ├── ci.yml
│       ├── deploy-staging.yml
│       └── deploy-production.yml
├── docker/
│   ├── orchestrator/
│   │   └── Dockerfile
│   ├── gateway/
│   │   └── Dockerfile
│   ├── worker/
│   │   └── Dockerfile
│   └── nginx/
│       └── nginx.conf
├── helm/
│   ├── Chart.yaml
│   ├── values.yaml
│   ├── values.staging.yaml
│   ├── values.production.yaml
│   └── templates/
│       ├── deployment.yaml
│       ├── service.yaml
│       ├── ingress.yaml
│       └── configmap.yaml
├── src/
│   ├── orchestrator/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── agents/
│   │   │   ├── __init__.py
│   │   │   ├── base_agent.py
│   │   │   ├── rag_agent.py
│   │   │   └── tool_agent.py
│   │   ├── states/
│   │   │   ├── __init__.py
│   │   │   ├── agent_state.py
│   │   │   └── persistence.py
│   │   └── workflows/
│   │       ├── __init__.py
│   │       ├── graph_builder.py
│   │       └── nodes.py
│   ├── gateway/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py
│   │   │   ├── documents.py
│   │   │   ├── search.py
│   │   │   ├── graph.py
│   │   │   └── tools.py
│   │   ├── middleware/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py
│   │   │   ├── rate_limit.py
│   │   │   └── tenant.py
│   │   └── models/
│   │       ├── __init__.py
│   │       ├── requests.py
│   │       └── responses.py
│   ├── worker/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── tasks/
│   │   │   ├── __init__.py
│   │   │   ├── apollo.py
│   │   │   ├── scraping.py
│   │   │   ├── embedding.py
│   │   │   └── neo4j.py
│   │   └── utils/
│   │       ├── __init__.py
│   │       ├── retry.py
│   │       └── circuit_breaker.py
│   ├── rag/
│   │   ├── __init__.py
│   │   ├── processors/
│   │   │   ├── __init__.py
│   │   │   ├── adaptive_chunker.py
│   │   │   ├── content_detector.py
│   │   │   └── metadata_extractor.py
│   │   ├── embeddings/
│   │   │   ├── __init__.py
│   │   │   ├── manager.py
│   │   │   └── models.py
│   │   ├── retrieval/
│   │   │   ├── __init__.py
│   │   │   ├── vector_search.py
│   │   │   ├── hybrid_search.py
│   │   │   └── reranker.py
│   │   └── storage/
│   │       ├── __init__.py
│   │       ├── pgvector.py
│   │       └── cache.py
│   ├── knowledge_graph/
│   │   ├── __init__.py
│   │   ├── extraction/
│   │   │   ├── __init__.py
│   │   │   ├── entity_extractor.py
│   │   │   ├── relationship_miner.py
│   │   │   └── concept_builder.py
│   │   ├── storage/
│   │   │   ├── __init__.py
│   │   │   ├── neo4j_client.py
│   │   │   └── graph_builder.py
│   │   └── retrieval/
│   │       ├── __init__.py
│   │       ├── graph_search.py
│   │       └── context_enricher.py
│   ├── shared/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── logging.py
│   │   ├── metrics.py
│   │   ├── exceptions.py
│   │   └── utils.py
│   └── multi_tenancy/
│       ├── __init__.py
│       ├── isolation.py
│       ├── quota.py
│       └── billing.py
├── tests/
│   ├── unit/
│   │   ├── test_orchestrator.py
│   │   ├── test_gateway.py
│   │   ├── test_worker.py
│   │   ├── test_rag.py
│   │   └── test_graph.py
│   ├── integration/
│   │   ├── test_e2e_flow.py
│   │   ├── test_multi_tenant.py
│   │   └── test_performance.py
│   └── fixtures/
│       ├── documents.py
│       ├── embeddings.py
│       └── graphs.py
├── scripts/
│   ├── init-db.sh
│   ├── seed-data.py
│   ├── migrate.py
│   └── backup.sh
├── migrations/
│   ├── alembic.ini
│   └── versions/
├── config/
│   ├── .env.example
│   ├── logging.yaml
│   └── prometheus.yaml
├── docs/
│   ├── architecture.md
│   ├── api.md
│   ├── deployment.md
│   └── troubleshooting.md
├── docker-compose.yml
├── docker-compose.dev.yml
├── Makefile
├── pyproject.toml
├── poetry.lock
├── README.md
└── .gitignore
```

### Core Implementation Files

#### `pyproject.toml`
```toml
[tool.poetry]
name = "hybrid-agent-platform"
version = "1.0.0"
description = "Production-ready AI agent platform with RAG and knowledge graphs"
authors = ["Your Team <team@company.com>"]
readme = "README.md"
python = "^3.11"

[tool.poetry.dependencies]
python = "^3.11"
# Core
fastapi = "^0.109.0"
uvicorn = {extras = ["standard"], version = "^0.27.0"}
pydantic = "^2.5.0"
pydantic-settings = "^2.1.0"

# LangChain ecosystem
langchain = "^0.1.0"
langchain-community = "^0.0.10"
langgraph = "^0.0.20"
langchain-openai = "^0.0.2"

# Database
asyncpg = "^0.29.0"
pgvector = "^0.2.4"
neo4j = "^5.15.0"
redis = "^5.0.1"
alembic = "^1.13.0"
sqlalchemy = "^2.0.23"

# Task Queue
dramatiq = {extras = ["redis", "watch"], version = "^1.15.0"}

# ML/AI
openai = "^1.6.0"
anthropic = "^0.8.0"
sentence-transformers = "^2.2.2"
torch = "^2.1.0"
numpy = "^1.24.0"

# Tools
httpx = "^0.25.0"
playwright = "^1.40.0"
beautifulsoup4 = "^4.12.0"
pypdf = "^3.17.0"

# Auth & Security
python-jose = {extras = ["cryptography"], version = "^3.3.0"}
passlib = {extras = ["bcrypt"], version = "^1.7.4"}
python-multipart = "^0.0.6"

# Monitoring
prometheus-client = "^0.19.0"
opentelemetry-api = "^1.21.0"
opentelemetry-sdk = "^1.21.0"
opentelemetry-instrumentation-fastapi = "^0.43b0"

# Utils
python-dotenv = "^1.0.0"
pyyaml = "^6.0.1"
structlog = "^23.2.0"
tenacity = "^8.2.3"

[tool.poetry.group.dev.dependencies]
pytest = "^7.4.3"
pytest-asyncio = "^0.21.1"
pytest-cov = "^4.1.0"
pytest-mock = "^3.12.0"
faker = "^20.1.0"
factory-boy = "^3.3.0"
black = "^23.12.0"
ruff = "^0.1.8"
mypy = "^1.7.1"
pre-commit = "^3.6.0"
ipython = "^8.18.0"

[build-system]
requires = ["poetry-core"]
build-backend = "poetry.core.masonry.api"

[tool.black]
line-length = 100
target-version = ['py311']

[tool.ruff]
line-length = 100
select = ["E", "F", "I", "N", "W"]
ignore = ["E501"]

[tool.mypy]
python_version = "3.11"
warn_return_any = true
warn_unused_configs = true
ignore_missing_imports = true

[tool.pytest.ini_options]
testpaths = ["tests"]
python_files = ["test_*.py"]
python_functions = ["test_*"]
asyncio_mode = "auto"
```

#### `docker-compose.yml`
```yaml
version: '3.8'

networks:
  agent-network:
    driver: bridge

volumes:
  postgres_data:
  neo4j_data:
  redis_data:

services:
  postgres:
    image: pgvector/pgvector:pg16
    container_name: agent-postgres
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-postgres}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-password}
      POSTGRES_DB: ${POSTGRES_DB:-agent_platform}
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
      - ./scripts/init-db.sql:/docker-entrypoint-initdb.d/init.sql
    networks:
      - agent-network
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 10s
      timeout: 5s
      retries: 5

  neo4j:
    image: neo4j:5.15-community
    container_name: agent-neo4j
    environment:
      NEO4J_AUTH: neo4j/${NEO4J_PASSWORD:-password}
      NEO4J_PLUGINS: '["apoc", "graph-data-science"]'
      NEO4J_dbms_memory_pagecache_size: 2G
      NEO4J_dbms_memory_heap_max__size: 2G
    ports:
      - "7474:7474"
      - "7687:7687"
    volumes:
      - neo4j_data:/data
    networks:
      - agent-network
    healthcheck:
      test: ["CMD", "neo4j", "status"]
      interval: 10s
      timeout: 5s
      retries: 5

  redis:
    image: redis:7.2-alpine
    container_name: agent-redis
    command: redis-server --requirepass ${REDIS_PASSWORD:-password}
    ports:
      - "6379:6379"
    volumes:
      - redis_data:/data
    networks:
      - agent-network
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5

  orchestrator:
    build:
      context: .
      dockerfile: docker/orchestrator/Dockerfile
    container_name: agent-orchestrator
    environment:
      DATABASE_URL: postgresql+asyncpg://${POSTGRES_USER:-postgres}:${POSTGRES_PASSWORD:-password}@postgres:5432/${POSTGRES_DB:-agent_platform}
      NEO4J_URI: bolt://neo4j:7687
      NEO4J_USER: neo4j
      NEO4J_PASSWORD: ${NEO4J_PASSWORD:-password}
      REDIS_URL: redis://:${REDIS_PASSWORD:-password}@redis:6379/0
      OPENAI_API_KEY: ${OPENAI_API_KEY}
    depends_on:
      postgres:
        condition: service_healthy
      neo4j:
        condition: service_healthy
      redis:
        condition: service_healthy
    networks:
      - agent-network
    volumes:
      - ./src:/app/src
    restart: unless-stopped

  gateway:
    build:
      context: .
      dockerfile: docker/gateway/Dockerfile
    container_name: agent-gateway
    environment:
      DATABASE_URL: postgresql+asyncpg://${POSTGRES_USER:-postgres}:${POSTGRES_PASSWORD:-password}@postgres:5432/${POSTGRES_DB:-agent_platform}
      REDIS_URL: redis://:${REDIS_PASSWORD:-password}@redis:6379/1
      JWT_SECRET: ${JWT_SECRET:-your-secret-key}
      CORS_ORIGINS: ${CORS_ORIGINS:-http://localhost:3000}
    ports:
      - "8000:8000"
    depends_on:
      - postgres
      - redis
    networks:
      - agent-network
    volumes:
      - ./src:/app/src
    restart: unless-stopped

  worker:
    build:
      context: .
      dockerfile: docker/worker/Dockerfile
    container_name: agent-worker
    environment:
      DATABASE_URL: postgresql+asyncpg://${POSTGRES_USER:-postgres}:${POSTGRES_PASSWORD:-password}@postgres:5432/${POSTGRES_DB:-agent_platform}
      NEO4J_URI: bolt://neo4j:7687
      NEO4J_USER: neo4j
      NEO4J_PASSWORD: ${NEO4J_PASSWORD:-password}
      REDIS_URL: redis://:${REDIS_PASSWORD:-password}@redis:6379/2
      OPENAI_API_KEY: ${OPENAI_API_KEY}
      APOLLO_API_KEY: ${APOLLO_API_KEY}
    depends_on:
      - postgres
      - neo4j
      - redis
    networks:
      - agent-network
    volumes:
      - ./src:/app/src
    restart: unless-stopped
    deploy:
      replicas: 3
```

#### `Makefile`
```makefile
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
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.dev.yml up -d
	@echo "Waiting for services to be healthy..."
	@sleep 10
	$(POETRY) run python scripts/init-db.py
	$(POETRY) run python scripts/seed-data.py
	@echo "Development environment is ready!"
	@echo "API Gateway: http://localhost:8000"
	@echo "Neo4j Browser: http://localhost:7474"

test: ## Run tests
	$(POETRY) run pytest tests/unit -v --cov=src --cov-report=term-missing
	$(POETRY) run pytest tests/integration -v

test-unit: ## Run unit tests only
	$(POETRY) run pytest tests/unit -v --cov=src --cov-report=html

test-integration: ## Run integration tests only
	$(POETRY) run pytest tests/integration -v

lint: ## Run linters
	$(POETRY) run black src tests
	$(POETRY) run ruff check src tests --fix
	$(POETRY) run mypy src

format: ## Format code
	$(POETRY) run black src tests
	$(POETRY) run ruff check src tests --fix

clean: ## Clean up containers and volumes
	$(DOCKER_COMPOSE) down -v
	find . -type d -name "__pycache__" -rm -rf {} +
	find . -type f -name "*.pyc" -delete
	rm -rf .coverage htmlcov .pytest_cache

build: ## Build Docker images
	$(DOCKER_COMPOSE) build --no-cache

migrate: ## Run database migrations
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

monitor: ## Open monitoring dashboard
	@echo "Opening monitoring dashboards..."
	@open http://localhost:3000  # Grafana
	@open http://localhost:9090  # Prometheus

deploy-staging: ## Deploy to staging
	./scripts/deploy.sh staging

deploy-production: ## Deploy to production
	./scripts/deploy.sh production

backup: ## Backup databases
	./scripts/backup.sh

restore: ## Restore databases from backup
	./scripts/restore.sh
```

#### `src/shared/config.py`
```python
"""
Central configuration management for the platform.
"""
from typing import Optional, Dict, Any
from enum import Enum
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, validator

class Environment(str, Enum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"

class TenantTier(str, Enum):
    STARTER = "starter"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"

class Settings(BaseSettings):
    """Application settings with environment variable support."""
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )
    
    # Environment
    environment: Environment = Field(
        default=Environment.DEVELOPMENT,
        description="Deployment environment"
    )
    debug: bool = Field(default=False)
    
    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:password@localhost:5432/agent_platform",
        description="PostgreSQL connection URL"
    )
    database_pool_size: int = Field(default=20)
    database_max_overflow: int = Field(default=40)
    
    # Neo4j
    neo4j_uri: str = Field(
        default="bolt://localhost:7687",
        description="Neo4j connection URI"
    )
    neo4j_user: str = Field(default="neo4j")
    neo4j_password: str = Field(default="password")
    
    # Redis
    redis_url: str = Field(
        default="redis://:password@localhost:6379/0",
        description="Redis connection URL"
    )
    redis_max_connections: int = Field(default=50)
    
    # API Configuration
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)
    api_prefix: str = Field(default="/api/v1")
    cors_origins: list[str] = Field(
        default=["http://localhost:3000"],
        description="Allowed CORS origins"
    )
    
    # Authentication
    jwt_secret: str = Field(
        default="your-secret-key-change-in-production",
        description="JWT signing secret"
    )
    jwt_algorithm: str = Field(default="HS256")
    jwt_expiration_minutes: int = Field(default=60)
    
    # LLM Configuration
    openai_api_key: Optional[str] = Field(default=None)
    anthropic_api_key: Optional[str] = Field(default=None)
    default_llm_model: str = Field(default="gpt-4-turbo-preview")
    llm_temperature: float = Field(default=0.0)
    llm_max_tokens: int = Field(default=2000)
    
    # Embedding Configuration
    embedding_model: str = Field(default="text-embedding-3-large")
    embedding_dimensions: int = Field(default=1536)
    embedding_batch_size: int = Field(default=100)
    
    # RAG Configuration
    chunk_size: int = Field(default=1000)
    chunk_overlap: int = Field(default=200)
    retrieval_top_k: int = Field(default=10)
    similarity_threshold: float = Field(default=0.7)
    rerank_enabled: bool = Field(default=True)
    
    # Task Queue
    worker_concurrency: int = Field(default=4)
    task_timeout_seconds: int = Field(default=300)
    task_max_retries: int = Field(default=3)
    
    # Multi-tenancy
    tenant_isolation_enabled: bool = Field(default=True)
    default_tenant_tier: TenantTier = Field(default=TenantTier.STARTER)
    
    # Tenant Quotas
    tenant_quotas: Dict[str, Dict[str, Any]] = Field(
        default={
            "starter": {
                "max_documents": 1000,
                "max_queries_per_hour": 100,
                "max_storage_gb": 10,
                "max_concurrent_agents": 5,
            },
            "professional": {
                "max_documents": 10000,
                "max_queries_per_hour": 1000,
                "max_storage_gb": 100,
                "max_concurrent_agents": 50,
            },
            "enterprise": {
                "max_documents": -1,  # Unlimited
                "max_queries_per_hour": -1,
                "max_storage_gb": -1,
                "max_concurrent_agents": -1,
            },
        }
    )
    
    # Monitoring
    metrics_enabled: bool = Field(default=True)
    metrics_port: int = Field(default=8080)
    tracing_enabled: bool = Field(default=True)
    log_level: str = Field(default="INFO")
    
    # External Services
    apollo_api_key: Optional[str] = Field(default=None)
    apollo_rate_limit: int = Field(default=10)  # requests per minute
    
    # Cache Configuration
    cache_ttl_seconds: int = Field(default=3600)
    cache_max_size: int = Field(default=1000)
    
    @validator("database_url", pre=True)
    def validate_database_url(cls, v: str) -> str:
        """Ensure database URL uses asyncpg for async operations."""
        if "postgresql://" in v and "asyncpg" not in v:
            v = v.replace("postgresql://", "postgresql+asyncpg://")
        return v
    
    @validator("cors_origins", pre=True)
    def parse_cors_origins(cls, v: Any) -> list[str]:
        """Parse CORS origins from string or list."""
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",")]
        return v
    
    def get_tenant_quota(self, tier: str, resource: str) -> Any:
        """Get quota for a specific tenant tier and resource."""
        return self.tenant_quotas.get(tier, {}).get(resource, 0)
    
    @property
    def is_production(self) -> bool:
        """Check if running in production."""
        return self.environment == Environment.PRODUCTION
    
    @property
    def is_development(self) -> bool:
        """Check if running in development."""
        return self.environment == Environment.DEVELOPMENT

# Global settings instance
settings = Settings()
```

#### `.env.example`
```bash
# Environment
ENVIRONMENT=development
DEBUG=true

# Database
DATABASE_URL=postgresql+asyncpg://postgres:password@localhost:5432/agent_platform
DATABASE_POOL_SIZE=20

# Neo4j
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=password

# Redis
REDIS_URL=redis://:password@localhost:6379/0
REDIS_MAX_CONNECTIONS=50

# API
API_HOST=0.0.0.0
API_PORT=8000
API_PREFIX=/api/v1
CORS_ORIGINS=http://localhost:3000,http://localhost:3001

# Authentication
JWT_SECRET=your-secret-key-change-in-production
JWT_ALGORITHM=HS256
JWT_EXPIRATION_MINUTES=60

# LLM Configuration
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...
DEFAULT_LLM_MODEL=gpt-4-turbo-preview
LLM_TEMPERATURE=0.0
LLM_MAX_TOKENS=2000

# Embedding Configuration
EMBEDDING_MODEL=text-embedding-3-large
EMBEDDING_DIMENSIONS=1536
EMBEDDING_BATCH_SIZE=100

# RAG Configuration
CHUNK_SIZE=1000
CHUNK_OVERLAP=200
RETRIEVAL_TOP_K=10
SIMILARITY_THRESHOLD=0.7
RERANK_ENABLED=true

# Task Queue
WORKER_CONCURRENCY=4
TASK_TIMEOUT_SECONDS=300
TASK_MAX_RETRIES=3

# Multi-tenancy
TENANT_ISOLATION_ENABLED=true
DEFAULT_TENANT_TIER=starter

# Monitoring
METRICS_ENABLED=true
METRICS_PORT=8080
TRACING_ENABLED=true
LOG_LEVEL=INFO

# External Services
APOLLO_API_KEY=your-apollo-key
APOLLO_RATE_LIMIT=10

# Cache
CACHE_TTL_SECONDS=3600
CACHE_MAX_SIZE=1000
```

### Implementation Instructions for Claude Code

1. **Initial Setup**
   ```bash
   # Create project structure
   mkdir -p hybrid-agent-platform
   cd hybrid-agent-platform
   
   # Initialize git repository
   git init
   
   # Create all directories from the structure above
   # Copy all configuration files
   # Initialize Poetry project
   poetry init
   poetry install
   ```

2. **Database Setup**
   - Create PostgreSQL database with pgvector extension
   - Initialize Neo4j with APOC and GDS plugins
   - Set up Redis with appropriate configuration
   - Run migration scripts

3. **Service Implementation Order**
   - Start with shared utilities and configuration
   - Implement database connections and models
   - Build RAG pipeline components
   - Create knowledge graph extraction
   - Implement FastAPI gateway
   - Set up Dramatiq workers
   - Build LangGraph orchestrator
   - Add multi-tenancy layer

4. **Testing Strategy**
   - Write unit tests alongside implementation
   - Use test-driven development for critical paths
   - Create integration tests for complete workflows
   - Implement performance benchmarks

5. **Documentation Requirements**
   - Document all API endpoints with OpenAPI
   - Create architecture diagrams
   - Write deployment guides
   - Include troubleshooting procedures

This scaffold provides a complete foundation for building the hybrid AI agent platform with all necessary components and configurations.