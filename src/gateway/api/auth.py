"""
Authentication API endpoints.
"""
from datetime import datetime, timedelta
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr

from src.shared.config import settings
from src.shared.database import get_pg_connection
from src.shared.logging import get_logger
from src.shared.exceptions import AuthenticationError, ValidationError

logger = get_logger(__name__)
router = APIRouter()
security = HTTPBearer()
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


class TokenRequest(BaseModel):
    """Token request model."""
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    """Token response model."""
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: str
    tenant_id: str


class UserRegistration(BaseModel):
    """User registration model."""
    email: EmailStr
    password: str
    tenant_id: str
    roles: Optional[list] = ["user"]


@router.post("/token", response_model=TokenResponse)
async def login(
    token_request: TokenRequest,
    conn = Depends(get_pg_connection)
):
    """Authenticate user and return JWT token."""
    try:
        # Find user by email
        user = await conn.fetchrow(
            """
            SELECT u.id, u.tenant_id, u.hashed_password, u.is_active, u.roles,
                   t.is_active as tenant_active
            FROM users u
            JOIN tenants t ON u.tenant_id = t.id
            WHERE u.email = $1
            """,
            token_request.email
        )
        
        if not user:
            raise AuthenticationError("Invalid credentials")
        
        if not user['is_active'] or not user['tenant_active']:
            raise AuthenticationError("Account is inactive")
        
        # Verify password
        if not pwd_context.verify(token_request.password, user['hashed_password']):
            raise AuthenticationError("Invalid credentials")
        
        # Create JWT token
        expires_in = settings.jwt_expiration_minutes * 60
        exp = datetime.utcnow() + timedelta(minutes=settings.jwt_expiration_minutes)
        
        payload = {
            "user_id": str(user['id']),
            "tenant_id": user['tenant_id'],
            "roles": user['roles'],
            "exp": exp,
            "iat": datetime.utcnow()
        }
        
        token = jwt.encode(
            payload,
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm
        )
        
        # Log successful authentication
        logger.info(
            "User authenticated successfully",
            user_id=str(user['id']),
            tenant_id=user['tenant_id']
        )
        
        # Update last login
        await conn.execute(
            "UPDATE users SET updated_at = NOW() WHERE id = $1",
            user['id']
        )
        
        return TokenResponse(
            access_token=token,
            expires_in=expires_in,
            user_id=str(user['id']),
            tenant_id=user['tenant_id']
        )
        
    except AuthenticationError:
        raise
    except Exception as e:
        logger.error("Authentication error", exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service error"
        )


@router.post("/register")
async def register_user(
    registration: UserRegistration,
    conn = Depends(get_pg_connection)
):
    """Register a new user (development only)."""
    if not settings.is_development:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration not available in production"
        )
    
    try:
        # Check if user already exists
        existing_user = await conn.fetchrow(
            "SELECT id FROM users WHERE email = $1",
            registration.email
        )
        
        if existing_user:
            raise ValidationError("User with this email already exists")
        
        # Verify tenant exists
        tenant = await conn.fetchrow(
            "SELECT id FROM tenants WHERE id = $1 AND is_active = true",
            registration.tenant_id
        )
        
        if not tenant:
            raise ValidationError("Invalid tenant")
        
        # Hash password
        hashed_password = pwd_context.hash(registration.password)
        
        # Create user
        user_id = await conn.fetchval(
            """
            INSERT INTO users (tenant_id, email, hashed_password, roles)
            VALUES ($1, $2, $3, $4)
            RETURNING id
            """,
            registration.tenant_id,
            registration.email,
            hashed_password,
            registration.roles
        )
        
        logger.info(
            "User registered successfully",
            user_id=str(user_id),
            tenant_id=registration.tenant_id,
            email=registration.email
        )
        
        return {
            "message": "User registered successfully",
            "user_id": str(user_id)
        }
        
    except ValidationError:
        raise
    except Exception as e:
        logger.error("Registration error", exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Registration service error"
        )


@router.post("/refresh")
async def refresh_token(
    current_token: str = Depends(security),
    conn = Depends(get_pg_connection)
):
    """Refresh JWT token."""
    try:
        # Decode current token (even if expired)
        payload = jwt.decode(
            current_token.credentials,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"verify_exp": False}  # Don't verify expiration
        )
        
        # Verify user still exists and is active
        user = await conn.fetchrow(
            """
            SELECT u.id, u.tenant_id, u.is_active, u.roles,
                   t.is_active as tenant_active
            FROM users u
            JOIN tenants t ON u.tenant_id = t.id
            WHERE u.id = $1
            """,
            payload['user_id']
        )
        
        if not user or not user['is_active'] or not user['tenant_active']:
            raise AuthenticationError("User or tenant is inactive")
        
        # Create new token
        expires_in = settings.jwt_expiration_minutes * 60
        exp = datetime.utcnow() + timedelta(minutes=settings.jwt_expiration_minutes)
        
        new_payload = {
            "user_id": str(user['id']),
            "tenant_id": user['tenant_id'],
            "roles": user['roles'],
            "exp": exp,
            "iat": datetime.utcnow()
        }
        
        new_token = jwt.encode(
            new_payload,
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm
        )
        
        return TokenResponse(
            access_token=new_token,
            expires_in=expires_in,
            user_id=str(user['id']),
            tenant_id=user['tenant_id']
        )
        
    except jwt.InvalidTokenError as e:
        raise AuthenticationError(f"Invalid token: {str(e)}")
    except Exception as e:
        logger.error("Token refresh error", exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Token refresh service error"
        )


@router.post("/logout")
async def logout():
    """Logout user (client-side token removal)."""
    return {"message": "Logged out successfully"}


@router.get("/me")
async def get_current_user(conn = Depends(get_pg_connection)):
    """Get current user information."""
    # This would be implemented with proper auth dependency
    return {"message": "Current user endpoint - requires auth dependency"}