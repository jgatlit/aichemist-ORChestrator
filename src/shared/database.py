"""
Database connection management for PostgreSQL and Neo4j.
"""
import asyncio
from typing import AsyncGenerator, Optional
from contextlib import asynccontextmanager

import asyncpg
from neo4j import AsyncGraphDatabase, AsyncDriver
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base

from .config import settings
from .logging import get_logger

logger = get_logger(__name__)

# SQLAlchemy Base
Base = declarative_base()


class DatabaseManager:
    """Manages database connections and sessions."""
    
    def __init__(self):
        self.pg_engine = None
        self.pg_pool: Optional[asyncpg.Pool] = None
        self.neo4j_driver: Optional[AsyncDriver] = None
        self.session_maker = None
    
    async def initialize(self):
        """Initialize all database connections."""
        await self._init_postgresql()
        await self._init_neo4j()
        logger.info("Database connections initialized")
    
    async def _init_postgresql(self):
        """Initialize PostgreSQL connections."""
        # SQLAlchemy engine for ORM operations
        self.pg_engine = create_async_engine(
            settings.database_url,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            echo=settings.debug,
        )
        
        # Session maker for ORM sessions
        self.session_maker = async_sessionmaker(
            self.pg_engine,
            class_=AsyncSession,
            expire_on_commit=False
        )
        
        # asyncpg pool for raw queries and vector operations
        self.pg_pool = await asyncpg.create_pool(
            settings.database_url.replace("postgresql+asyncpg://", "postgresql://"),
            min_size=10,
            max_size=settings.database_pool_size,
            command_timeout=60
        )
        
        logger.info("PostgreSQL connections initialized")
    
    async def _init_neo4j(self):
        """Initialize Neo4j connection."""
        self.neo4j_driver = AsyncGraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
            max_connection_lifetime=3600,
            max_connection_pool_size=50,
            connection_acquisition_timeout=60
        )
        
        # Verify connectivity
        await self.neo4j_driver.verify_connectivity()
        logger.info("Neo4j connection initialized")
    
    @asynccontextmanager
    async def get_db_session(self) -> AsyncGenerator[AsyncSession, None]:
        """Get SQLAlchemy session."""
        async with self.session_maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()
    
    @asynccontextmanager
    async def get_pg_connection(self) -> AsyncGenerator[asyncpg.Connection, None]:
        """Get asyncpg connection for raw queries."""
        async with self.pg_pool.acquire() as connection:
            yield connection
    
    @asynccontextmanager
    async def get_neo4j_session(self, database: Optional[str] = None) -> AsyncGenerator:
        """Get Neo4j session."""
        async with self.neo4j_driver.session(database=database) as session:
            yield session
    
    async def close(self):
        """Close all database connections."""
        if self.pg_engine:
            await self.pg_engine.dispose()
        
        if self.pg_pool:
            await self.pg_pool.close()
        
        if self.neo4j_driver:
            await self.neo4j_driver.close()
        
        logger.info("Database connections closed")


# Global database manager
db_manager = DatabaseManager()


async def init_databases():
    """Initialize database connections."""
    await db_manager.initialize()


async def close_databases():
    """Close database connections."""
    await db_manager.close()


class TenantDatabaseManager:
    """Manages tenant-specific database operations."""
    
    @staticmethod
    def get_tenant_schema(tenant_id: str) -> str:
        """Get schema name for tenant."""
        return f"tenant_{tenant_id}"
    
    @staticmethod
    async def ensure_tenant_schema(tenant_id: str):
        """Ensure tenant schema exists."""
        schema_name = TenantDatabaseManager.get_tenant_schema(tenant_id)
        
        async with db_manager.get_pg_connection() as conn:
            await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema_name}")
            logger.info(f"Ensured schema exists: {schema_name}")
    
    @staticmethod
    async def create_tenant_tables(tenant_id: str):
        """Create tenant-specific tables."""
        schema_name = TenantDatabaseManager.get_tenant_schema(tenant_id)
        
        async with db_manager.get_pg_connection() as conn:
            async with conn.transaction():
                # Documents table
                await conn.execute(f"""
                    CREATE TABLE IF NOT EXISTS {schema_name}.documents (
                        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        project_id UUID NOT NULL,
                        title VARCHAR(500),
                        type VARCHAR(50) NOT NULL,
                        source_url TEXT,
                        content_hash VARCHAR(64) UNIQUE,
                        metadata JSONB,
                        created_at TIMESTAMP DEFAULT NOW(),
                        updated_at TIMESTAMP DEFAULT NOW()
                    )
                """)
                
                # Content chunks table with vector embeddings
                await conn.execute(f"""
                    CREATE TABLE IF NOT EXISTS {schema_name}.content_chunks (
                        id VARCHAR(32) PRIMARY KEY,
                        document_id UUID REFERENCES {schema_name}.documents(id) ON DELETE CASCADE,
                        chunk_index INTEGER NOT NULL,
                        content TEXT NOT NULL,
                        embedding_small vector(384),
                        embedding_medium vector(768),
                        embedding_large vector(1536),
                        metadata JSONB,
                        created_at TIMESTAMP DEFAULT NOW()
                    )
                """)
                
                # Usage metrics table
                await conn.execute(f"""
                    CREATE TABLE IF NOT EXISTS {schema_name}.usage_metrics (
                        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        user_id VARCHAR(100),
                        action VARCHAR(50) NOT NULL,
                        resource_type VARCHAR(50),
                        resource_id VARCHAR(100),
                        tokens_used INTEGER DEFAULT 0,
                        cost_cents INTEGER DEFAULT 0,
                        timestamp TIMESTAMP DEFAULT NOW()
                    )
                """)
                
                # Create indexes
                await conn.execute(f"""
                    CREATE INDEX IF NOT EXISTS idx_{schema_name.replace('.', '_')}_docs_project 
                    ON {schema_name}.documents(project_id)
                """)
                
                await conn.execute(f"""
                    CREATE INDEX IF NOT EXISTS idx_{schema_name.replace('.', '_')}_chunks_doc 
                    ON {schema_name}.content_chunks(document_id)
                """)
                
                # Vector indexes (will be created when data is present)
                await conn.execute(f"""
                    CREATE INDEX IF NOT EXISTS idx_{schema_name.replace('.', '_')}_emb_large 
                    ON {schema_name}.content_chunks 
                    USING hnsw (embedding_large vector_cosine_ops)
                """)
        
        logger.info(f"Created tenant tables for schema: {schema_name}")
    
    @staticmethod
    async def drop_tenant_schema(tenant_id: str):
        """Drop tenant schema and all data."""
        schema_name = TenantDatabaseManager.get_tenant_schema(tenant_id)
        
        async with db_manager.get_pg_connection() as conn:
            await conn.execute(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE")
            logger.info(f"Dropped tenant schema: {schema_name}")


# Dependency for FastAPI
async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency to get database session in FastAPI."""
    async with db_manager.get_db_session() as session:
        yield session


async def get_pg_connection() -> AsyncGenerator[asyncpg.Connection, None]:
    """Dependency to get asyncpg connection in FastAPI."""
    async with db_manager.get_pg_connection() as conn:
        yield conn


async def get_neo4j_session() -> AsyncGenerator:
    """Dependency to get Neo4j session in FastAPI."""
    async with db_manager.get_neo4j_session() as session:
        yield session