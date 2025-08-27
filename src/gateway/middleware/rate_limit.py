"""
Rate limiting middleware for the FastAPI Gateway.
"""
import time
from typing import Dict, List
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from src.shared.config import settings
from src.shared.logging import get_logger
from src.shared.exceptions import RateLimitError
from src.shared.utils import RateLimiter

logger = get_logger(__name__)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Rate limiting middleware with tenant-aware quotas."""
    
    def __init__(self, app):
        super().__init__(app)
        self.rate_limiter = RateLimiter()
        
        # Default rate limits per tenant tier
        self.rate_limits = {
            "starter": {"requests_per_minute": 100, "requests_per_hour": 1000},
            "professional": {"requests_per_minute": 1000, "requests_per_hour": 10000},
            "enterprise": {"requests_per_minute": -1, "requests_per_hour": -1}  # Unlimited
        }
    
    async def dispatch(self, request: Request, call_next):
        """Apply rate limiting based on tenant and user context."""
        
        try:
            # Skip rate limiting for public paths
            if (request.url.path in ["/health", "/docs", "/openapi.json", "/redoc"] or
                request.url.path.startswith("/docs") or
                request.url.path.startswith("/redoc")):
                return await call_next(request)
            
            # Get tenant and user context
            tenant_id = getattr(request.state, 'tenant_id', None)
            user_id = getattr(request.state, 'user_id', None)
            
            if not tenant_id:
                # Skip rate limiting if no tenant context
                return await call_next(request)
            
            # Get tenant tier and rate limits
            tenant_tier = await self._get_tenant_tier(tenant_id)
            limits = self.rate_limits.get(tenant_tier, self.rate_limits["starter"])
            
            # Skip if unlimited
            if limits["requests_per_minute"] == -1:
                return await call_next(request)
            
            # Create rate limit keys
            tenant_key = f"tenant:{tenant_id}"
            user_key = f"user:{tenant_id}:{user_id}" if user_id else tenant_key
            
            # Check rate limits
            await self._check_rate_limit(
                tenant_key, 
                limits["requests_per_minute"], 
                60,
                "tenant per-minute limit"
            )
            
            await self._check_rate_limit(
                tenant_key + ":hourly", 
                limits["requests_per_hour"], 
                3600,
                "tenant per-hour limit"
            )
            
            # Per-user rate limit (more restrictive)
            if user_id:
                user_limit = min(limits["requests_per_minute"] // 4, 50)  # 25% of tenant limit
                await self._check_rate_limit(
                    user_key, 
                    user_limit, 
                    60,
                    "user per-minute limit"
                )
            
            # Add rate limit headers to response
            response = await call_next(request)
            
            # Add rate limit info to headers
            remaining_tenant = self.rate_limiter.get_remaining_calls(
                tenant_key, limits["requests_per_minute"], 60
            )
            
            response.headers["X-RateLimit-Limit"] = str(limits["requests_per_minute"])
            response.headers["X-RateLimit-Remaining"] = str(remaining_tenant)
            response.headers["X-RateLimit-Reset"] = str(int(time.time()) + 60)
            
            return response
            
        except RateLimitError as e:
            logger.warning(
                "Rate limit exceeded",
                tenant_id=tenant_id,
                user_id=user_id,
                error=str(e)
            )
            
            return Response(
                content=f'{{"error": {{"code": "RateLimitError", "message": "{e.message}"}}}}',
                status_code=429,
                media_type="application/json",
                headers={
                    "Retry-After": str(e.details.get("retry_after", 60))
                }
            )
        except Exception as e:
            logger.error("Rate limit middleware error", exc_info=e)
            return await call_next(request)  # Continue on error
    
    async def _check_rate_limit(self, key: str, limit: int, window: int, description: str):
        """Check if request is within rate limit."""
        if not await self.rate_limiter.is_allowed(key, limit, window):
            raise RateLimitError(
                resource=description,
                limit=limit,
                window=f"{window}s",
                retry_after=window
            )
    
    async def _get_tenant_tier(self, tenant_id: str) -> str:
        """Get tenant tier from database."""
        try:
            from src.shared.database import db_manager
            
            async with db_manager.get_pg_connection() as conn:
                result = await conn.fetchrow(
                    "SELECT tier FROM tenants WHERE id = $1",
                    tenant_id
                )
                
                if result:
                    return result['tier']
                
        except Exception as e:
            logger.error("Error fetching tenant tier", tenant_id=tenant_id, exc_info=e)
        
        return "starter"  # Default to most restrictive tier