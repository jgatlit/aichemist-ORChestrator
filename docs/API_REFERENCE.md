# API Reference

## Overview

The aichemist-ORChestrator platform provides a comprehensive REST API for multi-tenant AI agent operations, document management, knowledge graph queries, and tool orchestration.

**Base URL**: `https://api.aichemist-platform.com/api/v1`  
**Authentication**: Bearer JWT tokens  
**Content Type**: `application/json`

## Authentication

### Get Access Token

**POST** `/auth/token`

Request JWT access token with credentials.

```json
{
  "username": "user@example.com",
  "password": "your-password",
  "tenant_id": "optional-tenant-id"
}
```

**Response**:
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...",
  "refresh_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...",
  "token_type": "bearer",
  "expires_in": 1800,
  "tenant_id": "tenant-123",
  "user_id": "user-456"
}
```

### Refresh Token

**POST** `/auth/refresh`

```json
{
  "refresh_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9..."
}
```

## Document Management

### Ingest Document

**POST** `/documents/ingest`

Upload and process document for RAG system.

**Headers**:
```
Authorization: Bearer <token>
Content-Type: multipart/form-data
```

**Request**:
```
file: <binary-file-data>
metadata: {
  "title": "Document Title",
  "source": "upload",
  "tags": ["tag1", "tag2"],
  "domain_hint": "finance"  // Optional for better entity extraction
}
```

**Response**:
```json
{
  "document_id": "doc-789",
  "status": "processing",
  "chunks_created": 15,
  "entities_extracted": 42,
  "processing_time_ms": 1200,
  "tenant_id": "tenant-123"
}
```

### Get Document

**GET** `/documents/{document_id}`

**Response**:
```json
{
  "id": "doc-789",
  "title": "Document Title",
  "status": "processed",
  "chunk_count": 15,
  "entity_count": 42,
  "created_at": "2024-01-15T10:30:00Z",
  "updated_at": "2024-01-15T10:31:15Z",
  "metadata": {
    "source": "upload",
    "tags": ["tag1", "tag2"],
    "file_size": 1024000
  }
}
```

### Get Document Chunks

**GET** `/documents/{document_id}/chunks`

**Query Parameters**:
- `limit`: Number of chunks (default: 50, max: 200)
- `offset`: Pagination offset
- `include_embeddings`: Include vector embeddings (default: false)

**Response**:
```json
{
  "chunks": [
    {
      "id": "chunk-001",
      "content": "This is the chunk content...",
      "chunk_index": 0,
      "token_count": 150,
      "embedding": [...],  // Only if include_embeddings=true
      "metadata": {
        "page": 1,
        "section": "Introduction"
      }
    }
  ],
  "total_count": 15,
  "has_more": false
}
```

## Search and RAG

### Vector Search

**POST** `/search/vector`

Semantic search using vector embeddings.

```json
{
  "query": "What are the financial projections?",
  "limit": 10,
  "similarity_threshold": 0.7,
  "filters": {
    "document_ids": ["doc-789"],
    "tags": ["finance"],
    "date_range": {
      "start": "2024-01-01",
      "end": "2024-12-31"
    }
  }
}
```

**Response**:
```json
{
  "results": [
    {
      "chunk_id": "chunk-001",
      "document_id": "doc-789",
      "content": "Q4 financial projections show...",
      "similarity_score": 0.95,
      "metadata": {
        "title": "Financial Report",
        "page": 3,
        "section": "Projections"
      }
    }
  ],
  "total_results": 5,
  "search_time_ms": 45
}
```

### Hybrid Search

**POST** `/search/hybrid`

Combined vector and knowledge graph search.

```json
{
  "query": "Who are the key stakeholders in the merger?",
  "vector_weight": 0.6,
  "graph_weight": 0.4,
  "limit": 10,
  "include_graph_context": true,
  "expand_entities": true
}
```

**Response**:
```json
{
  "results": [
    {
      "chunk_id": "chunk-045",
      "document_id": "doc-123",
      "content": "The merger involves key stakeholders including...",
      "combined_score": 0.92,
      "vector_score": 0.89,
      "graph_score": 0.95,
      "entities": [
        {
          "name": "John Smith",
          "type": "PERSON",
          "role": "CEO"
        }
      ],
      "relationships": [
        {
          "source": "John Smith",
          "target": "Acme Corp",
          "type": "WORKS_FOR"
        }
      ]
    }
  ],
  "graph_context": {
    "related_entities": 12,
    "relationship_paths": 3
  }
}
```

### RAG Question Answering

**POST** `/search/ask`

Generate answers using RAG system.

```json
{
  "question": "What are the main risks mentioned in the merger agreement?",
  "context_limit": 5,
  "model": "gpt-4",
  "include_sources": true,
  "domain_context": "legal"
}
```

**Response**:
```json
{
  "answer": "The main risks mentioned in the merger agreement include regulatory approval delays, integration challenges, and potential talent retention issues...",
  "confidence": 0.87,
  "sources": [
    {
      "document_id": "doc-456",
      "chunk_id": "chunk-023",
      "relevance": 0.94,
      "title": "Merger Agreement - Risk Assessment"
    }
  ],
  "generation_time_ms": 2100,
  "context_retrieved": 5
}
```

## Knowledge Graph

### Extract Entities

**POST** `/graph/entities`

Extract entities from text content.

```json
{
  "text": "John Smith, CEO of Acme Corp, announced the Q4 results showing 15% growth.",
  "entity_types": ["PERSON", "ORGANIZATION", "METRIC"],
  "domain_hint": "business"
}
```

**Response**:
```json
{
  "entities": [
    {
      "text": "John Smith",
      "type": "PERSON",
      "confidence": 0.98,
      "attributes": {
        "role": "CEO"
      }
    },
    {
      "text": "Acme Corp",
      "type": "ORGANIZATION",
      "confidence": 0.95
    },
    {
      "text": "15% growth",
      "type": "METRIC",
      "confidence": 0.89,
      "attributes": {
        "value": 0.15,
        "period": "Q4"
      }
    }
  ],
  "processing_time_ms": 450
}
```

### Get Relationships

**GET** `/graph/relationships`

**Query Parameters**:
- `entity_id`: Specific entity ID
- `entity_name`: Entity name to search
- `relationship_type`: Filter by relationship type
- `depth`: Graph traversal depth (default: 1, max: 3)
- `limit`: Maximum relationships to return

**Response**:
```json
{
  "relationships": [
    {
      "id": "rel-001",
      "source_entity": {
        "id": "ent-123",
        "name": "John Smith",
        "type": "PERSON"
      },
      "target_entity": {
        "id": "ent-456",
        "name": "Acme Corp",
        "type": "ORGANIZATION"
      },
      "relationship_type": "WORKS_FOR",
      "confidence": 0.95,
      "attributes": {
        "role": "CEO",
        "start_date": "2020-01-15"
      }
    }
  ],
  "total_relationships": 8,
  "graph_depth": 2
}
```

### Graph Query

**POST** `/graph/query`

Execute Cypher queries against knowledge graph.

```json
{
  "cypher": "MATCH (p:PERSON)-[:WORKS_FOR]->(o:ORGANIZATION) WHERE o.name CONTAINS $company_name RETURN p, o LIMIT 10",
  "parameters": {
    "company_name": "Acme"
  },
  "include_visualization": true
}
```

**Response**:
```json
{
  "results": [
    {
      "p": {
        "id": "ent-123",
        "name": "John Smith",
        "type": "PERSON",
        "properties": {
          "role": "CEO"
        }
      },
      "o": {
        "id": "ent-456",
        "name": "Acme Corp",
        "type": "ORGANIZATION"
      }
    }
  ],
  "execution_time_ms": 125,
  "result_count": 3,
  "visualization": {
    "nodes": [...],
    "edges": [...]
  }
}
```

## Tool Orchestration

### Execute Tool

**POST** `/tools/execute`

Execute individual tool or tool chain.

```json
{
  "tool_name": "apollo_lead_generation",
  "parameters": {
    "company_domain": "example.com",
    "search_criteria": {
      "job_titles": ["CEO", "CTO"],
      "company_size": "1-50"
    }
  },
  "async": true,
  "timeout_seconds": 300
}
```

**Response** (Synchronous):
```json
{
  "task_id": "task-789",
  "status": "completed",
  "result": {
    "leads_found": 15,
    "contacts": [
      {
        "name": "Jane Doe",
        "title": "CEO",
        "email": "jane@example.com",
        "linkedin": "https://linkedin.com/in/janedoe"
      }
    ]
  },
  "execution_time_ms": 2500,
  "tool_chain_id": null
}
```

**Response** (Asynchronous):
```json
{
  "task_id": "task-789",
  "status": "running",
  "estimated_completion": "2024-01-15T10:35:00Z",
  "progress": 0.3,
  "tool_chain_id": "chain-456"
}
```

### Execute Tool Chain

**POST** `/tools/execute-chain`

Execute multiple tools in sequence or parallel.

```json
{
  "chain_name": "lead_research_pipeline",
  "strategy": "sequential",
  "tools": [
    {
      "name": "apollo_lead_generation",
      "parameters": {
        "company_domain": "example.com"
      }
    },
    {
      "name": "web_scraping",
      "parameters": {
        "url": "${apollo_result.company_url}",
        "extract_data": ["contact_info", "recent_news"]
      },
      "depends_on": ["apollo_lead_generation"]
    }
  ],
  "self_correction": true,
  "max_retries": 3
}
```

### Get Tool Results

**GET** `/tools/results/{task_id}`

**Response**:
```json
{
  "task_id": "task-789",
  "status": "completed",
  "result": {
    "leads_found": 15,
    "contacts": [...],
    "chain_results": {
      "apollo_lead_generation": {...},
      "web_scraping": {...}
    }
  },
  "execution_summary": {
    "total_time_ms": 4500,
    "tools_executed": 2,
    "retries_performed": 1,
    "self_corrections": 0
  },
  "created_at": "2024-01-15T10:30:00Z",
  "completed_at": "2024-01-15T10:34:30Z"
}
```

## Tenant Management

### Get Tenant Info

**GET** `/tenant/info`

**Response**:
```json
{
  "tenant_id": "tenant-123",
  "name": "Acme Automation Agency",
  "subscription_tier": "professional",
  "status": "active",
  "created_at": "2023-12-01T00:00:00Z",
  "quotas": {
    "documents": {
      "limit": 10000,
      "used": 1250
    },
    "queries_per_hour": {
      "limit": 1000,
      "used": 45
    },
    "storage_gb": {
      "limit": 100,
      "used": 23.5
    }
  },
  "billing": {
    "current_period_start": "2024-01-01T00:00:00Z",
    "current_period_end": "2024-02-01T00:00:00Z",
    "usage_charges": 125.50
  }
}
```

### Get Usage Metrics

**GET** `/tenant/usage`

**Query Parameters**:
- `period`: `current`, `last_30_days`, `last_90_days`
- `granularity`: `daily`, `weekly`, `monthly`

**Response**:
```json
{
  "period": "last_30_days",
  "metrics": {
    "document_ingestions": 125,
    "vector_searches": 2340,
    "rag_queries": 890,
    "tool_executions": 145,
    "api_requests": 12500,
    "storage_used_gb": 23.5
  },
  "daily_breakdown": [
    {
      "date": "2024-01-15",
      "document_ingestions": 5,
      "vector_searches": 78,
      "rag_queries": 23
    }
  ],
  "billing_summary": {
    "base_subscription": 99.00,
    "usage_charges": 125.50,
    "total": 224.50
  }
}
```

## Webhook Management

### Register Webhook

**POST** `/webhooks`

```json
{
  "url": "https://your-app.com/webhook",
  "events": ["document.processed", "tool.completed", "billing.invoice.created"],
  "secret": "your-webhook-secret"
}
```

### Webhook Events

#### Document Processed
```json
{
  "event": "document.processed",
  "timestamp": "2024-01-15T10:31:15Z",
  "data": {
    "document_id": "doc-789",
    "status": "processed",
    "chunks_created": 15,
    "entities_extracted": 42
  }
}
```

#### Tool Completed
```json
{
  "event": "tool.completed",
  "timestamp": "2024-01-15T10:34:30Z",
  "data": {
    "task_id": "task-789",
    "tool_name": "apollo_lead_generation",
    "status": "completed",
    "execution_time_ms": 4500
  }
}
```

## Error Handling

### Error Response Format

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Invalid request parameters",
    "details": {
      "field": "query",
      "issue": "Query cannot be empty"
    },
    "request_id": "req-123456",
    "timestamp": "2024-01-15T10:30:00Z"
  }
}
```

### Error Codes

- `AUTHENTICATION_REQUIRED` (401): Missing or invalid authentication
- `AUTHORIZATION_FAILED` (403): Insufficient permissions
- `VALIDATION_ERROR` (400): Invalid request data
- `RESOURCE_NOT_FOUND` (404): Requested resource doesn't exist
- `RATE_LIMIT_EXCEEDED` (429): Too many requests
- `QUOTA_EXCEEDED` (402): Tenant quota limits reached
- `INTERNAL_ERROR` (500): Server-side error
- `SERVICE_UNAVAILABLE` (503): Temporary service outage

## Rate Limits

Rate limits vary by subscription tier:

### Starter Tier
- 100 requests per hour
- 1MB document uploads
- 5 concurrent tool executions

### Professional Tier
- 1,000 requests per hour
- 10MB document uploads
- 20 concurrent tool executions

### Enterprise Tier
- 10,000 requests per hour
- 100MB document uploads
- 100 concurrent tool executions

### Rate Limit Headers

```
X-RateLimit-Limit: 1000
X-RateLimit-Remaining: 999
X-RateLimit-Reset: 1642248000
X-RateLimit-Retry-After: 60
```

## SDKs and Libraries

### Python SDK
```python
from aichemist_client import AIChemistClient

client = AIChemistClient(
    api_key="your-api-key",
    base_url="https://api.aichemist-platform.com"
)

# Upload document
result = client.documents.ingest("path/to/document.pdf")

# Ask question
answer = client.search.ask("What are the key findings?")
```

### JavaScript SDK
```javascript
import { AIChemistClient } from '@aichemist/client';

const client = new AIChemistClient({
  apiKey: 'your-api-key',
  baseURL: 'https://api.aichemist-platform.com'
});

// Upload document
const result = await client.documents.ingest(fileData);

// Ask question
const answer = await client.search.ask('What are the key findings?');
```

## Pagination

Large result sets use cursor-based pagination:

```json
{
  "results": [...],
  "pagination": {
    "next_cursor": "cursor-token-123",
    "has_more": true,
    "total_count": 1500
  }
}
```

To get next page:
```
GET /api/v1/documents?cursor=cursor-token-123&limit=50
```