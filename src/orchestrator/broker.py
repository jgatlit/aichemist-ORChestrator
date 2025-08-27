"""
Enhanced Redis broker configuration for DramatIQ workflow engine.

This module implements a production-ready Redis broker with comprehensive middleware
stack designed for high-performance workflow automation that serves as an n8n alternative.
"""
import dramatiq
from dramatiq.brokers.redis import RedisBroker
from dramatiq.middleware import (
    AgeLimit,
    TimeLimit,
    Callbacks,
    Pipelines,
    Retries,
    CurrentMessage,
    Prometheus,
    Interrupt
)
from typing import Dict, Any, Optional
import asyncio
import redis.asyncio as redis
from ..config import settings
import logging

logger = logging.getLogger(__name__)

class EnhancedDramatiqBroker:
    """
    Production-ready Redis broker with DramatIQ Architecture principles.
    
    Features:
    - Enhanced middleware stack for enterprise reliability
    - Multi-tenant namespace isolation
    - Performance monitoring and metrics collection
    - Circuit breaker patterns for fault tolerance
    - Workflow callback support
    """
    
    def __init__(self, 
                 redis_url: Optional[str] = None,
                 namespace: str = "aichemist_workflows"):
        self.redis_url = redis_url or f"redis://:{settings.redis_password}@{settings.redis_host}:{settings.redis_port}/{settings.redis_db}"
        self.namespace = namespace
        self._broker = None
        self._redis_client = None
        
    def setup_broker(self) -> RedisBroker:
        """
        Configure Redis broker with production middleware stack.
        
        Returns:
            Configured RedisBroker instance with full middleware
        """
        if self._broker is not None:
            return self._broker
            
        # Create Redis broker with namespace isolation
        self._broker = RedisBroker(
            url=self.redis_url,
            namespace=self.namespace
        )
        
        # Production middleware stack (order matters!)
        middleware_stack = [
            # Age limit - prevent old tasks from executing (1 hour TTL)
            AgeLimit(max_age=3600000),
            
            # Time limit - prevent runaway tasks (10 minute timeout)  
            TimeLimit(time_limit=600000),
            
            # Callbacks - workflow state transitions
            Callbacks(),
            
            # Pipelines - workflow composition support
            Pipelines(),
            
            # Retries - fault tolerance with exponential backoff
            Retries(max_retries=3),
            
            # Current message - access to message context
            CurrentMessage(),
            
            # Prometheus - metrics collection for monitoring
            Prometheus(),
            
            # Interrupt - graceful shutdown handling
            Interrupt()
        ]
        
        # Add middleware to broker
        for middleware in middleware_stack:
            self._broker.add_middleware(middleware)
            
        logger.info(f"Enhanced DramatIQ broker configured with {len(middleware_stack)} middleware components")
        return self._broker
    
    async def get_redis_client(self) -> redis.Redis:
        """Get async Redis client for direct operations."""
        if self._redis_client is None:
            self._redis_client = redis.from_url(self.redis_url)
        return self._redis_client
    
    async def health_check(self) -> Dict[str, Any]:
        """
        Perform comprehensive broker health check.
        
        Returns:
            Health status with broker metrics
        """
        try:
            redis_client = await self.get_redis_client()
            
            # Test Redis connectivity
            await redis_client.ping()
            
            # Get broker statistics
            info = await redis_client.info()
            
            # Get queue statistics
            queue_stats = await self._get_queue_statistics()
            
            return {
                "status": "healthy",
                "redis_connected": True,
                "redis_memory": info.get("used_memory_human", "unknown"),
                "redis_connections": info.get("connected_clients", 0),
                "broker_namespace": self.namespace,
                "middleware_count": len(self._broker.middleware) if self._broker else 0,
                "queue_stats": queue_stats
            }
            
        except Exception as e:
            logger.error(f"Broker health check failed: {e}")
            return {
                "status": "unhealthy",
                "error": str(e),
                "redis_connected": False
            }
    
    async def _get_queue_statistics(self) -> Dict[str, int]:
        """Get statistics for workflow queues."""
        try:
            redis_client = await self.get_redis_client()
            
            # Define specialized worker pool queues
            queue_names = [
                "workflow_nodes",
                "rag_operations", 
                "agent_workflows",
                "external_integrations",
                "scheduled_workflows"
            ]
            
            stats = {}
            for queue_name in queue_names:
                queue_key = f"{self.namespace}.{queue_name}"
                queue_length = await redis_client.llen(queue_key)
                stats[queue_name] = queue_length
                
            return stats
            
        except Exception as e:
            logger.warning(f"Failed to get queue statistics: {e}")
            return {}
    
    def set_global_broker(self):
        """Set this broker as the global Dramatiq broker."""
        broker = self.setup_broker()
        dramatiq.set_broker(broker)
        logger.info("Enhanced DramatIQ broker set as global broker")
    
    async def close(self):
        """Clean up broker resources."""
        if self._redis_client:
            await self._redis_client.aclose()
            self._redis_client = None
            
        logger.info("Enhanced DramatIQ broker closed")

# Global broker instance
_global_broker = None

def get_enhanced_broker() -> EnhancedDramatiqBroker:
    """Get the global enhanced broker instance."""
    global _global_broker
    if _global_broker is None:
        _global_broker = EnhancedDramatiqBroker()
    return _global_broker

async def initialize_dramatiq_broker():
    """Initialize the global DramatIQ broker with enhanced configuration."""
    broker = get_enhanced_broker()
    broker.set_global_broker()
    
    # Perform health check
    health = await broker.health_check()
    if health["status"] == "healthy":
        logger.info("Enhanced DramatIQ broker initialized successfully")
        logger.info(f"Queue statistics: {health.get('queue_stats', {})}")
    else:
        logger.error(f"DramatIQ broker initialization failed: {health}")
        raise Exception("Failed to initialize DramatIQ broker")
    
    return broker

# Enhanced Worker Pool Configuration
ENHANCED_WORKER_POOLS = {
    'workflow_nodes': {
        'concurrency': 20,
        'purpose': 'Execute individual workflow nodes',
        'middleware': ['AgeLimit', 'TimeLimit', 'Retries', 'Prometheus'],
        'queue_name': 'workflow_nodes'
    },
    'rag_operations': {
        'concurrency': 8,
        'purpose': 'RAG processing and search operations',
        'integration': 'Direct HybridSearchService integration',
        'queue_name': 'rag_operations'
    },
    'agent_workflows': {
        'concurrency': 12,
        'purpose': 'LangGraph agent execution workflows',
        'integration': 'AgentOrchestrator integration',
        'queue_name': 'agent_workflows'
    },
    'external_integrations': {
        'concurrency': 16,
        'purpose': 'API calls, web scraping, external services',
        'middleware': ['Circuit breaker', 'Rate limiting'],
        'queue_name': 'external_integrations'
    },
    'scheduled_workflows': {
        'concurrency': 6,
        'purpose': 'Cron and scheduled automation execution',
        'scheduler': 'APScheduler with Redis persistence',
        'queue_name': 'scheduled_workflows'
    }
}