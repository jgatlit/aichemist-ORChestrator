"""
Central configuration management for the Hybrid AI Agent Platform.
"""
from typing import Optional, Dict, Any, List
from enum import Enum
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator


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
        extra="allow"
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
    cors_origins: List[str] = Field(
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
                "max_api_calls_per_hour": 1000,
            },
            "professional": {
                "max_documents": 10000,
                "max_queries_per_hour": 1000,
                "max_storage_gb": 100,
                "max_concurrent_agents": 50,
                "max_api_calls_per_hour": 10000,
            },
            "enterprise": {
                "max_documents": -1,  # Unlimited
                "max_queries_per_hour": -1,
                "max_storage_gb": -1,
                "max_concurrent_agents": -1,
                "max_api_calls_per_hour": -1,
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
    
    @field_validator("database_url", mode="before")
    @classmethod
    def validate_database_url(cls, v: str) -> str:
        """Ensure database URL uses asyncpg for async operations."""
        if "postgresql://" in v and "asyncpg" not in v:
            v = v.replace("postgresql://", "postgresql+asyncpg://")
        return v
    
    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: Any) -> List[str]:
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