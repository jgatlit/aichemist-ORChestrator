"""
Structured logging configuration for the Hybrid AI Agent Platform.
"""
import sys
import logging
from typing import Any, Dict, Optional
from contextvars import ContextVar

import structlog
from structlog.stdlib import LoggerFactory

from .config import settings

# Context variables for request tracking
request_id_ctx: ContextVar[Optional[str]] = ContextVar('request_id', default=None)
tenant_id_ctx: ContextVar[Optional[str]] = ContextVar('tenant_id', default=None)
user_id_ctx: ContextVar[Optional[str]] = ContextVar('user_id', default=None)


def add_context_processor(logger, method_name, event_dict) -> Dict[str, Any]:
    """Add context variables to log entries."""
    # Add request context
    if request_id := request_id_ctx.get():
        event_dict['request_id'] = request_id
    
    if tenant_id := tenant_id_ctx.get():
        event_dict['tenant_id'] = tenant_id
    
    if user_id := user_id_ctx.get():
        event_dict['user_id'] = user_id
    
    return event_dict


def configure_logging():
    """Configure structured logging for the application."""
    
    # Configure structlog processors
    processors = [
        structlog.contextvars.merge_contextvars,
        add_context_processor,
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
    ]
    
    # Add appropriate formatter based on environment
    if settings.is_development:
        # Pretty console output for development
        processors.append(structlog.dev.ConsoleRenderer())
    else:
        # JSON output for production
        processors.append(structlog.processors.JSONRenderer())
    
    # Configure structlog
    structlog.configure(
        processors=processors,
        logger_factory=LoggerFactory(),
        cache_logger_on_first_use=True,
    )
    
    # Configure standard library logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, settings.log_level.upper()),
    )
    
    # Reduce noise from external libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("asyncpg").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.WARNING)
    logging.getLogger("dramatiq").setLevel(logging.INFO)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Get a configured logger instance."""
    return structlog.get_logger(name)


class RequestContextManager:
    """Context manager for request-scoped logging context."""
    
    def __init__(self, request_id: str, tenant_id: Optional[str] = None, user_id: Optional[str] = None):
        self.request_id = request_id
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.tokens = []
    
    def __enter__(self):
        self.tokens.append(request_id_ctx.set(self.request_id))
        if self.tenant_id:
            self.tokens.append(tenant_id_ctx.set(self.tenant_id))
        if self.user_id:
            self.tokens.append(user_id_ctx.set(self.user_id))
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        for token in reversed(self.tokens):
            token.var.set(token.old_value)


def set_tenant_context(tenant_id: str):
    """Set tenant context for current request."""
    tenant_id_ctx.set(tenant_id)


def set_user_context(user_id: str):
    """Set user context for current request."""
    user_id_ctx.set(user_id)


def get_current_tenant_id() -> Optional[str]:
    """Get current tenant ID from context."""
    return tenant_id_ctx.get()


def get_current_user_id() -> Optional[str]:
    """Get current user ID from context."""
    return user_id_ctx.get()


# Initialize logging configuration
configure_logging()