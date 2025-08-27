"""
Multi-tenant middleware for the FastAPI Gateway.
"""
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from src.shared.config import settings
from src.shared.logging import get_logger, set_tenant_context
from src.shared.exceptions import TenantNotFoundError
from src.shared.database import db_manager

logger = get_logger(__name__)


class TenantMiddleware(BaseHTTPMiddleware):
    """Multi-tenant context middleware."""
    
    async def dispatch(self, request: Request, call_next):
        """Process tenant context for each request."""
        
        try:
            # Skip tenant processing for public paths
            if (request.url.path in ["/health", "/docs", "/openapi.json", "/redoc"] or
                request.url.path.startswith("/docs") or
                request.url.path.startswith("/redoc")):
                return await call_next(request)
            
            # Get tenant ID from request state (set by auth middleware)
            tenant_id = getattr(request.state, 'tenant_id', None)
            
            if not tenant_id:
                if settings.is_development:
                    tenant_id = "demo"
                    request.state.tenant_id = tenant_id
                else:
                    raise TenantNotFoundError("No tenant context available")
            
            # Validate tenant exists and is active
            if not await self._validate_tenant(tenant_id):
                raise TenantNotFoundError(f"Tenant not found or inactive: {tenant_id}")
            
            # Set tenant context for logging and database operations
            set_tenant_context(tenant_id)
            request.state.db_schema = f"tenant_{tenant_id}"
            
            logger.debug("Tenant context set", tenant_id=tenant_id)
            
            response = await call_next(request)
            return response
            
        except TenantNotFoundError as e:
            logger.warning("Tenant validation failed", error=str(e))
            return Response(
                content='{"error": {"code": "TenantNotFoundError", "message": "Tenant not found"}}',
                status_code=404,
                media_type="application/json"
            )
        except Exception as e:
            logger.error("Tenant middleware error", exc_info=e)
            return Response(
                content='{"error": {"code": "InternalServerError", "message": "Tenant processing error"}}',
                status_code=500,
                media_type="application/json"
            )
    
    async def _validate_tenant(self, tenant_id: str) -> bool:
        """Validate that tenant exists and is active."""
        try:
            async with db_manager.get_pg_connection() as conn:
                result = await conn.fetchrow(
                    "SELECT id, is_active FROM tenants WHERE id = $1",
                    tenant_id
                )
                
                if not result:
                    logger.warning("Tenant not found in database", tenant_id=tenant_id)
                    return False
                
                if not result['is_active']:
                    logger.warning("Tenant is inactive", tenant_id=tenant_id)
                    return False
                
                return True
                
        except Exception as e:
            logger.error("Error validating tenant", tenant_id=tenant_id, exc_info=e)
            return False