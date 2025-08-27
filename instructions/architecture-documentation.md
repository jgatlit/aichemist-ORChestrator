# System Architecture Documentation
## Hybrid AI Agent Platform

**Version:** 1.0.0  
**Last Updated:** 2025-01-27  
**Architecture Team:** Platform Engineering

---

## 1. Architecture Overview

### 1.1 System Design Principles

The Hybrid AI Agent Platform follows a **microservices architecture** with clear separation of concerns:

1. **Orchestration Layer** (LangGraph): Manages agent state and decision-making
2. **API Gateway** (FastAPI): Provides unified interface and request routing
3. **Execution Layer** (Dramatiq): Handles distributed task processing
4. **Storage Layer** (PostgreSQL/Neo4j): Manages structured and graph data
5. **Cache Layer** (Redis): Provides high-speed data access and message queuing

### 1.2 High-Level Architecture Diagram

```mermaid
graph TB
    subgraph "Client Layer"
        WEB[Web Application]
        API_CLIENT[API Clients]
        SDK[Python/JS SDKs]
    end
    
    subgraph "API Gateway Layer"
        LB[Load Balancer]
        GATEWAY[FastAPI Gateway]
        AUTH[Auth Middleware]
        RATE[Rate Limiter]
    end
    
    subgraph "Orchestration Layer"
        LANG[LangGraph Orchestrator]
        STATE[State Manager]
        WORKFLOW[Workflow Engine]
    end
    
    subgraph "Execution Layer"
        QUEUE[Redis Queue]
        WORKERS[Dramatiq Workers]
        TOOLS[External Tools]
    end
    
    subgraph "Data Layer"
        PG[(PostgreSQL + PGVector)]
        NEO[(Neo4j Graph)]
        REDIS[(Redis Cache)]
    end
    
    subgraph "External Services"
        LLM[LLM APIs]
        APOLLO[Apollo.io]
        WEB_SCRAPER[Web Scrapers]
    end
    
    WEB --> LB
    API_CLIENT --> LB
    SDK --> LB
    
    LB --> GATEWAY
    GATEWAY --> AUTH
    AUTH --> RATE
    RATE --> LANG
    
    LANG --> STATE
    STATE --> WORKFLOW
    WORKFLOW --> QUEUE
    
    QUEUE --> WORKERS
    WORKERS --> TOOLS
    TOOLS --> LLM
    TOOLS --> APOLLO
    TOOLS --> WEB_SCRAPER
    
    LANG --> PG
    LANG --> NEO
    LANG --> REDIS
    WORKERS --> PG
    WORKERS --> NEO
    WORKERS --> REDIS
```

---

## 2. Component Architecture

### 2.1 LangGraph Orchestration Layer

**Purpose**: Coordinate agent workflows and maintain conversation state

**Key Components**:
```python
class OrchestrationArchitecture:
    """
    Core orchestration components and their interactions.
    """
    
    components = {
        "StateGraph": {
            "purpose": "Define agent state machine",
            "nodes": [
                "planning",
                "tool_selection",
                "execution",
                "validation",
                "reflection",
                "response"
            ],
            "edges": "Conditional transitions based on state"
        },
        
        "StateManager": {
            "purpose": "Persist and retrieve agent state",
            "storage": "PostgreSQL with JSONB",
            "features": [
                "Checkpoint recovery",
                "State versioning",
                "Rollback capability"
            ]
        },
        
        "WorkflowEngine": {
            "purpose": "Execute graph traversals",
            "features": [
                "Async execution",
                "Parallel node processing",
                "Timeout handling",
                "Error recovery"
            ]
        }
    }
```

**State Flow Diagram**:
```mermaid
stateDiagram-v2
    [*] --> Planning
    Planning --> ToolSelection
    ToolSelection --> Execution
    Execution --> Validation
    Validation --> Response: Success
    Validation --> Reflection: Failure
    Reflection --> Planning: Retry
    Reflection --> Response: MaxRetries
    Response --> [*]
```

### 2.2 FastAPI Gateway Architecture

**Purpose**: Provide RESTful API interface with authentication and rate limiting

**Request Flow**:
```mermaid
sequenceDiagram
    participant Client
    participant Gateway
    participant Auth
    participant RateLimit
    participant TenantIsolation
    participant Service
    
    Client->>Gateway: HTTP Request
    Gateway->>Auth: Validate JWT
    Auth-->>Gateway: User Context
    Gateway->>RateLimit: Check Limits
    RateLimit-->>Gateway: Allow/Deny
    Gateway->>TenantIsolation: Apply Tenant Context
    TenantIsolation-->>Gateway: Scoped Request
    Gateway->>Service: Forward Request
    Service-->>Gateway: Response
    Gateway-->>Client: HTTP Response
```

**Endpoint Structure**:
```yaml
/api/v1:
  /auth:
    POST /token: Generate JWT token
    POST /refresh: Refresh token
    POST /logout: Invalidate token
    
  /documents:
    POST /: Upload document
    GET /{id}: Retrieve document
    DELETE /{id}: Delete document
    POST /bulk: Bulk upload
    GET /search: Search documents
    
  /rag:
    POST /search: Vector search
    POST /hybrid: Hybrid search
    POST /ask: Question answering
    GET /context/{id}: Get context
    
  /graph:
    POST /entities: Extract entities
    GET /relationships: Get relationships
    POST /query: Cypher query
    GET /visualize: Graph visualization
    
  /agents:
    POST /create: Create agent
    POST /{id}/execute: Execute agent
    GET /{id}/status: Get status
    GET /{id}/history: Get history
    
  /tools:
    POST /execute: Execute tool
    GET /status/{task_id}: Get task status
    GET /results/{task_id}: Get results
    
  /admin:
    GET /tenants: List tenants
    POST /tenants: Create tenant
    GET /metrics: System metrics
    GET /health: Health check
```

### 2.3 Dramatiq Worker Architecture

**Purpose**: Distributed task execution with fault tolerance

**Worker Types**:
```python
class WorkerArchitecture:
    """
    Different worker types and their responsibilities.
    """
    
    worker_pools = {
        "standard": {
            "concurrency": 10,
            "queue": "default",
            "tasks": [
                "document_processing",
                "embedding_generation",
                "database_operations"
            ]
        },
        
        "resource_intensive": {
            "concurrency": 3,
            "queue": "heavy",
            "tasks": [
                "web_scraping",
                "pdf_processing",
                "large_embeddings"
            ],
            "resource_limits": {
                "memory": "2GB",
                "cpu": "2 cores",
                "timeout": "10 minutes"
            }
        },
        
        "external_api": {
            "concurrency": 5,
            "queue": "external",
            "tasks": [
                "apollo_search",
                "llm_calls",
                "third_party_apis"
            ],
            "features": [
                "rate_limiting",
                "retry_logic",
                "circuit_breaker"
            ]
        }
    }
```

**Task Execution Flow**:
```mermaid
graph LR
    A[Task Request] --> B{Queue Router}
    B -->|Standard| C[Default Queue]
    B -->|Heavy| D[Resource Queue]
    B -->|External| E[API Queue]
    
    C --> F[Worker Pool 1]
    D --> G[Worker Pool 2]
    E --> H[Worker Pool 3]
    
    F --> I[Execute Task]
    G --> I
    H --> I
    
    I --> J{Success?}
    J -->|Yes| K[Store Result]
    J -->|No| L{Retry?}
    L -->|Yes| M[Requeue]
    L -->|No| N[Dead Letter]
    
    K --> O[Notify Client]
    N --> O
```

---

## 3. Data Architecture

### 3.1 PostgreSQL + PGVector Schema

**Purpose**: Store documents, chunks, and vector embeddings

**Schema Design**:
```sql
-- Multi-tenant schema structure
CREATE SCHEMA IF NOT EXISTS tenant_{tenant_id};

-- Core tables
CREATE TABLE tenant_{tenant_id}.documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL,
    title VARCHAR(500),
    type VARCHAR(50) NOT NULL,
    source_url TEXT,
    content_hash VARCHAR(64) UNIQUE,
    metadata JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    INDEX idx_project (project_id),
    INDEX idx_type (type),
    INDEX idx_created (created_at DESC)
);

CREATE TABLE tenant_{tenant_id}.chunks (
    id VARCHAR(32) PRIMARY KEY,
    document_id UUID REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding_small vector(384),
    embedding_medium vector(768),
    embedding_large vector(1536),
    metadata JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    INDEX idx_document (document_id),
    INDEX idx_embedding_s USING ivfflat (embedding_small vector_cosine_ops),
    INDEX idx_embedding_m USING ivfflat (embedding_medium vector_cosine_ops),
    INDEX idx_embedding_l USING hnsw (embedding_large vector_cosine_ops)
);

-- Usage tracking
CREATE TABLE tenant_{tenant_id}.usage_metrics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id VARCHAR(100),
    action VARCHAR(50) NOT NULL,
    resource_type VARCHAR(50),
    resource_id VARCHAR(100),
    tokens_used INTEGER,
    cost_cents INTEGER,
    timestamp TIMESTAMP DEFAULT NOW(),
    INDEX idx_user_time (user_id, timestamp DESC),
    INDEX idx_action (action)
);
```

### 3.2 Neo4j Graph Schema

**Purpose**: Store entities, relationships, and knowledge graphs

**Node and Relationship Types**:
```cypher
// Node types
(:Document {
    id: String,
    tenant_id: String,
    title: String,
    type: String,
    created_at: DateTime
})

(:Chunk {
    id: String,
    document_id: String,
    index: Integer,
    content: String
})

(:Entity {
    id: String,
    name: String,
    type: String,
    description: String,
    tenant_id: String
})

(:Concept {
    id: String,
    name: String,
    level: String,
    description: String
})

(:Person:Entity {
    role: String,
    organization: String
})

(:Organization:Entity {
    industry: String,
    size: String
})

(:Location:Entity {
    country: String,
    coordinates: Point
})

// Relationship types
(:Document)-[:HAS_CHUNK]->(:Chunk)
(:Chunk)-[:CONTAINS_ENTITY {confidence: Float}]->(:Entity)
(:Entity)-[:RELATES_TO {type: String}]->(:Entity)
(:Document)-[:REFERENCES]->(:Document)
(:Entity)-[:MENTIONED_IN]->(:Document)
(:Concept)-[:SUBCONCEPT_OF]->(:Concept)
(:Document)-[:DISCUSSES]->(:Concept)
```

### 3.3 Redis Cache Architecture

**Purpose**: High-speed caching and message queuing

**Cache Strategies**:
```python
class CacheArchitecture:
    """
    Redis cache patterns and usage.
    """
    
    cache_layers = {
        "L1_hot_cache": {
            "ttl": 300,  # 5 minutes
            "max_size": "1GB",
            "data": [
                "frequent_queries",
                "active_sessions",
                "recent_embeddings"
            ]
        },
        
        "L2_warm_cache": {
            "ttl": 3600,  # 1 hour
            "max_size": "5GB",
            "data": [
                "search_results",
                "computed_embeddings",
                "api_responses"
            ]
        },
        
        "L3_cold_cache": {
            "ttl": 86400,  # 24 hours
            "max_size": "10GB",
            "data": [
                "processed_documents",
                "graph_queries",
                "aggregations"
            ]
        }
    }
    
    cache_keys = {
        "embedding": "emb:{model}:{text_hash}",
        "search": "search:{tenant}:{query_hash}",
        "document": "doc:{tenant}:{doc_id}",
        "graph": "graph:{tenant}:{query_hash}",
        "api": "api:{service}:{endpoint}:{params_hash}"
    }
```

---

## 4. RAG Architecture

### 4.1 Document Processing Pipeline

**Pipeline Stages**:
```mermaid
graph TD
    A[Document Input] --> B{Content Type Detection}
    B -->|PDF| C[PDF Processor]
    B -->|HTML| D[HTML Processor]
    B -->|Text| E[Text Processor]
    B -->|Transcript| F[Transcript Processor]
    
    C --> G[Metadata Extraction]
    D --> G
    E --> G
    F --> G
    
    G --> H[Adaptive Chunking]
    H --> I[Semantic Density Analysis]
    I --> J[Embedding Generation]
    
    J --> K{Multi-Model Embeddings}
    K -->|Small| L[384D Vectors]
    K -->|Medium| M[768D Vectors]
    K -->|Large| N[1536D Vectors]
    
    L --> O[Vector Storage]
    M --> O
    N --> O
    
    O --> P[Index Optimization]
    P --> Q[Ready for Retrieval]
```

### 4.2 Retrieval Strategies

**Multi-Strategy Retrieval**:
```python
class RetrievalArchitecture:
    """
    Different retrieval strategies and when to use them.
    """
    
    strategies = {
        "vector_similarity": {
            "use_case": "Semantic search",
            "method": "Cosine similarity",
            "index": "HNSW",
            "performance": "50ms @ 1M docs"
        },
        
        "hybrid_search": {
            "use_case": "Balanced precision/recall",
            "method": "Vector (70%) + BM25 (30%)",
            "components": [
                "vector_search",
                "full_text_search",
                "weighted_fusion"
            ]
        },
        
        "graph_enhanced": {
            "use_case": "Context-rich retrieval",
            "method": "Vector + Graph traversal",
            "features": [
                "entity_expansion",
                "relationship_following",
                "concept_hierarchy"
            ]
        },
        
        "contextual": {
            "use_case": "Document coherence",
            "method": "Chunk + neighbors",
            "window": "±2 chunks"
        },
        
        "multi_vector": {
            "use_case": "Robustness",
            "method": "Multiple embeddings",
            "models": ["MiniLM", "E5", "OpenAI"]
        }
    }
```

---

## 5. Knowledge Graph Architecture

### 5.1 Entity Extraction Pipeline

```mermaid
graph TD
    A[Text Input] --> B[LLM Entity Extraction]
    B --> C[Entity Classification]
    C --> D{Entity Type}
    
    D -->|Person| E[Person Enrichment]
    D -->|Organization| F[Org Enrichment]
    D -->|Location| G[Location Enrichment]
    D -->|Concept| H[Concept Extraction]
    
    E --> I[Deduplication]
    F --> I
    G --> I
    H --> I
    
    I --> J[Graph Storage]
    J --> K[Relationship Mining]
    K --> L[Confidence Scoring]
    L --> M[Graph Update]
```

### 5.2 Graph Query Patterns

**Common Query Patterns**:
```cypher
-- Find related entities
MATCH (e1:Entity {name: $entity_name})
-[r:RELATES_TO*1..2]-(e2:Entity)
WHERE e1.tenant_id = $tenant_id
RETURN e2, r

-- Document connections
MATCH (d1:Document)-[:HAS_CHUNK]->(c1:Chunk)
-[:CONTAINS_ENTITY]->(e:Entity)
<-[:CONTAINS_ENTITY]-(c2:Chunk)
<-[:HAS_CHUNK]-(d2:Document)
WHERE d1.id <> d2.id
  AND d1.tenant_id = $tenant_id
RETURN d1, d2, COUNT(DISTINCT e) as shared_entities

-- Concept hierarchy
MATCH (c:Concept)<-[:SUBCONCEPT_OF*0..3]-(sub:Concept)
<-[:DISCUSSES]-(d:Document)
WHERE c.name = $concept_name
  AND d.tenant_id = $tenant_id
RETURN c, sub, d
```

---

## 6. Multi-Tenancy Architecture

### 6.1 Isolation Strategies

**Tenant Isolation Levels**:
```python
class TenantIsolation:
    """
    Multi-tenant isolation implementation.
    """
    
    isolation_levels = {
        "database": {
            "method": "Schema separation",
            "implementation": "tenant_{id} schemas",
            "benefits": "Complete data isolation",
            "overhead": "Schema management"
        },
        
        "row_level": {
            "method": "Row-level security",
            "implementation": "Postgres RLS policies",
            "benefits": "Efficient resource usage",
            "overhead": "Query complexity"
        },
        
        "index": {
            "method": "Separate indexes",
            "implementation": "Per-tenant vector indexes",
            "benefits": "Performance isolation",
            "overhead": "Storage duplication"
        },
        
        "compute": {
            "method": "Resource quotas",
            "implementation": "Container limits",
            "benefits": "Fair resource allocation",
            "overhead": "Monitoring complexity"
        }
    }
```

### 6.2 Resource Management

```mermaid
graph TD
    A[Request] --> B{Tenant Identification}
    B --> C[Load Tenant Config]
    C --> D{Check Quotas}
    
    D -->|Within Limits| E[Process Request]
    D -->|Exceeded| F[Rate Limit Response]
    
    E --> G[Track Usage]
    G --> H[Update Metrics]
    H --> I[Billing Events]
    
    I --> J[Response]
    F --> J
```

---

## 7. Security Architecture

### 7.1 Security Layers

```mermaid
graph TB
    subgraph "Network Security"
        FW[Firewall]
        WAF[Web Application Firewall]
        DDoS[DDoS Protection]
    end
    
    subgraph "Application Security"
        AUTH[Authentication]
        AUTHZ[Authorization]
        RBAC[Role-Based Access]
    end
    
    subgraph "Data Security"
        ENC_TRANSIT[Encryption in Transit]
        ENC_REST[Encryption at Rest]
        DLP[Data Loss Prevention]
    end
    
    subgraph "Operational Security"
        AUDIT[Audit Logging]
        MONITOR[Security Monitoring]
        INCIDENT[Incident Response]
    end
```

### 7.2 Authentication Flow

```mermaid
sequenceDiagram
    participant User
    participant Gateway
    participant Auth Service
    participant Database
    participant Token Store
    
    User->>Gateway: Login Request
    Gateway->>Auth Service: Validate Credentials
    Auth Service->>Database: Check User
    Database-->>Auth Service: User Data
    Auth Service->>Token Store: Generate JWT
    Token Store-->>Auth Service: Token
    Auth Service-->>Gateway: JWT Token
    Gateway-->>User: Auth Response
    
    User->>Gateway: API Request + JWT
    Gateway->>Token Store: Validate Token
    Token Store-->>Gateway: Valid/Invalid
    Gateway->>Gateway: Apply Permissions
    Gateway->>Service: Authorized Request
```

---

## 8. Deployment Architecture

### 8.1 Container Architecture

```yaml
Container Structure:
  Base Images:
    - python:3.11-slim (services)
    - node:20-alpine (frontend)
    - postgres:16 (database)
    - neo4j:5.15 (graph)
    - redis:7.2-alpine (cache)
    
  Service Containers:
    orchestrator:
      base: python:3.11-slim
      size: ~500MB
      dependencies: [langchain, langgraph]
      
    gateway:
      base: python:3.11-slim
      size: ~400MB
      dependencies: [fastapi, pydantic]
      
    worker:
      base: python:3.11-slim
      size: ~800MB
      dependencies: [dramatiq, playwright]
      
  Resource Allocation:
    orchestrator: 2 CPU, 4GB RAM
    gateway: 1 CPU, 2GB RAM
    worker: 2 CPU, 4GB RAM
    postgres: 4 CPU, 16GB RAM
    neo4j: 4 CPU, 16GB RAM
    redis: 2 CPU, 8GB RAM
```

### 8.2 Kubernetes Architecture

```yaml
Kubernetes Components:
  Namespaces:
    - production
    - staging
    - monitoring
    
  Workloads:
    Deployments:
      - orchestrator (2-10 replicas)
      - gateway (3-20 replicas)
      - worker (3-50 replicas)
      
    StatefulSets:
      - postgres (1-3 replicas)
      - neo4j (1 replica)
      - redis (3 replicas)
      
    Jobs:
      - migrations
      - backups
      - maintenance
      
  Networking:
    Services:
      - ClusterIP (internal)
      - LoadBalancer (external)
      
    Ingress:
      - NGINX Ingress Controller
      - TLS termination
      - Path-based routing
      
  Storage:
    PersistentVolumes:
      - postgres-data (SSD, 1TB)
      - neo4j-data (SSD, 500GB)
      - redis-data (SSD, 100GB)
      
  Autoscaling:
    HPA:
      - CPU-based (70% threshold)
      - Memory-based (80% threshold)
      - Custom metrics (queue depth)
```

---

## 9. Monitoring Architecture

### 9.1 Observability Stack

```mermaid
graph TD
    subgraph "Metrics"
        PROM[Prometheus]
        GRAF[Grafana]
        ALERT[AlertManager]
    end
    
    subgraph "Logging"
        FLUENT[Fluentd]
        ELASTIC[Elasticsearch]
        KIBANA[Kibana]
    end
    
    subgraph "Tracing"
        JAEGER[Jaeger]
        OTEL[OpenTelemetry]
    end
    
    subgraph "Services"
        SVC[Application Services]
    end
    
    SVC -->|Metrics| PROM
    SVC -->|Logs| FLUENT
    SVC -->|Traces| OTEL
    
    PROM --> GRAF
    PROM --> ALERT
    FLUENT --> ELASTIC
    ELASTIC --> KIBANA
    OTEL --> JAEGER
```

### 9.2 Key Metrics

**System Metrics**:
- Request latency (P50, P95, P99)
- Error rates by service
- Queue depth and processing time
- Database connection pool usage
- Cache hit rates

**Business Metrics**:
- Documents processed per minute
- Queries per second by tenant
- Token usage and costs
- Storage consumption
- Active users and sessions

**RAG Metrics**:
- Retrieval latency
- Embedding generation time
- Reranking effectiveness
- Context relevance scores
- Answer quality metrics

---

## 10. Disaster Recovery

### 10.1 Backup Strategy

```yaml
Backup Schedule:
  Continuous:
    - Database WAL streaming
    - Redis AOF persistence
    
  Hourly:
    - Incremental database backup
    - Cache snapshots
    
  Daily:
    - Full database backup
    - Neo4j backup
    - Configuration backup
    
  Weekly:
    - Offsite backup replication
    - Backup verification tests
    
Recovery Targets:
  RPO (Recovery Point Objective): 1 hour
  RTO (Recovery Time Objective): 4 hours
  
Backup Storage:
  Primary: S3 bucket (same region)
  Secondary: S3 bucket (different region)
  Archive: Glacier (long-term)
```

### 10.2 Failover Architecture

```mermaid
graph LR
    subgraph "Primary Region"
        P_LB[Load Balancer]
        P_APP[Application]
        P_DB[(Primary DB)]
    end
    
    subgraph "Secondary Region"
        S_LB[Load Balancer]
        S_APP[Application]
        S_DB[(Standby DB)]
    end
    
    P_DB -->|Streaming Replication| S_DB
    P_APP -->|State Sync| S_APP
    
    DNS[DNS] -->|Active| P_LB
    DNS -.->|Failover| S_LB
```

---

## 11. Performance Optimization

### 11.1 Optimization Strategies

**Database Optimization**:
- Connection pooling with optimal pool sizes
- Query optimization with EXPLAIN ANALYZE
- Proper indexing strategies
- Partitioning for large tables
- Vacuum and analyze schedules

**Caching Strategy**:
- Multi-level caching (L1/L2/L3)
- Cache warming for frequent queries
- TTL optimization based on access patterns
- Cache invalidation strategies

**Vector Search Optimization**:
- Index type selection (IVFFlat vs HNSW)
- Optimal list/probe parameters
- Batch processing for embeddings
- Dimension reduction where applicable

**API Optimization**:
- Response compression (gzip/brotli)
- Pagination for large results
- Field filtering and projection
- Batch endpoints for bulk operations

---

## 12. Technology Decisions

### 12.1 Technology Selection Rationale

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Orchestration | LangGraph | Native LangChain integration, state management |
| API Framework | FastAPI | Async support, automatic OpenAPI, performance |
| Task Queue | Dramatiq | Simple API, reliable, good Python integration |
| Vector DB | PGVector | PostgreSQL integration, SQL familiarity, cost |
| Graph DB | Neo4j | Market leader, Cypher query language, APOC |
| Cache | Redis | Performance, versatility, pub/sub support |
| Container | Docker | Industry standard, ecosystem, tooling |
| Orchestration | Kubernetes | Scalability, self-healing, ecosystem |
| Monitoring | Prometheus/Grafana | Open source, powerful, extensible |

### 12.2 Alternative Considerations

**Considered but not chosen**:
- **Celery vs Dramatiq**: Celery more complex, Dramatiq simpler and sufficient
- **Qdrant vs PGVector**: Qdrant better performance but additional infrastructure
- **Milvus vs PGVector**: Milvus more features but operational complexity
- **Dgraph vs Neo4j**: Neo4j has better ecosystem and tooling
- **Temporal vs LangGraph**: Temporal overkill for our workflow needs

---

## Appendix A: Scaling Guidelines

**Horizontal Scaling Triggers**:
- CPU > 70% sustained for 5 minutes
- Memory > 80% sustained for 5 minutes
- Queue depth > 1000 messages
- Response time > 500ms P95

**Vertical Scaling Guidelines**:
- Database: Scale up for consistent high load
- Cache: Add memory for hit rate < 80%
- Workers: Add CPU for compute-intensive tasks

**Cost Optimization**:
- Use spot instances for workers
- Reserved instances for databases
- Auto-scaling with time-based rules
- Archive old data to cold storage

---

## Appendix B: Migration Path

**From Existing Systems**:
1. Data migration tools and scripts
2. Parallel run with gradual cutover
3. Rollback procedures
4. Data validation checkpoints
5. Performance comparison metrics

This architecture provides a robust, scalable foundation for the Hybrid AI Agent Platform with clear separation of concerns, multiple optimization strategies, and production-ready patterns for multi-tenant SaaS deployment.