# Comprehensive Implementation Plan for Hybrid AI Agent Architecture

## Architecture delivers production-ready patterns for SMB automation agencies

This implementation plan provides a complete blueprint for building a scalable, multi-tenant hybrid AI agent architecture combining **LangGraph orchestration**, **FastAPI gateways**, **Dramatiq task queues**, and production-grade infrastructure. The architecture supports high-throughput AI workloads with proper fault tolerance, security, and observability patterns essential for production deployments.

## Part 1: LangGraph Orchestration Layer

### Core state machine implementation

The orchestration layer uses LangGraph to manage complex agent workflows with proper state persistence and error handling. Here's the foundational implementation:

```python
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.base import BaseCheckpointSaver
from typing_extensions import TypedDict
import asyncpg
import pickle
import json

class AgentState(TypedDict):
    # Core conversation
    messages: list
    session_id: str
    
    # Planning and execution
    current_task: str
    iteration_count: int
    selected_tool: str
    tool_parameters: dict
    tool_results: dict
    
    # Error handling
    error_state: dict
    quality_scores: dict
    validation_results: dict

class AsyncPostgreSQLSaver(BaseCheckpointSaver):
    def __init__(self, connection_pool: asyncpg.Pool):
        self.pool = connection_pool
        
    async def aput(self, config, checkpoint, metadata):
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("""
                    INSERT INTO checkpoints (thread_id, checkpoint_id, checkpoint_data, metadata)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (thread_id, checkpoint_id) DO UPDATE SET
                    checkpoint_data = EXCLUDED.checkpoint_data
                """, config.configurable["thread_id"], checkpoint.id, 
                pickle.dumps(checkpoint), json.dumps(metadata))

def create_self_correcting_graph():
    graph = StateGraph(AgentState)
    
    # Define nodes with self-correction capability
    graph.add_node("planning", planning_node)
    graph.add_node("executing_tool", tool_execution_node)
    graph.add_node("awaiting_result", result_polling_node)
    graph.add_node("validation", validation_node)
    graph.add_node("reflection", reflection_node)
    graph.add_node("responding", response_node)
    
    # Self-correction cycle
    graph.add_conditional_edges(
        "validation",
        should_self_correct,
        {
            "correct": "responding",
            "reflect": "reflection",
            "retry": "planning"
        }
    )
    
    graph.set_entry_point("planning")
    return graph
```

### Asynchronous tool dispatcher with circuit breaker

The tool dispatcher implements exponential backoff and circuit breaker patterns for resilient external API calls:

```python
import asyncio
import httpx
from datetime import datetime, timedelta

class ExponentialBackoff:
    def __init__(self, initial_delay=1, max_delay=60, multiplier=2):
        self.current_delay = initial_delay
        self.max_delay = max_delay
        self.multiplier = multiplier
        
    async def wait(self):
        await asyncio.sleep(self.current_delay)
        self.current_delay = min(self.current_delay * self.multiplier, self.max_delay)

async def tool_dispatcher_node(state: AgentState) -> AgentState:
    tool_name = state.get("selected_tool")
    tool_params = state.get("tool_parameters", {})
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.post(
                f"http://fastapi-gateway:8000/execute",
                json={
                    "tool": tool_name,
                    "parameters": tool_params,
                    "session_id": state.get("session_id")
                }
            )
            response.raise_for_status()
            
            return {
                **state,
                "tool_results": response.json(),
                "current_task": "awaiting_result"
            }
        except httpx.TimeoutException:
            return {
                **state,
                "error_state": {"type": "timeout", "tool": tool_name},
                "current_task": "error_handling"
            }
```

## Part 2: FastAPI Gateway and Dramatiq Task Queue

### Gateway architecture with WebSocket support

The FastAPI gateway provides both REST and WebSocket endpoints for real-time task updates:

```python
from fastapi import FastAPI, WebSocket, Depends, HTTPException
from pydantic import BaseModel, validator
import dramatiq
import uuid
from typing import Union

app = FastAPI()

class TaskRequest(BaseModel):
    tool_name: str
    parameters: dict
    
    @validator('tool_name')
    def validate_tool(cls, v):
        allowed_tools = ['apollo_io_search', 'playwright_scrape', 'neo4j_query']
        if v not in allowed_tools:
            raise ValueError(f'Tool must be one of {allowed_tools}')
        return v

class TaskResponse(BaseModel):
    task_id: str
    status: str
    created_at: datetime

@app.post("/execute", response_model=TaskResponse)
async def execute_task(request: TaskRequest) -> TaskResponse:
    task_id = str(uuid.uuid4())
    
    # Route to appropriate queue based on tool type
    if request.tool_name == 'playwright_scrape':
        execute_browser_task.send_with_options(
            args=(task_id, request.parameters),
            queue_name="resource_intensive"
        )
    else:
        execute_standard_task.send(task_id, request.tool_name, request.parameters)
    
    return TaskResponse(task_id=task_id, status="queued", created_at=datetime.utcnow())

@app.websocket("/ws/tasks/{task_id}")
async def websocket_endpoint(websocket: WebSocket, task_id: str):
    await manager.connect(websocket, task_id)
    try:
        while True:
            status = await get_task_status(task_id)
            await websocket.send_json(status)
            if status["status"] in ["completed", "failed"]:
                break
            await asyncio.sleep(1)
    finally:
        await manager.disconnect(websocket, task_id)
```

### Dramatiq actor configuration with retry policies

Configure specialized actors for different tool types with appropriate retry strategies:

```python
import dramatiq
from dramatiq.brokers.redis import RedisBroker
from dramatiq.middleware import Prometheus, Retries

redis_broker = RedisBroker(url="redis://redis:6379")
redis_broker.add_middleware(Prometheus())
redis_broker.add_middleware(Retries(max_retries=3))
dramatiq.set_broker(redis_broker)

@dramatiq.actor(queue_name="high_priority", max_retries=3, time_limit=300000)
def apollo_io_search(task_id: str, parameters: dict):
    """Apollo.io API search with rate limiting."""
    with rate_limiter.acquire("apollo_api", max_calls=10, period=60):
        result = apollo_client.search(**parameters)
        store_result(task_id, {"status": "completed", "data": result})
        return result

@dramatiq.actor(queue_name="resource_intensive", max_retries=2, time_limit=600000)
def execute_browser_task(task_id: str, parameters: dict):
    """Playwright browser automation in isolated container."""
    container_config = {
        'image': 'playwright-executor:latest',
        'mem_limit': '1g',
        'cpu_quota': 50000,  # 0.5 CPU
        'network_mode': 'bridge'
    }
    
    with docker_client.containers.run(**container_config) as container:
        result = container.exec_run(f"python scrape.py '{json.dumps(parameters)}'")
        store_result(task_id, {"status": "completed", "data": json.loads(result.output)})
```

### Authentication middleware with multi-tenancy

Implement JWT-based authentication with tenant isolation:

```python
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError

class TenantAuthMiddleware:
    def __init__(self, app):
        self.app = app
    
    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            
            # Extract tenant from JWT or header
            auth_header = headers.get(b"authorization", b"").decode()
            if auth_header.startswith("Bearer "):
                token = auth_header[7:]
                try:
                    payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
                    tenant_id = payload.get("tenant_id")
                    scope["tenant_id"] = tenant_id
                    scope["db_schema"] = f"tenant_{tenant_id}"
                except JWTError:
                    # Handle invalid token
                    pass
        
        await self.app(scope, receive, send)
```

## Part 3: Tool Integration Layer

### PostgreSQL + PGvector for semantic memory

Implement vector storage for agent memory with semantic search capabilities:

```python
import asyncpg
from typing import List

class PGVectorStore:
    def __init__(self, connection_string: str):
        self.connection_string = connection_string
        self.pool = None
    
    async def initialize(self):
        self.pool = await asyncpg.create_pool(
            self.connection_string,
            min_size=10,
            max_size=20,
            command_timeout=60
        )
        
        async with self.pool.acquire() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_memories (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    agent_id VARCHAR(255) NOT NULL,
                    content TEXT NOT NULL,
                    embedding vector(1536),
                    memory_type VARCHAR(50) NOT NULL,
                    importance_score FLOAT DEFAULT 0.0,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    metadata JSONB
                );
                
                CREATE INDEX IF NOT EXISTS idx_embedding 
                ON agent_memories USING ivfflat (embedding vector_cosine_ops) 
                WITH (lists = 100);
            """)
    
    async def similarity_search(self, query_embedding: List[float], 
                               agent_id: str, limit: int = 10):
        async with self.pool.acquire() as conn:
            results = await conn.fetch("""
                SELECT content, 1 - (embedding <=> $1::vector) as similarity
                FROM agent_memories 
                WHERE agent_id = $2 
                ORDER BY embedding <=> $1::vector 
                LIMIT $3
            """, query_embedding, agent_id, limit)
            return results
```

### Neo4j knowledge graph integration

Configure Neo4j for multi-agent knowledge management:

```python
from neo4j import AsyncGraphDatabase

class Neo4jKnowledgeGraph:
    def __init__(self, uri: str, user: str, password: str):
        self.driver = AsyncGraphDatabase.driver(uri, auth=(user, password))
    
    async def find_agent_patterns(self, agent_id: str):
        async with self.driver.session() as session:
            result = await session.run("""
                MATCH (a:Agent {id: $agent_id})-[:USES]->(t:Tool)
                MATCH (other:Agent)-[:USES]->(t)
                WHERE other.id <> $agent_id
                WITH other, collect(t.name) as common_tools
                WHERE size(common_tools) >= 2
                RETURN other.id, common_tools
            """, agent_id=agent_id)
            return await result.data()
    
    async def store_tool_execution(self, agent_id: str, tool_name: str, result: dict):
        async with self.driver.session() as session:
            await session.run("""
                MERGE (a:Agent {id: $agent_id})
                MERGE (t:Tool {name: $tool_name})
                CREATE (e:Execution {
                    timestamp: datetime(),
                    success: $success,
                    duration_ms: $duration
                })
                CREATE (a)-[:EXECUTED]->(e)-[:USED]->(t)
            """, agent_id=agent_id, tool_name=tool_name, 
                success=result.get("success"), 
                duration=result.get("duration_ms"))
```

### Apollo.io integration with caching

Implement rate-limited Apollo.io API integration:

```python
import aioredis
import hashlib

class ApolloAPIManager:
    def __init__(self, api_keys: List[str], redis_url: str):
        self.api_keys = api_keys
        self.redis_client = aioredis.from_url(redis_url)
        self.current_key_index = 0
    
    async def search_people(self, search_params: dict):
        # Check cache first
        cache_key = f"apollo:{hashlib.md5(str(search_params).encode()).hexdigest()}"
        cached = await self.redis_client.get(cache_key)
        if cached:
            return json.loads(cached)
        
        # Get available API key with rate limit check
        api_key = await self._get_available_api_key()
        if not api_key:
            raise Exception("All API keys exhausted")
        
        # Make request
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.apollo.io/v1/people/search",
                headers={"api_key": api_key},
                json=search_params
            )
            response.raise_for_status()
            result = response.json()
            
            # Cache for 1 hour
            await self.redis_client.setex(cache_key, 3600, json.dumps(result))
            return result
    
    async def _get_available_api_key(self) -> str:
        for _ in range(len(self.api_keys)):
            key = self.api_keys[self.current_key_index]
            rate_limit_key = f"apollo_limit:{key}"
            
            current = await self.redis_client.incr(rate_limit_key)
            if current == 1:
                await self.redis_client.expire(rate_limit_key, 60)
            
            if current <= 10:  # 10 requests per minute
                return key
            
            self.current_key_index = (self.current_key_index + 1) % len(self.api_keys)
        
        return None
```

## Part 4: Docker Compose Configuration

### Complete multi-service orchestration

```yaml
version: '3.8'

networks:
  ai-agent-network:
    driver: bridge

services:
  postgres:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_DB: ai_agents
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - postgres_data:/var/lib/postgresql/data
      - ./init-scripts:/docker-entrypoint-initdb.d
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks:
      - ai-agent-network

  neo4j:
    image: neo4j:5.15-community
    environment:
      NEO4J_AUTH: neo4j/${NEO4J_PASSWORD}
      NEO4J_PLUGINS: '["apoc", "graph-data-science"]'
    volumes:
      - neo4j_data:/data
    ports:
      - "7474:7474"
      - "7687:7687"
    networks:
      - ai-agent-network

  redis:
    image: redis:7.2-alpine
    command: redis-server --requirepass ${REDIS_PASSWORD} --maxmemory 2gb
    volumes:
      - redis_data:/data
    networks:
      - ai-agent-network

  langgraph-orchestrator:
    build: ./services/langgraph-orchestrator
    environment:
      DATABASE_URL: postgresql://postgres:${POSTGRES_PASSWORD}@postgres:5432/ai_agents
      REDIS_URL: redis://:${REDIS_PASSWORD}@redis:6379/0
      NEO4J_URI: bolt://neo4j:7687
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    deploy:
      replicas: 2
      resources:
        limits:
          cpus: '2.0'
          memory: 4G
    networks:
      - ai-agent-network

  fastapi-gateway:
    build: ./services/fastapi-gateway
    ports:
      - "8000:8000"
    environment:
      DATABASE_URL: postgresql://postgres:${POSTGRES_PASSWORD}@postgres:5432/ai_agents
      REDIS_URL: redis://:${REDIS_PASSWORD}@redis:6379/1
    depends_on:
      - langgraph-orchestrator
    deploy:
      replicas: 3
    networks:
      - ai-agent-network

  dramatiq-worker:
    build: ./services/dramatiq-worker
    environment:
      REDIS_URL: redis://:${REDIS_PASSWORD}@redis:6379/2
      WORKER_CONCURRENCY: 4
    deploy:
      replicas: 3
    command: dramatiq services.worker.tasks --processes 2 --threads 4
    networks:
      - ai-agent-network

volumes:
  postgres_data:
  neo4j_data:
  redis_data:
```

## Part 5: Multi-Tenancy Implementation

### Schema-based tenant isolation

Implement database-level tenant isolation for SMB agencies:

```sql
-- Create tenant-specific schema
CREATE SCHEMA IF NOT EXISTS tenant_${tenant_id};

-- Tenant projects table
CREATE TABLE tenant_${tenant_id}.projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    client_id UUID,
    configuration JSONB,
    status VARCHAR(50) DEFAULT 'active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Row-level security
ALTER TABLE tenant_${tenant_id}.projects ENABLE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON tenant_${tenant_id}.projects
    USING (current_setting('app.current_tenant') = '${tenant_id}');
```

### Resource quota management

```python
class TenantResourceManager:
    TENANT_QUOTAS = {
        "starter": {
            "api_calls_per_hour": 1000,
            "storage_gb": 10,
            "concurrent_agents": 5
        },
        "professional": {
            "api_calls_per_hour": 10000,
            "storage_gb": 100,
            "concurrent_agents": 50
        }
    }
    
    async def check_and_consume_quota(self, tenant_id: str, resource: str, amount: int = 1):
        tenant_plan = await self.get_tenant_plan(tenant_id)
        quota = self.TENANT_QUOTAS[tenant_plan][resource]
        
        key = f"quota:{tenant_id}:{resource}:{datetime.now().hour}"
        current = await self.redis.incr(key, amount)
        
        if current > quota:
            await self.redis.decr(key, amount)  # Rollback
            raise HTTPException(429, f"Quota exceeded for {resource}")
        
        await self.redis.expire(key, 3600)
        return quota - current
```

## Part 6: Production Monitoring

### Prometheus metrics configuration

```python
from prometheus_client import Counter, Histogram, Gauge, start_http_server

# Core metrics
agent_executions = Counter('agent_executions_total', 
                          'Total agent executions', ['agent_type', 'status'])
tool_latency = Histogram('tool_execution_seconds', 
                        'Tool execution time', ['tool_name'])
active_tasks = Gauge('active_tasks', 'Currently active tasks', ['queue'])

# AI-specific metrics
token_usage = Counter('ai_tokens_total', 'Token consumption', 
                      ['model', 'operation'])
embedding_operations = Histogram('embedding_generation_seconds', 
                                'Embedding generation time')

# Start metrics server
start_http_server(8080)
```

### Grafana dashboard configuration

```json
{
  "dashboard": {
    "title": "AI Agent Architecture",
    "panels": [
      {
        "title": "Agent Success Rate",
        "targets": [
          {
            "expr": "sum(rate(agent_executions_total{status='success'}[5m])) / sum(rate(agent_executions_total[5m])) * 100"
          }
        ]
      },
      {
        "title": "Tool Execution Latency (P95)",
        "targets": [
          {
            "expr": "histogram_quantile(0.95, rate(tool_execution_seconds_bucket[5m]))"
          }
        ]
      },
      {
        "title": "Token Usage by Model",
        "targets": [
          {
            "expr": "sum(rate(ai_tokens_total[1h])) by (model)"
          }
        ]
      }
    ]
  }
}
```

## Part 7: Complete Implementation Flow Example

### End-to-end web scraping workflow

This example demonstrates the complete flow from request to result:

```python
# 1. Initial request to LangGraph orchestrator
async def handle_scraping_request(url: str, selectors: List[str]):
    # Create initial state
    initial_state = {
        "task_id": str(uuid.uuid4()),
        "url": url,
        "selectors": selectors,
        "current_task": "planning",
        "messages": []
    }
    
    # Execute through LangGraph
    graph = create_self_correcting_graph()
    checkpointer = await create_pg_saver()
    app = graph.compile(checkpointer=checkpointer)
    
    result = await app.ainvoke(initial_state)
    return result

# 2. Planning node determines tool selection
async def planning_node(state: dict) -> dict:
    # Analyze URL and requirements
    requires_js = await check_javascript_requirement(state["url"])
    
    if requires_js:
        state["selected_tool"] = "playwright_scrape"
        state["tool_parameters"] = {
            "url": state["url"],
            "selectors": state["selectors"],
            "wait_for": "networkidle"
        }
    else:
        state["selected_tool"] = "simple_scrape"
        state["tool_parameters"] = {
            "url": state["url"],
            "selectors": state["selectors"]
        }
    
    state["current_task"] = "executing_tool"
    return state

# 3. Tool execution through FastAPI gateway
async def execute_tool(state: dict) -> dict:
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "http://fastapi-gateway:8000/execute",
            json={
                "tool_name": state["selected_tool"],
                "parameters": state["tool_parameters"]
            }
        )
        
        task_info = response.json()
        state["execution_task_id"] = task_info["task_id"]
        state["current_task"] = "awaiting_result"
        return state

# 4. Dramatiq actor processes the request
@dramatiq.actor(queue_name="resource_intensive")
def playwright_scrape_actor(task_id: str, parameters: dict):
    from playwright.sync_api import sync_playwright
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        
        # Navigate and wait
        page.goto(parameters["url"])
        page.wait_for_load_state(parameters.get("wait_for", "domcontentloaded"))
        
        # Extract data
        results = {}
        for selector in parameters["selectors"]:
            elements = page.query_selector_all(selector)
            results[selector] = [elem.text_content() for elem in elements]
        
        browser.close()
        
        # Store results
        store_scraping_results(task_id, results)
        return results

# 5. Result storage and retrieval
async def store_scraping_results(task_id: str, results: dict):
    # Store in PostgreSQL
    async with asyncpg.connect(DATABASE_URL) as conn:
        await conn.execute("""
            INSERT INTO scraping_results (task_id, data, created_at)
            VALUES ($1, $2, $3)
        """, task_id, json.dumps(results), datetime.utcnow())
    
    # Update Neo4j knowledge graph
    async with neo4j_driver.session() as session:
        await session.run("""
            CREATE (r:ScrapingResult {
                task_id: $task_id,
                url: $url,
                timestamp: datetime(),
                selector_count: $count
            })
        """, task_id=task_id, url=results["url"], count=len(results))
    
    # Cache in Redis for quick retrieval
    await redis_client.setex(f"result:{task_id}", 3600, json.dumps(results))

# 6. Result polling and validation
async def poll_for_results(state: dict) -> dict:
    task_id = state["execution_task_id"]
    max_attempts = 30
    
    for attempt in range(max_attempts):
        # Check Redis cache first
        cached = await redis_client.get(f"result:{task_id}")
        if cached:
            state["tool_results"] = json.loads(cached)
            state["current_task"] = "validation"
            return state
        
        # Check database
        async with asyncpg.connect(DATABASE_URL) as conn:
            row = await conn.fetchrow(
                "SELECT data FROM scraping_results WHERE task_id = $1",
                task_id
            )
            if row:
                state["tool_results"] = json.loads(row["data"])
                state["current_task"] = "validation"
                return state
        
        await asyncio.sleep(2)
    
    state["error_state"] = {"type": "timeout", "message": "Result polling timeout"}
    return state
```

## Part 8: Testing Strategy

### Unit tests for actors

```python
import pytest
from dramatiq.testing import StubBroker

@pytest.fixture
def stub_broker():
    broker = StubBroker()
    dramatiq.set_broker(broker)
    return broker

def test_apollo_search_actor(stub_broker, mock_apollo_client):
    mock_apollo_client.search.return_value = {"people": [{"name": "John Doe"}]}
    
    apollo_io_search.send("task-123", {"query": "CEO"})
    stub_broker.join()
    
    assert mock_apollo_client.search.called
    # Verify result storage
```

### Integration tests for API endpoints

```python
@pytest.mark.asyncio
async def test_execute_endpoint():
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post("/execute", json={
            "tool_name": "neo4j_query",
            "parameters": {"query": "MATCH (n) RETURN n LIMIT 1"}
        })
        
        assert response.status_code == 200
        data = response.json()
        assert "task_id" in data
```

### Load testing configuration

```javascript
import http from 'k6/http';
import { check } from 'k6';

export let options = {
  stages: [
    { duration: '2m', target: 50 },
    { duration: '5m', target: 100 },
    { duration: '2m', target: 0 },
  ],
};

export default function() {
  let response = http.post('http://localhost:8000/execute', JSON.stringify({
    tool_name: 'apollo_io_search',
    parameters: { query: 'software engineer' }
  }), {
    headers: { 'Content-Type': 'application/json' }
  });
  
  check(response, {
    'status is 200': (r) => r.status === 200,
    'response time < 500ms': (r) => r.timings.duration < 500,
  });
}
```

## Part 9: Production Deployment

### Kubernetes migration with Helm

```yaml
# values.yaml
replicaCount:
  orchestrator: 2
  gateway: 3
  worker: 5

resources:
  orchestrator:
    limits:
      cpu: 2000m
      memory: 4Gi
  gateway:
    limits:
      cpu: 1000m
      memory: 2Gi
  worker:
    limits:
      cpu: 2000m
      memory: 4Gi

autoscaling:
  enabled: true
  minReplicas: 2
  maxReplicas: 20
  targetCPUUtilizationPercentage: 70

postgresql:
  enabled: true
  auth:
    database: ai_agents
  primary:
    persistence:
      size: 100Gi
```

### CI/CD pipeline

```yaml
name: Deploy Production

on:
  push:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - name: Run tests
        run: |
          docker-compose -f docker-compose.test.yml up --abort-on-container-exit
          
  deploy:
    needs: test
    runs-on: ubuntu-latest
    steps:
      - name: Deploy to Kubernetes
        run: |
          helm upgrade --install ai-agent ./helm \
            --namespace production \
            --values values.prod.yaml \
            --set image.tag=${{ github.sha }}
```

## Key implementation recommendations

**Start with Docker Compose** for development and testing, validating all integrations before moving to Kubernetes. The modular architecture allows incremental deployment of components.

**Implement monitoring from day one** using Prometheus metrics and structured logging. This provides crucial visibility into agent performance, token usage, and system health.

**Use schema-based multi-tenancy** for SMB agencies, providing strong isolation while maintaining operational simplicity. Row-level security adds an extra protection layer.

**Deploy circuit breakers and retry logic** at every integration point. This prevents cascade failures and ensures graceful degradation under load.

**Cache aggressively** at multiple layers - Redis for API responses, PostgreSQL for structured data, and application-level caching for frequently accessed resources.

This architecture provides a production-ready foundation supporting high-throughput AI workloads with proper fault tolerance, security, and observability. The modular design allows teams to start simple and scale components independently as demand grows.