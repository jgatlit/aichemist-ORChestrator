"""
Tenant management system with routing, isolation, and resource management.

This module provides comprehensive tenant management capabilities including
tenant routing, schema isolation, resource quotas, and usage tracking.
"""
import asyncio
import uuid
import hashlib
import secrets
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Set, Tuple
from dataclasses import dataclass
import logging
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy import select, update, delete, func, text
from sqlalchemy.exc import IntegrityError

from ..shared.models import (
    Tenant, TenantUser, TenantAPIKey, ResourceQuota, UsageRecord,
    TenantSchema, TenantConfiguration, AuditLog,
    TenantStatus, SubscriptionTier, UsageMetricType, QuotaType
)
from ..shared.database import get_async_session
from ..shared.logging import get_logger
from ..shared.exceptions import PlatformException

logger = get_logger(__name__)

class TenantException(PlatformException):
    """Exception for tenant management operations."""
    pass

@dataclass
class TenantContext:
    """Current tenant context for request isolation."""
    tenant_id: str
    tenant_slug: str
    schema_name: str
    subscription_tier: SubscriptionTier
    is_active: bool
    features_enabled: List[str]
    quotas: Dict[str, Any]

class TenantRouter:
    """
    Tenant routing system for request isolation and schema selection.
    
    Supports multiple tenant identification strategies:
    - Domain-based routing (subdomain.app.com)
    - Header-based routing (X-Tenant-ID)
    - API key-based routing (Bearer token)
    - Path-based routing (/tenant/slug/...)
    """
    
    def __init__(self):
        self.tenant_cache: Dict[str, TenantContext] = {}
        self.cache_ttl = 300  # 5 minutes
        self.cache_timestamps: Dict[str, datetime] = {}
    
    async def identify_tenant(self, 
                             domain: Optional[str] = None,
                             tenant_header: Optional[str] = None,
                             api_key: Optional[str] = None,
                             path_slug: Optional[str] = None) -> Optional[TenantContext]:
        """
        Identify tenant from various sources with caching.
        
        Args:
            domain: Request domain (e.g., "customer.app.com")
            tenant_header: X-Tenant-ID header value
            api_key: Authorization bearer token
            path_slug: Tenant slug from URL path
            
        Returns:
            TenantContext if tenant identified, None otherwise
        """
        # Try different identification strategies
        tenant = None
        
        # 1. API Key authentication (highest priority)
        if api_key:
            tenant = await self._identify_by_api_key(api_key)
        
        # 2. Domain-based routing
        if not tenant and domain:
            tenant = await self._identify_by_domain(domain)
        
        # 3. Header-based routing
        if not tenant and tenant_header:
            tenant = await self._identify_by_header(tenant_header)
        
        # 4. Path-based routing
        if not tenant and path_slug:
            tenant = await self._identify_by_slug(path_slug)
        
        return tenant
    
    async def _identify_by_api_key(self, api_key: str) -> Optional[TenantContext]:
        """Identify tenant by API key."""
        # Hash the API key for database lookup
        key_hash = hashlib.sha256(api_key.encode()).hexdigest()
        
        async with get_async_session() as session:
            # Query API key with tenant relationship
            stmt = (
                select(TenantAPIKey)
                .options(selectinload(TenantAPIKey.tenant))
                .where(
                    TenantAPIKey.key_hash == key_hash,
                    TenantAPIKey.is_active == True
                )
            )
            
            result = await session.execute(stmt)
            api_key_obj = result.scalar_one_or_none()
            
            if not api_key_obj or not api_key_obj.tenant:
                return None
            
            # Check if API key has expired
            if api_key_obj.expires_at and api_key_obj.expires_at < datetime.utcnow():
                return None
            
            # Update last used timestamp
            api_key_obj.last_used_at = datetime.utcnow()
            api_key_obj.total_requests += 1
            await session.commit()
            
            return await self._build_tenant_context(api_key_obj.tenant)
    
    async def _identify_by_domain(self, domain: str) -> Optional[TenantContext]:
        """Identify tenant by domain/subdomain."""
        # Extract subdomain if present
        subdomain = None
        if '.' in domain:
            parts = domain.split('.')
            if len(parts) > 2:  # subdomain.domain.com
                subdomain = parts[0]
        
        cache_key = f"domain:{domain}"
        cached = self._get_cached_tenant(cache_key)
        if cached:
            return cached
        
        async with get_async_session() as session:
            # Query by domain or extracted subdomain
            conditions = [Tenant.domain == domain]
            if subdomain:
                conditions.append(Tenant.slug == subdomain)
            
            stmt = (
                select(Tenant)
                .where(
                    *conditions,
                    Tenant.status == TenantStatus.ACTIVE
                )
            )
            
            result = await session.execute(stmt)
            tenant = result.scalar_one_or_none()
            
            if not tenant:
                return None
            
            context = await self._build_tenant_context(tenant)
            self._cache_tenant(cache_key, context)
            
            return context
    
    async def _identify_by_header(self, tenant_id: str) -> Optional[TenantContext]:
        """Identify tenant by header value (tenant ID or slug)."""
        cache_key = f"header:{tenant_id}"
        cached = self._get_cached_tenant(cache_key)
        if cached:
            return cached
        
        async with get_async_session() as session:
            # Try by UUID first, then by slug
            try:
                uuid.UUID(tenant_id)
                condition = Tenant.id == tenant_id
            except ValueError:
                condition = Tenant.slug == tenant_id
            
            stmt = (
                select(Tenant)
                .where(
                    condition,
                    Tenant.status == TenantStatus.ACTIVE
                )
            )
            
            result = await session.execute(stmt)
            tenant = result.scalar_one_or_none()
            
            if not tenant:
                return None
            
            context = await self._build_tenant_context(tenant)
            self._cache_tenant(cache_key, context)
            
            return context
    
    async def _identify_by_slug(self, slug: str) -> Optional[TenantContext]:
        """Identify tenant by URL path slug."""
        return await self._identify_by_header(slug)  # Same logic
    
    async def _build_tenant_context(self, tenant: Tenant) -> TenantContext:
        """Build complete tenant context with quotas and features."""
        # Load quotas
        quotas = {}
        for quota in tenant.quotas:
            quotas[quota.metric_type.value] = {
                "limit": quota.limit_value,
                "type": quota.quota_type.value,
                "warning_threshold": quota.warning_threshold,
                "is_active": quota.is_active
            }
        
        return TenantContext(
            tenant_id=str(tenant.id),
            tenant_slug=tenant.slug,
            schema_name=tenant.schema_name,
            subscription_tier=tenant.subscription_tier,
            is_active=tenant.is_active,
            features_enabled=tenant.features_enabled or [],
            quotas=quotas
        )
    
    def _get_cached_tenant(self, cache_key: str) -> Optional[TenantContext]:
        """Get tenant from cache if valid."""
        if cache_key not in self.tenant_cache:
            return None
        
        timestamp = self.cache_timestamps.get(cache_key)
        if not timestamp or (datetime.utcnow() - timestamp).seconds > self.cache_ttl:
            # Cache expired
            self.tenant_cache.pop(cache_key, None)
            self.cache_timestamps.pop(cache_key, None)
            return None
        
        return self.tenant_cache[cache_key]
    
    def _cache_tenant(self, cache_key: str, context: TenantContext):
        """Cache tenant context."""
        self.tenant_cache[cache_key] = context
        self.cache_timestamps[cache_key] = datetime.utcnow()
    
    def clear_cache(self, tenant_id: Optional[str] = None):
        """Clear tenant cache (all or specific tenant)."""
        if tenant_id:
            # Clear all cache entries for specific tenant
            keys_to_remove = []
            for key, context in self.tenant_cache.items():
                if context.tenant_id == tenant_id:
                    keys_to_remove.append(key)
            
            for key in keys_to_remove:
                self.tenant_cache.pop(key, None)
                self.cache_timestamps.pop(key, None)
        else:
            # Clear all cache
            self.tenant_cache.clear()
            self.cache_timestamps.clear()

class SchemaManager:
    """
    Database schema management for tenant isolation.
    
    Handles schema creation, migration, and cleanup for tenant isolation.
    """
    
    def __init__(self):
        self.schema_cache: Set[str] = set()
    
    async def create_tenant_schema(self, tenant_id: str, schema_name: str) -> bool:
        """
        Create isolated schema for tenant with proper security policies.
        
        Args:
            tenant_id: Tenant UUID
            schema_name: Schema name to create
            
        Returns:
            True if successful, False otherwise
        """
        try:
            async with get_async_session() as session:
                # Create schema
                await session.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema_name}"))
                
                # Set up schema permissions
                await session.execute(text(f"""
                    GRANT USAGE ON SCHEMA {schema_name} TO application_role;
                    GRANT CREATE ON SCHEMA {schema_name} TO application_role;
                """))
                
                # Create tenant-specific tables in schema
                await self._create_tenant_tables(session, schema_name)
                
                # Set up Row Level Security policies
                await self._setup_rls_policies(session, schema_name, tenant_id)
                
                await session.commit()
                
                # Update tenant schema record
                await self._update_tenant_schema_record(session, tenant_id, schema_name)
                
                self.schema_cache.add(schema_name)
                logger.info(f"Created tenant schema: {schema_name}")
                
                return True
                
        except Exception as e:
            logger.error(f"Failed to create tenant schema {schema_name}: {e}")
            return False
    
    async def _create_tenant_tables(self, session: AsyncSession, schema_name: str):
        """Create tenant-specific tables in the schema."""
        # Tables that should be created in tenant schema
        tenant_tables = [
            "documents",
            "document_chunks", 
            "embeddings",
            "knowledge_graph_nodes",
            "knowledge_graph_edges",
            "workflows",
            "workflow_executions",
            "agent_sessions"
        ]
        
        for table in tenant_tables:
            # This would contain the actual table creation DDL
            # For now, we'll create placeholder tables
            await session.execute(text(f"""
                CREATE TABLE IF NOT EXISTS {schema_name}.{table} (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    tenant_id UUID NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                )
            """))
    
    async def _setup_rls_policies(self, session: AsyncSession, schema_name: str, tenant_id: str):
        """Set up Row Level Security policies for tenant isolation."""
        # Enable RLS on tenant tables
        tenant_tables = [
            "documents", "document_chunks", "embeddings",
            "knowledge_graph_nodes", "knowledge_graph_edges",
            "workflows", "workflow_executions", "agent_sessions"
        ]
        
        for table in tenant_tables:
            # Enable RLS
            await session.execute(text(f"""
                ALTER TABLE {schema_name}.{table} ENABLE ROW LEVEL SECURITY
            """))
            
            # Create RLS policy
            await session.execute(text(f"""
                CREATE POLICY tenant_isolation_{table} 
                ON {schema_name}.{table}
                FOR ALL TO application_role
                USING (tenant_id = '{tenant_id}'::uuid)
            """))
    
    async def _update_tenant_schema_record(self, session: AsyncSession, tenant_id: str, schema_name: str):
        """Update tenant schema record in database."""
        tenant_schema = TenantSchema(
            tenant_id=tenant_id,
            schema_name=schema_name,
            is_active=True,
            is_initialized=True,
            current_version="1.0.0",
            last_migration_at=datetime.utcnow()
        )
        
        session.add(tenant_schema)
        await session.commit()
    
    async def delete_tenant_schema(self, schema_name: str) -> bool:
        """
        Delete tenant schema and all associated data.
        
        WARNING: This permanently deletes all tenant data!
        """
        try:
            async with get_async_session() as session:
                # Drop schema cascade
                await session.execute(text(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE"))
                await session.commit()
                
                self.schema_cache.discard(schema_name)
                logger.warning(f"Deleted tenant schema: {schema_name}")
                
                return True
                
        except Exception as e:
            logger.error(f"Failed to delete tenant schema {schema_name}: {e}")
            return False
    
    def is_schema_cached(self, schema_name: str) -> bool:
        """Check if schema is in cache."""
        return schema_name in self.schema_cache

class TenantManager:
    """
    Comprehensive tenant management system.
    
    Handles tenant lifecycle, authentication, authorization, and resource management.
    """
    
    def __init__(self):
        self.router = TenantRouter()
        self.schema_manager = SchemaManager()
    
    async def create_tenant(self, 
                           name: str,
                           slug: str,
                           contact_email: str,
                           organization_name: Optional[str] = None,
                           subscription_tier: SubscriptionTier = SubscriptionTier.FREE,
                           domain: Optional[str] = None) -> Tenant:
        """
        Create a new tenant with complete isolation setup.
        
        Args:
            name: Tenant display name
            slug: URL-safe identifier
            contact_email: Primary contact email
            organization_name: Organization name
            subscription_tier: Subscription tier
            domain: Custom domain (optional)
            
        Returns:
            Created Tenant instance
            
        Raises:
            TenantException: If creation fails
        """
        try:
            async with get_async_session() as session:
                # Generate schema name
                schema_name = f"tenant_{slug.lower().replace('-', '_')}"
                
                # Create tenant record
                tenant = Tenant(
                    name=name,
                    slug=slug,
                    contact_email=contact_email,
                    organization_name=organization_name,
                    subscription_tier=subscription_tier,
                    domain=domain,
                    schema_name=schema_name,
                    status=TenantStatus.PENDING
                )
                
                session.add(tenant)
                await session.flush()  # Get tenant ID
                
                # Create tenant schema
                schema_created = await self.schema_manager.create_tenant_schema(
                    str(tenant.id), schema_name
                )
                
                if not schema_created:
                    raise TenantException("SchemaCreationFailed", "Failed to create tenant schema")
                
                # Create default quotas based on subscription tier
                await self._create_default_quotas(session, tenant)
                
                # Create initial admin user if needed
                # This would typically be done separately
                
                # Activate tenant
                tenant.status = TenantStatus.ACTIVE
                tenant.activated_at = datetime.utcnow()
                
                await session.commit()
                
                # Clear router cache to ensure fresh lookup
                self.router.clear_cache()
                
                logger.info(f"Created tenant: {slug} ({tenant.id})")
                
                return tenant
                
        except IntegrityError as e:
            logger.error(f"Tenant creation failed - integrity error: {e}")
            raise TenantException("DuplicateTenant", "Tenant slug or domain already exists")
        except Exception as e:
            logger.error(f"Tenant creation failed: {e}")
            raise TenantException("TenantCreationFailed", str(e))
    
    async def _create_default_quotas(self, session: AsyncSession, tenant: Tenant):
        """Create default quotas based on subscription tier."""
        quota_limits = {
            SubscriptionTier.FREE: {
                UsageMetricType.API_CALLS: 1000,
                UsageMetricType.DOCUMENTS_PROCESSED: 10,
                UsageMetricType.STORAGE_MB: 100,
                UsageMetricType.COMPUTE_MINUTES: 60
            },
            SubscriptionTier.BASIC: {
                UsageMetricType.API_CALLS: 10000,
                UsageMetricType.DOCUMENTS_PROCESSED: 100,
                UsageMetricType.STORAGE_MB: 1000,
                UsageMetricType.COMPUTE_MINUTES: 600
            },
            SubscriptionTier.PROFESSIONAL: {
                UsageMetricType.API_CALLS: 100000,
                UsageMetricType.DOCUMENTS_PROCESSED: 1000,
                UsageMetricType.STORAGE_MB: 10000,
                UsageMetricType.COMPUTE_MINUTES: 3600
            },
            SubscriptionTier.ENTERPRISE: {
                UsageMetricType.API_CALLS: 1000000,
                UsageMetricType.DOCUMENTS_PROCESSED: 10000,
                UsageMetricType.STORAGE_MB: 100000,
                UsageMetricType.COMPUTE_MINUTES: 36000
            }
        }
        
        limits = quota_limits.get(tenant.subscription_tier, quota_limits[SubscriptionTier.FREE])
        
        for metric_type, limit_value in limits.items():
            quota = ResourceQuota(
                tenant_id=tenant.id,
                metric_type=metric_type,
                quota_type=QuotaType.HARD_LIMIT,
                limit_value=limit_value,
                warning_threshold=80,
                is_active=True,
                reset_period="monthly"
            )
            session.add(quota)
    
    async def get_tenant_by_id(self, tenant_id: str) -> Optional[Tenant]:
        """Get tenant by ID with relationships loaded."""
        async with get_async_session() as session:
            stmt = (
                select(Tenant)
                .options(
                    selectinload(Tenant.quotas),
                    selectinload(Tenant.users),
                    selectinload(Tenant.api_keys)
                )
                .where(Tenant.id == tenant_id)
            )
            
            result = await session.execute(stmt)
            return result.scalar_one_or_none()
    
    async def get_tenant_by_slug(self, slug: str) -> Optional[Tenant]:
        """Get tenant by slug."""
        async with get_async_session() as session:
            stmt = select(Tenant).where(Tenant.slug == slug)
            result = await session.execute(stmt)
            return result.scalar_one_or_none()
    
    async def update_tenant(self, tenant_id: str, **updates) -> bool:
        """Update tenant with audit trail."""
        try:
            async with get_async_session() as session:
                # Get current tenant for audit trail
                current_tenant = await session.get(Tenant, tenant_id)
                if not current_tenant:
                    return False
                
                # Track changes for audit
                changes = {}
                for key, new_value in updates.items():
                    if hasattr(current_tenant, key):
                        old_value = getattr(current_tenant, key)
                        if old_value != new_value:
                            changes[key] = {"from": old_value, "to": new_value}
                
                # Apply updates
                stmt = (
                    update(Tenant)
                    .where(Tenant.id == tenant_id)
                    .values(**updates)
                )
                
                await session.execute(stmt)
                
                # Create audit log entry
                if changes:
                    audit_log = AuditLog(
                        tenant_id=tenant_id,
                        event_type="tenant_updated",
                        resource_type="tenant",
                        resource_id=tenant_id,
                        actor_type="system",
                        action="update",
                        changes=changes,
                        occurred_at=datetime.utcnow()
                    )
                    session.add(audit_log)
                
                await session.commit()
                
                # Clear cache
                self.router.clear_cache(tenant_id)
                
                return True
                
        except Exception as e:
            logger.error(f"Failed to update tenant {tenant_id}: {e}")
            return False
    
    async def delete_tenant(self, tenant_id: str, hard_delete: bool = False) -> bool:
        """
        Delete tenant (soft delete by default).
        
        Args:
            tenant_id: Tenant ID to delete
            hard_delete: If True, permanently delete all data
            
        Returns:
            True if successful
        """
        try:
            async with get_async_session() as session:
                tenant = await session.get(Tenant, tenant_id)
                if not tenant:
                    return False
                
                if hard_delete:
                    # Delete schema and all data
                    await self.schema_manager.delete_tenant_schema(tenant.schema_name)
                    
                    # Delete tenant record
                    await session.delete(tenant)
                else:
                    # Soft delete
                    tenant.status = TenantStatus.DEACTIVATED
                    tenant.suspended_at = datetime.utcnow()
                
                await session.commit()
                
                # Clear cache
                self.router.clear_cache(tenant_id)
                
                logger.info(f"Deleted tenant {tenant.slug} (hard_delete={hard_delete})")
                
                return True
                
        except Exception as e:
            logger.error(f"Failed to delete tenant {tenant_id}: {e}")
            return False
    
    async def create_api_key(self, 
                            tenant_id: str,
                            name: str,
                            scopes: List[str] = None,
                            expires_days: Optional[int] = None) -> Tuple[str, TenantAPIKey]:
        """
        Create API key for tenant.
        
        Args:
            tenant_id: Tenant ID
            name: API key name
            scopes: API scopes/permissions
            expires_days: Expiration in days (None for no expiration)
            
        Returns:
            Tuple of (raw_api_key, api_key_record)
        """
        # Generate secure API key
        api_key = f"ak_{secrets.token_urlsafe(32)}"
        key_hash = hashlib.sha256(api_key.encode()).hexdigest()
        key_prefix = api_key[:8]
        
        expires_at = None
        if expires_days:
            expires_at = datetime.utcnow() + timedelta(days=expires_days)
        
        async with get_async_session() as session:
            api_key_record = TenantAPIKey(
                tenant_id=tenant_id,
                name=name,
                key_hash=key_hash,
                key_prefix=key_prefix,
                scopes=scopes or [],
                expires_at=expires_at
            )
            
            session.add(api_key_record)
            await session.commit()
            
            logger.info(f"Created API key {name} for tenant {tenant_id}")
            
            return api_key, api_key_record

    @asynccontextmanager
    async def tenant_context(self, tenant_context: TenantContext):
        """
        Context manager for tenant-isolated operations.
        
        Sets up database session with proper tenant isolation.
        """
        async with get_async_session() as session:
            # Set tenant context for RLS
            await session.execute(text(
                f"SET app.current_tenant_id = '{tenant_context.tenant_id}'"
            ))
            
            # Set search path to tenant schema
            await session.execute(text(
                f"SET search_path = {tenant_context.schema_name}, public"
            ))
            
            try:
                yield session
            finally:
                # Reset session context
                await session.execute(text("RESET app.current_tenant_id"))
                await session.execute(text("RESET search_path"))

# Global tenant manager instance
_tenant_manager = None

async def get_tenant_manager() -> TenantManager:
    """Get global tenant manager instance."""
    global _tenant_manager
    if _tenant_manager is None:
        _tenant_manager = TenantManager()
    return _tenant_manager