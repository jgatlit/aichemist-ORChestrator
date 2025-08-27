"""
Multi-tenant architecture package for the Hybrid AI Agent Platform.

This package provides comprehensive multi-tenant capabilities including:
- Tenant isolation through schema separation and row-level security
- Resource quotas and usage tracking
- Tenant routing and context management
- Billing integration and subscription management
"""

from .tenant_manager import (
    TenantManager,
    TenantRouter,
    SchemaManager,
    TenantContext,
    TenantException,
    get_tenant_manager
)

__all__ = [
    "TenantManager",
    "TenantRouter", 
    "SchemaManager",
    "TenantContext",
    "TenantException",
    "get_tenant_manager"
]