"""
Authentication middleware for the FastAPI Gateway.
"""
from typing import Optional, Dict, Any
import jwt
from fastapi import Request, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from src.shared.config import settings
from src.shared.logging import get_logger, set_user_context
from src.shared.exceptions import AuthenticationError

logger = get_logger(__name__)


class AuthMiddleware(BaseHTTPMiddleware):
    """JWT-based authentication middleware."""
    
    # Endpoints that don't require authentication
    PUBLIC_PATHS = {
        "/health",
        "/docs",
        "/openapi.json",
        "/redoc",
        f"{settings.api_prefix}/auth/token",
        f"{settings.api_prefix}/auth/register",
    }
    
    async def dispatch(self, request: Request, call_next):
        """Process authentication for each request."""
        
        # Skip authentication for public paths
        if request.url.path in self.PUBLIC_PATHS:
            return await call_next(request)
        
        # Skip authentication for health checks and docs
        if (request.url.path.startswith("/docs") or 
            request.url.path.startswith("/redoc") or
            request.url.path == "/openapi.json"):
            return await call_next(request)
        
        try:
            # Extract and validate JWT token
            token_data = await self._extract_and_validate_token(request)
            
            if token_data:
                # Set user context in request state
                request.state.user_id = token_data.get("user_id")
                request.state.tenant_id = token_data.get("tenant_id")
                request.state.user_roles = token_data.get("roles", [])
                request.state.is_authenticated = True
                
                # Set logging context
                set_user_context(token_data.get("user_id"))
                
                logger.debug(
                    "User authenticated",
                    user_id=token_data.get("user_id"),
                    tenant_id=token_data.get("tenant_id")
                )
            else:
                # For development, allow unauthenticated access
                if settings.is_development:
                    request.state.user_id = "dev-user"
                    request.state.tenant_id = "demo"
                    request.state.user_roles = ["admin"]
                    request.state.is_authenticated = False
                else:
                    raise AuthenticationError("Authentication required")
            
            response = await call_next(request)
            return response
            
        except AuthenticationError as e:
            logger.warning("Authentication failed", error=str(e))
            return Response(
                content='{"error": {"code": "AuthenticationError", "message": "Authentication failed"}}',
                status_code=401,
                media_type="application/json"
            )
        except Exception as e:
            logger.error("Authentication middleware error", exc_info=e)
            return Response(
                content='{"error": {"code": "InternalServerError", "message": "Authentication error"}}',
                status_code=500,
                media_type="application/json"
            )
    
    async def _extract_and_validate_token(self, request: Request) -> Optional[Dict[str, Any]]:
        """Extract and validate JWT token from request."""
        
        # Check Authorization header
        auth_header = request.headers.get("Authorization")
        if not auth_header:
            return None
        
        if not auth_header.startswith("Bearer "):
            raise AuthenticationError("Invalid authorization header format")
        
        token = auth_header[7:]  # Remove "Bearer " prefix
        
        try:
            # Decode JWT token
            payload = jwt.decode(
                token,
                settings.jwt_secret,
                algorithms=[settings.jwt_algorithm]
            )
            
            # Validate required fields
            required_fields = ["user_id", "tenant_id", "exp"]
            for field in required_fields:
                if field not in payload:
                    raise AuthenticationError(f"Token missing required field: {field}")
            
            return payload
            
        except jwt.ExpiredSignatureError:
            raise AuthenticationError("Token has expired")
        except jwt.InvalidTokenError as e:
            raise AuthenticationError(f"Invalid token: {str(e)}")
    
    def _has_permission(self, user_roles: list, required_permission: str) -> bool:
        """Check if user has required permission."""
        # Simple role-based permissions
        role_permissions = {
            "admin": ["*"],  # Admin has all permissions
            "user": ["read", "write"],
            "readonly": ["read"]
        }
        
        for role in user_roles:
            permissions = role_permissions.get(role, [])
            if "*" in permissions or required_permission in permissions:
                return True
        
        return False