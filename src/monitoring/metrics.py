"""
Comprehensive monitoring system with Prometheus metrics integration.

This module provides production-ready monitoring capabilities including
metrics collection, performance tracking, and health monitoring for
all components of the Hybrid AI Agent Platform.
"""
import asyncio
import time
import psutil
import logging
from typing import Dict, Any, List, Optional, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from functools import wraps

import prometheus_client
from prometheus_client import Counter, Histogram, Gauge, Summary, Info, CollectorRegistry
from prometheus_client.openmetrics.exposition import CONTENT_TYPE_LATEST, generate_latest
from starlette.responses import Response
from fastapi import FastAPI, Request
import uvloop

from ..shared.logging import get_logger
from ..shared.config import settings

logger = get_logger(__name__)

# Global Prometheus registry
REGISTRY = CollectorRegistry()

# Core platform metrics
REQUEST_COUNT = Counter(
    'http_requests_total',
    'Total HTTP requests',
    ['method', 'endpoint', 'status', 'tenant_id'],
    registry=REGISTRY
)

REQUEST_DURATION = Histogram(
    'http_request_duration_seconds',
    'HTTP request duration in seconds',
    ['method', 'endpoint', 'tenant_id'],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, float('inf')),
    registry=REGISTRY
)

# RAG and AI metrics
RAG_QUERIES = Counter(
    'rag_queries_total',
    'Total RAG queries processed',
    ['tenant_id', 'query_type', 'status'],
    registry=REGISTRY
)

RAG_QUERY_DURATION = Histogram(
    'rag_query_duration_seconds',
    'RAG query processing duration',
    ['tenant_id', 'query_type'],
    buckets=(0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, float('inf')),
    registry=REGISTRY
)

DOCUMENT_PROCESSING = Counter(
    'documents_processed_total',
    'Total documents processed',
    ['tenant_id', 'document_type', 'status'],
    registry=REGISTRY
)

EMBEDDING_GENERATION = Counter(
    'embeddings_generated_total',
    'Total embeddings generated',
    ['tenant_id', 'model_name', 'status'],
    registry=REGISTRY
)

# Graph metrics
GRAPH_QUERIES = Counter(
    'graph_queries_total',
    'Total graph queries executed',
    ['tenant_id', 'query_type', 'status'],
    registry=REGISTRY
)

GRAPH_ENTITIES = Gauge(
    'graph_entities_count',
    'Number of entities in knowledge graph',
    ['tenant_id'],
    registry=REGISTRY
)

GRAPH_RELATIONSHIPS = Gauge(
    'graph_relationships_count',
    'Number of relationships in knowledge graph',
    ['tenant_id'],
    registry=REGISTRY
)

# Tool execution metrics
TOOL_EXECUTIONS = Counter(
    'tool_executions_total',
    'Total tool executions',
    ['tenant_id', 'tool_name', 'status'],
    registry=REGISTRY
)

TOOL_EXECUTION_DURATION = Histogram(
    'tool_execution_duration_seconds',
    'Tool execution duration',
    ['tenant_id', 'tool_name'],
    buckets=(0.1, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0, 300.0, float('inf')),
    registry=REGISTRY
)

# Workflow metrics
WORKFLOW_EXECUTIONS = Counter(
    'workflow_executions_total',
    'Total workflow executions',
    ['tenant_id', 'workflow_type', 'status'],
    registry=REGISTRY
)

WORKFLOW_STEPS = Histogram(
    'workflow_steps_completed',
    'Number of steps completed in workflows',
    ['tenant_id', 'workflow_type'],
    buckets=(1, 5, 10, 20, 50, 100, float('inf')),
    registry=REGISTRY
)

# Resource usage metrics
CPU_USAGE = Gauge(
    'cpu_usage_percent',
    'Current CPU usage percentage',
    registry=REGISTRY
)

MEMORY_USAGE = Gauge(
    'memory_usage_bytes',
    'Current memory usage in bytes',
    registry=REGISTRY
)

MEMORY_USAGE_PERCENT = Gauge(
    'memory_usage_percent',
    'Current memory usage percentage',
    registry=REGISTRY
)

DISK_USAGE = Gauge(
    'disk_usage_bytes',
    'Current disk usage in bytes',
    ['path'],
    registry=REGISTRY
)

# Database metrics
DB_CONNECTIONS = Gauge(
    'database_connections_active',
    'Active database connections',
    ['database_type'],
    registry=REGISTRY
)

DB_QUERY_DURATION = Histogram(
    'database_query_duration_seconds',
    'Database query duration',
    ['database_type', 'operation'],
    buckets=(0.001, 0.01, 0.1, 0.5, 1.0, 5.0, 10.0, float('inf')),
    registry=REGISTRY
)

# Tenant metrics
TENANT_USAGE = Counter(
    'tenant_resource_usage_total',
    'Tenant resource usage',
    ['tenant_id', 'resource_type'],
    registry=REGISTRY
)

ACTIVE_TENANTS = Gauge(
    'active_tenants_count',
    'Number of active tenants',
    registry=REGISTRY
)

# Queue and background task metrics
QUEUE_SIZE = Gauge(
    'queue_size',
    'Current queue size',
    ['queue_name'],
    registry=REGISTRY
)

BACKGROUND_TASKS = Counter(
    'background_tasks_total',
    'Total background tasks processed',
    ['task_type', 'status'],
    registry=REGISTRY
)

# Error metrics
ERROR_RATE = Counter(
    'errors_total',
    'Total errors by component',
    ['component', 'error_type', 'severity'],
    registry=REGISTRY
)

# API rate limiting metrics
RATE_LIMIT_HITS = Counter(
    'rate_limit_hits_total',
    'Total rate limit hits',
    ['tenant_id', 'limit_type'],
    registry=REGISTRY
)

# External API metrics
EXTERNAL_API_CALLS = Counter(
    'external_api_calls_total',
    'Total external API calls',
    ['service_name', 'endpoint', 'status'],
    registry=REGISTRY
)

EXTERNAL_API_DURATION = Histogram(
    'external_api_duration_seconds',
    'External API call duration',
    ['service_name', 'endpoint'],
    buckets=(0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, float('inf')),
    registry=REGISTRY
)

@dataclass
class MetricsConfig:
    """Configuration for metrics collection."""
    collection_interval: float = 15.0  # seconds
    system_metrics_enabled: bool = True
    tenant_metrics_enabled: bool = True
    detailed_timing: bool = True
    metric_retention: int = 86400  # 24 hours
    
class MetricsCollector:
    """
    Advanced metrics collection system with automatic instrumentation
    and performance monitoring.
    """
    
    def __init__(self, config: MetricsConfig = None):
        self.config = config or MetricsConfig()
        self.collection_task: Optional[asyncio.Task] = None
        self.running = False
        
        # Performance tracking
        self.request_tracking: Dict[str, Dict[str, Any]] = defaultdict(dict)
        self.component_health: Dict[str, bool] = {}
        
        # Historical data for trends
        self.historical_metrics: Dict[str, deque] = defaultdict(lambda: deque(maxlen=1000))
    
    async def start_collection(self):
        """Start background metrics collection."""
        if self.running:
            return
        
        self.running = True
        
        if self.config.system_metrics_enabled:
            self.collection_task = asyncio.create_task(self._collection_loop())
        
        logger.info("Metrics collection started")
    
    async def stop_collection(self):
        """Stop metrics collection."""
        if not self.running:
            return
        
        self.running = False
        
        if self.collection_task:
            self.collection_task.cancel()
            try:
                await self.collection_task
            except asyncio.CancelledError:
                pass
        
        logger.info("Metrics collection stopped")
    
    async def _collection_loop(self):
        """Background loop for collecting system metrics."""
        while self.running:
            try:
                await self._collect_system_metrics()
                await self._collect_application_metrics()
                await asyncio.sleep(self.config.collection_interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in metrics collection loop: {e}")
                await asyncio.sleep(5)
    
    async def _collect_system_metrics(self):
        """Collect system resource metrics."""
        try:
            # CPU usage
            cpu_percent = psutil.cpu_percent(interval=None)
            CPU_USAGE.set(cpu_percent)
            
            # Memory usage
            memory = psutil.virtual_memory()
            MEMORY_USAGE.set(memory.used)
            MEMORY_USAGE_PERCENT.set(memory.percent)
            
            # Disk usage for key paths
            for path in ['/', '/tmp', '/var/log']:
                try:
                    disk = psutil.disk_usage(path)
                    DISK_USAGE.labels(path=path).set(disk.used)
                except (OSError, FileNotFoundError):
                    continue
            
            # Network I/O (if needed)
            # Process-specific metrics could be added here
            
            # Store historical data
            timestamp = time.time()
            self.historical_metrics['cpu'].append((timestamp, cpu_percent))
            self.historical_metrics['memory'].append((timestamp, memory.percent))
            
        except Exception as e:
            logger.warning(f"Failed to collect system metrics: {e}")
    
    async def _collect_application_metrics(self):
        """Collect application-specific metrics."""
        try:
            # Database connection pools
            # This would integrate with actual database connection managers
            # DB_CONNECTIONS.labels(database_type='postgresql').set(pg_pool_size)
            # DB_CONNECTIONS.labels(database_type='neo4j').set(neo4j_connections)
            
            # Queue sizes (if using message queues)
            # QUEUE_SIZE.labels(queue_name='document_processing').set(queue_size)
            
            # Component health checks
            await self._check_component_health()
            
        except Exception as e:
            logger.warning(f"Failed to collect application metrics: {e}")
    
    async def _check_component_health(self):
        """Check health of various platform components."""
        components = {
            'database': self._check_database_health,
            'neo4j': self._check_neo4j_health,
            'embedding_service': self._check_embedding_health,
            'document_processor': self._check_document_processor_health
        }
        
        for component_name, health_check in components.items():
            try:
                is_healthy = await health_check()
                self.component_health[component_name] = is_healthy
            except Exception as e:
                logger.warning(f"Health check failed for {component_name}: {e}")
                self.component_health[component_name] = False
    
    async def _check_database_health(self) -> bool:
        """Check database connectivity."""
        try:
            from ..shared.database import get_async_session
            async with get_async_session() as session:
                await session.execute("SELECT 1")
                return True
        except:
            return False
    
    async def _check_neo4j_health(self) -> bool:
        """Check Neo4j connectivity."""
        try:
            from ..graph.database import get_graph_database
            graph_db = await get_graph_database()
            # Simple health check query
            await graph_db.execute_query("system", "RETURN 1")
            return True
        except:
            return False
    
    async def _check_embedding_health(self) -> bool:
        """Check embedding service health."""
        # This would check the actual embedding service
        return True  # Placeholder
    
    async def _check_document_processor_health(self) -> bool:
        """Check document processing pipeline health."""
        # This would check document processing components
        return True  # Placeholder
    
    def get_component_health(self) -> Dict[str, bool]:
        """Get current component health status."""
        return self.component_health.copy()
    
    def get_performance_summary(self) -> Dict[str, Any]:
        """Get performance summary from historical metrics."""
        summary = {}
        
        for metric_name, values in self.historical_metrics.items():
            if not values:
                continue
            
            recent_values = [v for _, v in values]
            summary[metric_name] = {
                'current': recent_values[-1] if recent_values else 0,
                'average': sum(recent_values) / len(recent_values),
                'min': min(recent_values),
                'max': max(recent_values),
                'samples': len(recent_values)
            }
        
        return summary

def track_request_metrics(func):
    """Decorator to track request metrics automatically."""
    @wraps(func)
    async def wrapper(*args, **kwargs):
        start_time = time.time()
        status = "success"
        
        # Extract request context if available
        request = None
        tenant_id = "unknown"
        
        # Try to find request and tenant context in args/kwargs
        for arg in args:
            if hasattr(arg, 'url'):  # Likely a Request object
                request = arg
                break
        
        if request:
            # Extract tenant from request headers or context
            tenant_id = request.headers.get('X-Tenant-ID', 'unknown')
            method = request.method
            endpoint = str(request.url.path)
        else:
            method = "unknown"
            endpoint = func.__name__
        
        try:
            result = await func(*args, **kwargs)
            return result
        except Exception as e:
            status = "error"
            ERROR_RATE.labels(
                component=func.__module__,
                error_type=type(e).__name__,
                severity="error"
            ).inc()
            raise
        finally:
            duration = time.time() - start_time
            
            REQUEST_COUNT.labels(
                method=method,
                endpoint=endpoint,
                status=status,
                tenant_id=tenant_id
            ).inc()
            
            REQUEST_DURATION.labels(
                method=method,
                endpoint=endpoint,
                tenant_id=tenant_id
            ).observe(duration)
    
    return wrapper

def track_rag_metrics(query_type: str = "semantic"):
    """Decorator to track RAG query metrics."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            start_time = time.time()
            tenant_id = kwargs.get('tenant_id', 'unknown')
            status = "success"
            
            try:
                result = await func(*args, **kwargs)
                return result
            except Exception as e:
                status = "error"
                raise
            finally:
                duration = time.time() - start_time
                
                RAG_QUERIES.labels(
                    tenant_id=tenant_id,
                    query_type=query_type,
                    status=status
                ).inc()
                
                RAG_QUERY_DURATION.labels(
                    tenant_id=tenant_id,
                    query_type=query_type
                ).observe(duration)
        
        return wrapper
    return decorator

def track_tool_metrics(tool_name: str):
    """Decorator to track tool execution metrics."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            start_time = time.time()
            tenant_id = kwargs.get('tenant_id', 'unknown')
            status = "success"
            
            try:
                result = await func(*args, **kwargs)
                return result
            except Exception as e:
                status = "error"
                raise
            finally:
                duration = time.time() - start_time
                
                TOOL_EXECUTIONS.labels(
                    tenant_id=tenant_id,
                    tool_name=tool_name,
                    status=status
                ).inc()
                
                TOOL_EXECUTION_DURATION.labels(
                    tenant_id=tenant_id,
                    tool_name=tool_name
                ).observe(duration)
        
        return wrapper
    return decorator

@asynccontextmanager
async def track_database_query(database_type: str, operation: str):
    """Context manager for tracking database query metrics."""
    start_time = time.time()
    
    try:
        yield
    finally:
        duration = time.time() - start_time
        DB_QUERY_DURATION.labels(
            database_type=database_type,
            operation=operation
        ).observe(duration)

def increment_tenant_usage(tenant_id: str, resource_type: str, amount: int = 1):
    """Increment tenant resource usage counter."""
    TENANT_USAGE.labels(
        tenant_id=tenant_id,
        resource_type=resource_type
    ).inc(amount)

def record_error(component: str, error_type: str, severity: str = "error"):
    """Record an error occurrence."""
    ERROR_RATE.labels(
        component=component,
        error_type=error_type,
        severity=severity
    ).inc()

class FastAPIMetricsMiddleware:
    """FastAPI middleware for automatic request metrics collection."""
    
    def __init__(self, app: FastAPI, metrics_collector: MetricsCollector):
        self.app = app
        self.metrics_collector = metrics_collector
    
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        
        start_time = time.time()
        status_code = 500
        
        # Extract request info
        method = scope["method"]
        path = scope["path"]
        headers = dict(scope.get("headers", []))
        
        # Try to get tenant ID from headers
        tenant_id = headers.get(b"x-tenant-id", b"unknown").decode()
        
        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)
        
        try:
            await self.app(scope, receive, send_wrapper)
            status = "success" if status_code < 400 else "error"
        except Exception as e:
            status = "error"
            record_error("fastapi", type(e).__name__)
            raise
        finally:
            duration = time.time() - start_time
            
            REQUEST_COUNT.labels(
                method=method,
                endpoint=path,
                status=status,
                tenant_id=tenant_id
            ).inc()
            
            REQUEST_DURATION.labels(
                method=method,
                endpoint=path,
                tenant_id=tenant_id
            ).observe(duration)

async def get_metrics_response() -> Response:
    """Generate Prometheus metrics response."""
    metrics_data = generate_latest(REGISTRY)
    return Response(
        metrics_data,
        media_type=CONTENT_TYPE_LATEST
    )

# Global metrics collector instance
_metrics_collector = None

async def get_metrics_collector() -> MetricsCollector:
    """Get global metrics collector instance."""
    global _metrics_collector
    if _metrics_collector is None:
        _metrics_collector = MetricsCollector()
        await _metrics_collector.start_collection()
    return _metrics_collector