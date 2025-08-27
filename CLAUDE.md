# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is the **Hybrid AI Agent Platform (aichemist-ORChestrator)** - a production-ready, multi-tenant AI agent platform that combines LangGraph orchestration, FastAPI gateways, Dramatiq task queues, PGVector RAG systems, and Neo4j knowledge graphs for SMB automation agencies.

## Architecture

The project follows a **microservices architecture** with:

1. **LangGraph Orchestration Layer**: Manages agent state machines and decision-making workflows
2. **FastAPI Gateway**: Provides unified REST and WebSocket APIs with JWT authentication
3. **Dramatiq Task Queue**: Handles distributed, fault-tolerant tool execution
4. **PGVector RAG System**: Semantic search and document retrieval with multi-modal content processing
5. **Neo4j Knowledge Graph**: Entity extraction, relationship mining, and graph-enhanced retrieval
6. **Multi-Tenant Isolation**: Schema-based tenant separation with resource quotas

## Key Technologies

- **Python 3.11+** with Poetry for dependency management
- **LangGraph** for agent state machine orchestration  
- **FastAPI** for API gateway with async support
- **Dramatiq + Redis** for distributed task queuing
- **PostgreSQL 16 + PGVector** for vector storage and hybrid search
- **Neo4j 5.15+** with APOC and Graph Data Science plugins
- **Docker Compose** for local development
- **Kubernetes + Helm** for production deployment

## Development Commands

Since this is currently a planning/design phase project, the implementation structure is defined but not yet built. When implemented, use these commands:

### Local Development
```bash
# Setup development environment
make install          # Install Poetry dependencies
make dev              # Start Docker Compose services
make migrate          # Run database migrations
make seed-data        # Populate with test data

# Development workflow  
make test             # Run all tests
make test-unit        # Unit tests only
make test-integration # Integration tests only
make lint             # Run linters (black, ruff, mypy)
make format           # Format code
```

### Docker Operations
```bash
make build            # Build Docker images
make clean            # Clean containers and volumes
make logs             # Show all service logs
make logs-orchestrator # LangGraph orchestrator logs
make logs-gateway     # FastAPI gateway logs
make logs-worker      # Dramatiq worker logs
```

### Database Operations
```bash
make migrate          # Apply migrations
make rollback         # Rollback last migration
make backup           # Backup databases
make restore          # Restore from backup
```

## Directory Structure

```
aichemist-ORChestrator/
├── instructions/           # PRIMARY implementation requirements
│   ├── prd-hybrid-agent-architecture.md
│   ├── architecture-documentation.md
│   ├── project-scaffold.md
│   └── prp-implementation-plan.md
├── research/              # PRIMARY and SECONDARY research documents
│   ├── PRIMARY PRD RESEARCH.md
│   ├── PRIMARY RESEARCH extended-pgvector-neo4j-implementation.md
│   └── SECONDARY PRD RESEARCH web.md
└── (future implementation structure per project-scaffold.md)
```

## Implementation Phases

### Phase 1: Foundation (Weeks 1-2)
- Infrastructure setup (PostgreSQL + PGVector, Neo4j, Redis)
- Core LangGraph state machine skeleton
- FastAPI gateway with JWT authentication
- Dramatiq workers with Redis broker

### Phase 2: RAG Implementation (Weeks 3-4)  
- Adaptive content processing (websites, PDFs, transcripts, social posts)
- Multi-modal embedding generation and storage
- Vector similarity and hybrid search
- Cross-encoder reranking and caching

### Phase 3: Knowledge Graph (Weeks 5-6)
- LLM-based entity and relationship extraction
- Neo4j schema design and graph storage
- Graph-enhanced retrieval and context enrichment

### Phase 4: Tool Integration (Weeks 7-8)
- Apollo.io API integration with rate limiting
- Playwright web scraping in isolated containers
- MCP tool connections and orchestration
- Circuit breakers and retry mechanisms

### Phase 5: Multi-Tenancy (Weeks 9-10)
- Schema-based tenant isolation
- Resource quota management and billing integration
- Usage tracking and monitoring

### Phase 6: Production Readiness (Weeks 11-12)
- Prometheus metrics and Grafana dashboards
- Kubernetes manifests and Helm charts
- Documentation and deployment guides

## Critical Implementation Notes

### Multi-Modal Content Processing
- **Websites**: HTML structure-aware chunking with semantic sections
- **PDFs**: Layout preservation with table and image handling
- **Transcripts**: Speaker context and temporal flow preservation  
- **Social Posts**: Entity extraction with hashtags and mentions

### Vector Storage Strategy
- Multiple embedding models (384D, 768D, 1536D) for different use cases
- HNSW indexes for high-performance similarity search
- Tenant-isolated vector indexes with proper scaling

### Knowledge Graph Schema
```cypher
(:Document)-[:HAS_CHUNK]->(:Chunk)
(:Chunk)-[:CONTAINS_ENTITY]->(:Entity)
(:Entity)-[:RELATES_TO]->(:Entity)
(:Document)-[:REFERENCES]->(:Document)
```

### Performance Targets
- API response time < 100ms (P95)
- Document ingestion > 1000 docs/minute
- Vector search latency < 50ms
- Concurrent users > 100 per tenant
- System uptime > 99.9%

## Security & Compliance

- JWT-based authentication with tenant isolation
- Schema-based multi-tenancy with row-level security
- End-to-end encryption for data in transit and at rest
- GDPR/CCPA compliance with audit logging
- Rate limiting and quota management per tenant tier

## Monitoring & Observability

- Prometheus metrics for all services
- Grafana dashboards for system health
- Distributed tracing with OpenTelemetry  
- Structured logging with tenant context
- Alert management for critical issues

## Key Files to Reference

- `/instructions/prd-hybrid-agent-architecture.md` - Complete PRD with technical requirements
- `/instructions/architecture-documentation.md` - System architecture and component design
- `/instructions/project-scaffold.md` - Complete project structure and implementation files
- `/instructions/prp-implementation-plan.md` - 12-week implementation timeline
- `/research/PRIMARY PRD RESEARCH.md` - Comprehensive implementation patterns
- `/research/PRIMARY RESEARCH extended-pgvector-neo4j-implementation.md` - Advanced RAG and knowledge graph patterns

## Current Status

**Planning Phase** - The project structure, architecture, and implementation plans are fully defined. Ready to begin Phase 1 implementation following the detailed specifications in the instructions and research documents.

## Next Steps

1. Initialize project structure per `project-scaffold.md`
2. Set up Docker Compose development environment
3. Implement foundational services (database connections, basic APIs)
4. Begin Phase 1 tasks following the PRP timeline
5. Establish monitoring and CI/CD pipeline early

This architecture supports high-throughput AI workloads with proper fault tolerance, security, and multi-tenant isolation required for production SMB automation agency deployments.