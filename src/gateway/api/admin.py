"""
Administration API endpoints.
"""
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, Request, HTTPException, status
from pydantic import BaseModel

from src.shared.database import get_pg_connection
from src.shared.logging import get_logger

logger = get_logger(__name__)
router = APIRouter()


class TenantModel(BaseModel):
    """Tenant model."""
    id: str
    name: str
    tier: str
    is_active: bool
    created_at: str
    settings: Dict[str, Any]


class SystemMetrics(BaseModel):
    """System metrics model."""
    total_tenants: int
    active_tenants: int
    total_documents: int
    total_chunks: int
    storage_used_mb: float


def require_admin_role(request: Request):
    """Require admin role for access."""
    user_roles = getattr(request.state, 'user_roles', [])
    if 'admin' not in user_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )


@router.get("/tenants", response_model=List[TenantModel])
async def list_tenants(
    request: Request,
    conn = Depends(get_pg_connection),
    _admin = Depends(require_admin_role)
):
    """List all tenants (admin only)."""
    try:
        tenants = await conn.fetch(
            """
            SELECT id, name, tier, is_active, created_at, settings
            FROM tenants
            ORDER BY created_at DESC
            """
        )
        
        return [
            TenantModel(
                id=tenant['id'],
                name=tenant['name'],
                tier=tenant['tier'],
                is_active=tenant['is_active'],
                created_at=tenant['created_at'].isoformat(),
                settings=tenant['settings'] or {}
            )
            for tenant in tenants
        ]
        
    except Exception as e:
        logger.error("List tenants error", exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list tenants"
        )


@router.get("/metrics", response_model=SystemMetrics)
async def get_system_metrics(
    request: Request,
    conn = Depends(get_pg_connection),
    _admin = Depends(require_admin_role)
):
    """Get system metrics (admin only)."""
    try:
        # Get tenant counts
        tenant_stats = await conn.fetchrow(
            """
            SELECT 
                COUNT(*) as total_tenants,
                COUNT(*) FILTER (WHERE is_active = true) as active_tenants
            FROM tenants
            """
        )
        
        # TODO: Get document and chunk counts across all tenants
        # This would require querying all tenant schemas
        
        return SystemMetrics(
            total_tenants=tenant_stats['total_tenants'],
            active_tenants=tenant_stats['active_tenants'],
            total_documents=0,  # TODO: Implement
            total_chunks=0,     # TODO: Implement
            storage_used_mb=0.0 # TODO: Implement
        )
        
    except Exception as e:
        logger.error("Get system metrics error", exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get system metrics"
        )


@router.get("/health-detailed")
async def detailed_health_check(
    request: Request,
    _admin = Depends(require_admin_role)
):
    """Detailed health check (admin only)."""
    health_status = {
        "status": "healthy",
        "services": {},
        "version": "1.0.0"
    }
    
    # TODO: Check all service health
    # - PostgreSQL
    # - Neo4j
    # - Redis
    # - External APIs
    
    return health_status