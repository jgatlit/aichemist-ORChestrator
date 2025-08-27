"""
FastAPI Gateway for the Hybrid AI Agent Platform.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from src.shared.config import settings
from src.shared.database import init_databases, close_databases
from src.shared.logging import get_logger, RequestContextManager
from src.shared.exceptions import PlatformException
from src.shared.utils import generate_short_id

from .middleware.auth import AuthMiddleware
from .middleware.tenant import TenantMiddleware
from .middleware.rate_limit import RateLimitMiddleware
from .api import auth, documents, search, tools, admin, rag, agents
from .routes import workflows, graph

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    logger.info("Starting FastAPI Gateway...")
    
    # Initialize databases
    await init_databases()
    logger.info("Database connections initialized")
    
    yield
    
    logger.info("Shutting down FastAPI Gateway...")
    await close_databases()
    logger.info("Database connections closed")


# Create FastAPI application
app = FastAPI(
    title="Hybrid AI Agent Platform",
    description="Production-ready AI agent platform with RAG and knowledge graphs",
    version="1.0.0",
    lifespan=lifespan,
)

# Add middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["*"] if settings.is_development else ["localhost", "127.0.0.1"]
)

# Custom middleware
app.add_middleware(RateLimitMiddleware)
app.add_middleware(TenantMiddleware)
app.add_middleware(AuthMiddleware)


@app.middleware("http")
async def logging_middleware(request: Request, call_next):
    """Add request logging and context."""
    request_id = generate_short_id()
    
    # Extract tenant and user from request (set by auth middleware)
    tenant_id = getattr(request.state, 'tenant_id', None)
    user_id = getattr(request.state, 'user_id', None)
    
    with RequestContextManager(request_id, tenant_id, user_id):
        logger.info(
            "Request started",
            method=request.method,
            url=str(request.url),
            client_ip=request.client.host,
            user_agent=request.headers.get("user-agent")
        )
        
        response = await call_next(request)
        
        logger.info(
            "Request completed",
            status_code=response.status_code,
            response_time=getattr(response, 'response_time', 0)
        )
        
        return response


@app.exception_handler(PlatformException)
async def platform_exception_handler(request: Request, exc: PlatformException):
    """Handle platform-specific exceptions."""
    logger.error(
        "Platform exception",
        error_code=exc.error_code,
        message=exc.message,
        details=exc.details
    )
    
    status_codes = {
        "AuthenticationError": 401,
        "AuthorizationError": 403,
        "TenantNotFoundError": 404,
        "TenantQuotaExceededError": 429,
        "ValidationError": 422,
        "RateLimitError": 429,
        "ConfigurationError": 500,
    }
    
    status_code = status_codes.get(exc.error_code, 500)
    
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": exc.error_code,
                "message": exc.message,
                "details": exc.details
            }
        }
    )


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """Handle general exceptions."""
    logger.error("Unhandled exception", exc_info=exc)
    
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "InternalServerError",
                "message": "An internal server error occurred"
            }
        }
    )


# Health check endpoint
@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "version": "1.0.0",
        "environment": settings.environment.value
    }


# API routes
app.include_router(
    auth.router,
    prefix=f"{settings.api_prefix}/auth",
    tags=["Authentication"]
)

app.include_router(
    documents.router,
    prefix=f"{settings.api_prefix}/documents",
    tags=["Documents"]
)

app.include_router(
    search.router,
    prefix=f"{settings.api_prefix}/search",
    tags=["Search & RAG"]
)

app.include_router(
    tools.router,
    prefix=f"{settings.api_prefix}/tools",
    tags=["Tool Execution"]
)

app.include_router(
    admin.router,
    prefix=f"{settings.api_prefix}/admin",
    tags=["Administration"]
)

app.include_router(
    rag.router,
    prefix=f"{settings.api_prefix}/rag",
    tags=["RAG Processing"]
)

app.include_router(
    agents.router,
    prefix=f"{settings.api_prefix}/agents",
    tags=["Agent Orchestration"]
)

app.include_router(
    workflows.router,
    tags=["DramatIQ Workflows"]
)

app.include_router(
    graph.router,
    tags=["Knowledge Graph"]
)


# Root endpoint
@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Hybrid AI Agent Platform API",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health"
    }


if __name__ == "__main__":
    import uvicorn
    
    uvicorn.run(
        "src.gateway.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.is_development,
        log_level=settings.log_level.lower()
    )