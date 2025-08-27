"""
Neo4j database connection and schema management for knowledge graphs.

This module implements multi-tenant Neo4j integration with graph schema
management following the patterns from the research documentation.
"""
import asyncio
import logging
from typing import Dict, Any, List, Optional, Union
from contextlib import asynccontextmanager
from neo4j import GraphDatabase, AsyncGraphDatabase
from neo4j.exceptions import ServiceUnavailable, TransactionError
import json
from datetime import datetime, timezone

from ..shared.config import settings
from ..shared.exceptions import PlatformException

logger = logging.getLogger(__name__)

class GraphDatabaseException(PlatformException):
    """Exception raised for graph database operations."""
    pass

class Neo4jConnection:
    """
    Manages Neo4j database connections with multi-tenant support.
    
    Implements database-level multi-tenancy as recommended in the research
    for complete tenant isolation while sharing infrastructure.
    """
    
    def __init__(self, 
                 uri: str = None,
                 username: str = None, 
                 password: str = None):
        self.uri = uri or settings.neo4j_uri
        self.username = username or settings.neo4j_username
        self.password = password or settings.neo4j_password
        self._driver = None
        self._tenant_databases = {}
        
    async def initialize(self):
        """Initialize Neo4j driver and system database connection."""
        try:
            self._driver = AsyncGraphDatabase.driver(
                self.uri,
                auth=(self.username, self.password),
                max_connection_lifetime=3600,  # 1 hour
                max_connection_pool_size=50,
                connection_acquisition_timeout=60,
                encrypted=True if 'neo4j+s' in self.uri else False
            )
            
            # Verify connectivity
            await self._driver.verify_connectivity()
            logger.info("Neo4j driver initialized successfully")
            
            # Initialize system database for tenant management
            await self._initialize_system_database()
            
        except Exception as e:
            logger.error(f"Failed to initialize Neo4j driver: {e}")
            raise GraphDatabaseException(f"Neo4j initialization failed: {str(e)}")
    
    async def close(self):
        """Close Neo4j driver and all connections."""
        if self._driver:
            await self._driver.close()
            self._driver = None
            logger.info("Neo4j driver closed")
    
    async def _initialize_system_database(self):
        """Initialize system database for tenant management."""
        async with self._driver.session(database="system") as session:
            # Check Neo4j version and capabilities
            result = await session.run("CALL dbms.components() YIELD versions RETURN versions[0] as version")
            version_record = await result.single()
            logger.info(f"Neo4j version: {version_record['version']}")
            
            # Create tenant registry
            await session.run("""
                MERGE (registry:TenantRegistry {name: 'aichemist_tenants'})
                ON CREATE SET 
                    registry.created_at = datetime(),
                    registry.tenant_count = 0
                RETURN registry
            """)
    
    async def create_tenant_database(self, tenant_id: str) -> bool:
        """
        Create isolated database for tenant with proper schema.
        
        Args:
            tenant_id: Unique tenant identifier
            
        Returns:
            True if database created successfully
        """
        database_name = f"tenant_{tenant_id.lower().replace('-', '_')}"
        
        try:
            # Check if database already exists
            async with self._driver.session(database="system") as session:
                result = await session.run(
                    "SHOW DATABASES WHERE name = $name", 
                    name=database_name
                )
                if await result.single():
                    logger.info(f"Tenant database {database_name} already exists")
                    return True
                
                # Create new database
                await session.run(f"CREATE DATABASE `{database_name}`")
                logger.info(f"Created tenant database: {database_name}")
            
            # Initialize schema for the new tenant database
            await self._initialize_tenant_schema(database_name, tenant_id)
            
            # Register tenant in system registry
            await self._register_tenant(tenant_id, database_name)
            
            # Cache database name
            self._tenant_databases[tenant_id] = database_name
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to create tenant database for {tenant_id}: {e}")
            raise GraphDatabaseException(f"Tenant database creation failed: {str(e)}")
    
    async def _initialize_tenant_schema(self, database_name: str, tenant_id: str):
        """
        Initialize knowledge graph schema for tenant database.
        
        Implements the hierarchical document structure from research:
        Documents -> Sections -> Chunks -> Entities
        """
        async with self._driver.session(database=database_name) as session:
            # Create constraints for unique entities
            constraints = [
                "CREATE CONSTRAINT tenant_document_id IF NOT EXISTS FOR (d:Document) REQUIRE d.id IS UNIQUE",
                "CREATE CONSTRAINT tenant_section_id IF NOT EXISTS FOR (s:Section) REQUIRE s.id IS UNIQUE", 
                "CREATE CONSTRAINT tenant_chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
                "CREATE CONSTRAINT tenant_entity_id IF NOT EXISTS FOR (e:Entity) REQUIRE e.id IS UNIQUE",
                "CREATE CONSTRAINT tenant_concept_id IF NOT EXISTS FOR (c:Concept) REQUIRE c.id IS UNIQUE"
            ]
            
            for constraint in constraints:
                try:
                    await session.run(constraint)
                except Exception as e:
                    if "already exists" not in str(e):
                        logger.warning(f"Failed to create constraint: {e}")
            
            # Create indexes for performance
            indexes = [
                "CREATE INDEX tenant_entity_type IF NOT EXISTS FOR (e:Entity) ON (e.type)",
                "CREATE INDEX tenant_entity_name IF NOT EXISTS FOR (e:Entity) ON (e.name)",
                "CREATE INDEX tenant_document_source IF NOT EXISTS FOR (d:Document) ON (d.source_url)",
                "CREATE INDEX tenant_chunk_content IF NOT EXISTS FOR (c:Chunk) ON (c.content_hash)",
                "CREATE INDEX tenant_concept_domain IF NOT EXISTS FOR (c:Concept) ON (c.domain)"
            ]
            
            for index in indexes:
                try:
                    await session.run(index)
                except Exception as e:
                    if "already exists" not in str(e):
                        logger.warning(f"Failed to create index: {e}")
            
            # Create tenant metadata node
            await session.run("""
                MERGE (tenant:Tenant {id: $tenant_id})
                ON CREATE SET 
                    tenant.created_at = datetime(),
                    tenant.document_count = 0,
                    tenant.entity_count = 0,
                    tenant.relationship_count = 0
                RETURN tenant
            """, tenant_id=tenant_id)
            
            logger.info(f"Initialized schema for tenant database: {database_name}")
    
    async def _register_tenant(self, tenant_id: str, database_name: str):
        """Register tenant in system registry."""
        async with self._driver.session(database="system") as session:
            await session.run("""
                MATCH (registry:TenantRegistry {name: 'aichemist_tenants'})
                MERGE (tenant:TenantInfo {id: $tenant_id})
                ON CREATE SET 
                    tenant.database_name = $database_name,
                    tenant.created_at = datetime(),
                    tenant.status = 'active',
                    registry.tenant_count = registry.tenant_count + 1
                ON MATCH SET
                    tenant.database_name = $database_name,
                    tenant.updated_at = datetime()
                MERGE (registry)-[:MANAGES]->(tenant)
                RETURN tenant
            """, tenant_id=tenant_id, database_name=database_name)
    
    async def get_tenant_database(self, tenant_id: str) -> str:
        """
        Get database name for tenant, creating if necessary.
        
        Args:
            tenant_id: Unique tenant identifier
            
        Returns:
            Database name for the tenant
        """
        if tenant_id in self._tenant_databases:
            return self._tenant_databases[tenant_id]
        
        # Check system registry
        async with self._driver.session(database="system") as session:
            result = await session.run("""
                MATCH (tenant:TenantInfo {id: $tenant_id})
                RETURN tenant.database_name as database_name
            """, tenant_id=tenant_id)
            
            record = await result.single()
            if record:
                database_name = record["database_name"]
                self._tenant_databases[tenant_id] = database_name
                return database_name
        
        # Create new tenant database
        await self.create_tenant_database(tenant_id)
        return self._tenant_databases[tenant_id]
    
    @asynccontextmanager
    async def session(self, tenant_id: str, **kwargs):
        """
        Create Neo4j session for specific tenant.
        
        Args:
            tenant_id: Unique tenant identifier
            **kwargs: Additional session parameters
        """
        if not self._driver:
            raise GraphDatabaseException("Neo4j driver not initialized")
        
        database_name = await self.get_tenant_database(tenant_id)
        
        async with self._driver.session(database=database_name, **kwargs) as session:
            try:
                yield session
            except TransactionError as e:
                logger.error(f"Transaction error for tenant {tenant_id}: {e}")
                raise GraphDatabaseException(f"Transaction failed: {str(e)}")
            except Exception as e:
                logger.error(f"Session error for tenant {tenant_id}: {e}")
                raise GraphDatabaseException(f"Session failed: {str(e)}")
    
    async def execute_query(self, 
                           tenant_id: str, 
                           query: str, 
                           parameters: Dict[str, Any] = None) -> List[Dict[str, Any]]:
        """
        Execute Cypher query for specific tenant.
        
        Args:
            tenant_id: Unique tenant identifier
            query: Cypher query string
            parameters: Query parameters
            
        Returns:
            List of result records as dictionaries
        """
        async with self.session(tenant_id) as session:
            result = await session.run(query, parameters or {})
            records = []
            async for record in result:
                records.append(dict(record))
            return records
    
    async def execute_write_query(self,
                                 tenant_id: str,
                                 query: str,
                                 parameters: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        Execute write query within transaction for specific tenant.
        
        Args:
            tenant_id: Unique tenant identifier
            query: Cypher query string
            parameters: Query parameters
            
        Returns:
            Query execution summary
        """
        async with self.session(tenant_id) as session:
            result = await session.execute_write(
                lambda tx: tx.run(query, parameters or {})
            )
            
            return {
                "nodes_created": result.summary.counters.nodes_created,
                "relationships_created": result.summary.counters.relationships_created,
                "properties_set": result.summary.counters.properties_set,
                "execution_time_ms": result.summary.result_available_after + result.summary.result_consumed_after
            }
    
    async def get_tenant_statistics(self, tenant_id: str) -> Dict[str, Any]:
        """Get statistics for tenant's knowledge graph."""
        stats_query = """
        MATCH (tenant:Tenant {id: $tenant_id})
        OPTIONAL MATCH (tenant)-[:OWNS]->(d:Document)
        OPTIONAL MATCH (d)-[:CONTAINS]->(c:Chunk)
        OPTIONAL MATCH (c)-[:MENTIONS]->(e:Entity)
        OPTIONAL MATCH (e)-[r]->(e2:Entity)
        RETURN 
            count(DISTINCT d) as document_count,
            count(DISTINCT c) as chunk_count,
            count(DISTINCT e) as entity_count,
            count(DISTINCT r) as relationship_count,
            tenant.created_at as created_at
        """
        
        results = await self.execute_query(tenant_id, stats_query, {"tenant_id": tenant_id})
        if results:
            return results[0]
        return {
            "document_count": 0,
            "chunk_count": 0, 
            "entity_count": 0,
            "relationship_count": 0,
            "created_at": None
        }

# Global Neo4j connection instance
_neo4j_connection = None

async def get_graph_database() -> Neo4jConnection:
    """Get the global Neo4j connection instance."""
    global _neo4j_connection
    if _neo4j_connection is None:
        _neo4j_connection = Neo4jConnection()
        await _neo4j_connection.initialize()
    return _neo4j_connection

async def close_graph_database():
    """Close the global Neo4j connection."""
    global _neo4j_connection
    if _neo4j_connection:
        await _neo4j_connection.close()
        _neo4j_connection = None