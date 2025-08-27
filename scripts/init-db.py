#!/usr/bin/env python3
"""
Database initialization script for the Hybrid AI Agent Platform.
"""
import asyncio
import sys
from pathlib import Path

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import asyncpg
from src.shared.config import settings
from src.shared.logging import get_logger

logger = get_logger(__name__)


async def create_extensions():
    """Create required PostgreSQL extensions."""
    # Connect as superuser to create extensions
    admin_url = settings.database_url.replace(
        f"/{settings.database_url.split('/')[-1]}", "/postgres"
    )
    
    conn = await asyncpg.connect(admin_url.replace("postgresql+asyncpg://", "postgresql://"))
    
    try:
        # Create database if it doesn't exist
        db_name = settings.database_url.split("/")[-1]
        result = await conn.fetchrow(
            "SELECT 1 FROM pg_database WHERE datname = $1", db_name
        )
        
        if not result:
            await conn.execute(f'CREATE DATABASE "{db_name}"')
            logger.info(f"Created database: {db_name}")
        
        await conn.close()
        
        # Connect to the target database to create extensions
        conn = await asyncpg.connect(
            settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
        )
        
        # Create extensions
        extensions = ["vector", "pg_trgm", "btree_gin", "uuid-ossp"]
        
        for extension in extensions:
            await conn.execute(f"CREATE EXTENSION IF NOT EXISTS \"{extension}\"")
            logger.info(f"Created extension: {extension}")
        
        logger.info("Database extensions created successfully")
        
    finally:
        await conn.close()


async def create_base_tables():
    """Create base platform tables."""
    conn = await asyncpg.connect(
        settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
    )
    
    try:
        async with conn.transaction():
            # Tenants table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS tenants (
                    id VARCHAR(50) PRIMARY KEY,
                    name VARCHAR(255) NOT NULL,
                    tier VARCHAR(20) NOT NULL DEFAULT 'starter',
                    settings JSONB DEFAULT '{}',
                    created_at TIMESTAMP DEFAULT NOW(),
                    updated_at TIMESTAMP DEFAULT NOW(),
                    is_active BOOLEAN DEFAULT true
                )
            """)
            
            # Users table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    tenant_id VARCHAR(50) REFERENCES tenants(id),
                    email VARCHAR(255) UNIQUE NOT NULL,
                    hashed_password VARCHAR(255) NOT NULL,
                    is_active BOOLEAN DEFAULT true,
                    roles JSONB DEFAULT '["user"]',
                    created_at TIMESTAMP DEFAULT NOW(),
                    updated_at TIMESTAMP DEFAULT NOW()
                )
            """)
            
            # API Keys table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS api_keys (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    tenant_id VARCHAR(50) REFERENCES tenants(id),
                    name VARCHAR(255) NOT NULL,
                    key_hash VARCHAR(255) NOT NULL,
                    permissions JSONB DEFAULT '[]',
                    last_used TIMESTAMP,
                    expires_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT NOW(),
                    is_active BOOLEAN DEFAULT true
                )
            """)
            
            # LangGraph checkpoints table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS checkpoints (
                    thread_id VARCHAR(255) NOT NULL,
                    checkpoint_id VARCHAR(255) NOT NULL,
                    checkpoint_data BYTEA NOT NULL,
                    metadata JSONB DEFAULT '{}',
                    created_at TIMESTAMP DEFAULT NOW(),
                    PRIMARY KEY (thread_id, checkpoint_id)
                )
            """)
            
            # Task results table for Dramatiq
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS task_results (
                    task_id VARCHAR(255) PRIMARY KEY,
                    tenant_id VARCHAR(50),
                    status VARCHAR(20) NOT NULL DEFAULT 'pending',
                    result JSONB,
                    error_info JSONB,
                    created_at TIMESTAMP DEFAULT NOW(),
                    updated_at TIMESTAMP DEFAULT NOW()
                )
            """)
            
            # Global audit log
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS audit_log (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    tenant_id VARCHAR(50),
                    user_id UUID,
                    action VARCHAR(50) NOT NULL,
                    resource_type VARCHAR(50),
                    resource_id VARCHAR(100),
                    details JSONB DEFAULT '{}',
                    ip_address INET,
                    timestamp TIMESTAMP DEFAULT NOW()
                )
            """)
            
            # Create indexes
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_users_tenant ON users(tenant_id)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_users_email ON users(email)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_api_keys_tenant ON api_keys(tenant_id)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_checkpoints_thread ON checkpoints(thread_id)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_task_results_tenant ON task_results(tenant_id)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_tenant_time ON audit_log(tenant_id, timestamp DESC)")
            
        logger.info("Base platform tables created successfully")
        
    finally:
        await conn.close()


async def create_demo_tenant():
    """Create a demo tenant for testing."""
    conn = await asyncpg.connect(
        settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
    )
    
    try:
        # Check if demo tenant exists
        result = await conn.fetchrow(
            "SELECT 1 FROM tenants WHERE id = 'demo'"
        )
        
        if not result:
            await conn.execute("""
                INSERT INTO tenants (id, name, tier, settings) 
                VALUES ('demo', 'Demo Tenant', 'professional', '{}')
            """)
            
            # Create demo tenant schema and tables
            from src.shared.database import TenantDatabaseManager
            await TenantDatabaseManager.ensure_tenant_schema('demo')
            await TenantDatabaseManager.create_tenant_tables('demo')
            
            logger.info("Created demo tenant with schema and tables")
        else:
            logger.info("Demo tenant already exists")
            
    finally:
        await conn.close()


async def initialize_neo4j():
    """Initialize Neo4j with constraints and indexes."""
    from neo4j import AsyncGraphDatabase
    
    driver = AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password)
    )
    
    try:
        async with driver.session() as session:
            # Create constraints
            constraints = [
                "CREATE CONSTRAINT entity_id_unique IF NOT EXISTS FOR (e:Entity) REQUIRE e.id IS UNIQUE",
                "CREATE CONSTRAINT document_id_unique IF NOT EXISTS FOR (d:Document) REQUIRE d.id IS UNIQUE",
                "CREATE CONSTRAINT chunk_id_unique IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
            ]
            
            for constraint in constraints:
                try:
                    await session.run(constraint)
                    logger.info(f"Created constraint: {constraint.split()[2]}")
                except Exception as e:
                    logger.warning(f"Constraint creation failed (may already exist): {e}")
            
            # Create indexes
            indexes = [
                "CREATE INDEX entity_tenant_idx IF NOT EXISTS FOR (e:Entity) ON (e.tenant_id)",
                "CREATE INDEX document_tenant_idx IF NOT EXISTS FOR (d:Document) ON (d.tenant_id)",
                "CREATE INDEX chunk_tenant_idx IF NOT EXISTS FOR (c:Chunk) ON (c.tenant_id)",
                "CREATE INDEX entity_type_idx IF NOT EXISTS FOR (e:Entity) ON (e.type)",
            ]
            
            for index in indexes:
                try:
                    await session.run(index)
                    logger.info(f"Created index: {index.split()[2]}")
                except Exception as e:
                    logger.warning(f"Index creation failed (may already exist): {e}")
            
        logger.info("Neo4j initialization completed")
        
    finally:
        await driver.close()


async def main():
    """Main initialization function."""
    logger.info("Starting database initialization...")
    
    try:
        # Wait for PostgreSQL to be ready
        max_retries = 30
        for attempt in range(max_retries):
            try:
                conn = await asyncpg.connect(
                    settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
                )
                await conn.close()
                logger.info("PostgreSQL is ready")
                break
            except Exception as e:
                if attempt == max_retries - 1:
                    raise e
                logger.info(f"Waiting for PostgreSQL... (attempt {attempt + 1}/{max_retries})")
                await asyncio.sleep(2)
        
        # Initialize PostgreSQL
        await create_extensions()
        await create_base_tables()
        await create_demo_tenant()
        
        # Initialize Neo4j
        await initialize_neo4j()
        
        logger.info("Database initialization completed successfully!")
        
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())