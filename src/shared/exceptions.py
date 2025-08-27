"""
Custom exceptions for the Hybrid AI Agent Platform.
"""
from typing import Optional, Dict, Any


class PlatformException(Exception):
    """Base exception for all platform-related errors."""
    
    def __init__(
        self, 
        message: str, 
        error_code: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None
    ):
        self.message = message
        self.error_code = error_code or self.__class__.__name__
        self.details = details or {}
        super().__init__(message)


class ConfigurationError(PlatformException):
    """Raised when there's a configuration error."""
    pass


class DatabaseError(PlatformException):
    """Raised when there's a database-related error."""
    pass


class TenantError(PlatformException):
    """Raised when there's a tenant-related error."""
    pass


class TenantNotFoundError(TenantError):
    """Raised when a tenant is not found."""
    pass


class TenantQuotaExceededError(TenantError):
    """Raised when a tenant exceeds their quota."""
    
    def __init__(self, tenant_id: str, resource: str, limit: int, current: int):
        message = f"Tenant {tenant_id} exceeded quota for {resource}: {current}/{limit}"
        details = {
            "tenant_id": tenant_id,
            "resource": resource,
            "limit": limit,
            "current": current
        }
        super().__init__(message, details=details)


class AuthenticationError(PlatformException):
    """Raised when authentication fails."""
    pass


class AuthorizationError(PlatformException):
    """Raised when authorization fails."""
    pass


class ValidationError(PlatformException):
    """Raised when input validation fails."""
    pass


class ProcessingError(PlatformException):
    """Raised when document or content processing fails."""
    pass


class EmbeddingError(ProcessingError):
    """Raised when embedding generation fails."""
    pass


class VectorStoreError(PlatformException):
    """Raised when vector store operations fail."""
    pass


class KnowledgeGraphError(PlatformException):
    """Raised when knowledge graph operations fail."""
    pass


class ToolExecutionError(PlatformException):
    """Raised when external tool execution fails."""
    pass


class RateLimitError(PlatformException):
    """Raised when rate limits are exceeded."""
    
    def __init__(self, resource: str, limit: int, window: str, retry_after: Optional[int] = None):
        message = f"Rate limit exceeded for {resource}: {limit}/{window}"
        details = {
            "resource": resource,
            "limit": limit,
            "window": window,
            "retry_after": retry_after
        }
        super().__init__(message, details=details)


class ExternalServiceError(PlatformException):
    """Raised when external service calls fail."""
    pass


class CircuitBreakerError(PlatformException):
    """Raised when circuit breaker is open."""
    pass


class TaskTimeoutError(PlatformException):
    """Raised when task execution times out."""
    pass


class AgentExecutionError(PlatformException):
    """Raised when agent execution fails."""
    pass