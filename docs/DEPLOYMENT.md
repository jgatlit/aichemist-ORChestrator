# Production Deployment Guide

## Overview

This guide provides comprehensive instructions for deploying the aichemist-ORChestrator platform in production environments. The platform is designed for high availability, scalability, and multi-tenant isolation.

## Prerequisites

### Infrastructure Requirements

- **Kubernetes Cluster** (v1.24+)
- **PostgreSQL** (v14+) with vector extension
- **Neo4j** (v5.0+) with APOC plugin
- **Redis** (v6.2+) for caching and session management
- **Load Balancer** (AWS ALB, GCP Load Balancer, or NGINX)

### Resource Specifications

#### Minimum Production Setup
- **CPU**: 8 cores total
- **Memory**: 16GB RAM
- **Storage**: 100GB SSD
- **Network**: 1Gbps

#### Recommended Production Setup
- **CPU**: 24 cores total
- **Memory**: 64GB RAM
- **Storage**: 500GB SSD with backup
- **Network**: 10Gbps

## Environment Configuration

### Required Environment Variables

```bash
# Database Configuration
DATABASE_URL=postgresql+asyncpg://user:password@host:5432/agent_platform
NEO4J_URI=bolt://neo4j:password@host:7687
REDIS_URL=redis://user:password@host:6379/0

# API Keys
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=ant-...
APOLLO_API_KEY=...

# Security
JWT_SECRET=your-256-bit-secret
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30
JWT_REFRESH_TOKEN_EXPIRE_DAYS=30

# Multi-tenancy
TENANT_ISOLATION_ENABLED=true
DEFAULT_TENANT_TIER=starter
MAX_TENANTS_PER_NODE=100

# Billing
STRIPE_PUBLISHABLE_KEY=pk_...
STRIPE_SECRET_KEY=sk_...
STRIPE_WEBHOOK_SECRET=whsec_...

# Monitoring
PROMETHEUS_PORT=9090
GRAFANA_PORT=3000
LOG_LEVEL=INFO
TRACING_ENABLED=true
```

## Deployment Methods

### 1. Docker Compose (Development/Small Production)

```bash
# Clone repository
git clone <repository-url>
cd aichemist-ORChestrator

# Configure environment
cp .env.example .env.production
# Edit .env.production with production values

# Deploy
docker-compose -f docker-compose.prod.yml up -d

# Initialize databases
docker-compose exec api python -m alembic upgrade head
```

### 2. Kubernetes (Recommended Production)

#### Namespace Setup
```bash
kubectl create namespace aichemist-platform
kubectl config set-context --current --namespace=aichemist-platform
```

#### Secrets Configuration
```bash
kubectl create secret generic app-secrets \
  --from-literal=database-url="postgresql+asyncpg://..." \
  --from-literal=neo4j-uri="bolt://..." \
  --from-literal=redis-url="redis://..." \
  --from-literal=jwt-secret="..." \
  --from-literal=openai-api-key="..." \
  --from-literal=stripe-secret-key="..."
```

#### Database Migration
```bash
kubectl run migration --image=aichemist/orchestrator:latest \
  --restart=Never \
  --command -- python -m alembic upgrade head

kubectl wait --for=condition=complete job/migration --timeout=300s
kubectl delete job migration
```

### 3. Helm Chart Deployment

```bash
# Add Helm repository
helm repo add aichemist https://charts.aichemist.com
helm repo update

# Install with custom values
helm install aichemist-platform aichemist/orchestrator \
  --namespace aichemist-platform \
  --create-namespace \
  --values values.production.yaml
```

## Service Configuration

### API Gateway Service

The FastAPI gateway handles all external requests and provides:
- Authentication and authorization
- Request routing to microservices  
- Rate limiting per tenant tier
- Prometheus metrics collection

**Health Check**: `GET /health`
**Metrics**: `GET /metrics`

### Orchestrator Service

LangGraph-based workflow orchestration with:
- Multi-agent coordination
- Tool execution with circuit breakers
- Self-correction and reflection cycles

### Worker Services

Dramatiq workers for background processing:
- Document ingestion and processing
- Knowledge graph updates
- Billing and usage tracking

### Database Services

#### PostgreSQL Configuration
- Enable `pgvector` extension
- Configure connection pooling (100-200 connections)
- Set up read replicas for scaling
- Enable point-in-time recovery

#### Neo4j Configuration
- Install APOC plugin
- Configure multi-database support
- Set up clustering for HA
- Enable query logging

#### Redis Configuration
- Configure persistence (AOF + RDB)
- Set up clustering/sentinel for HA
- Configure memory policies

## Monitoring and Observability

### Prometheus Metrics

Key metrics monitored:
- Request latency (P50, P95, P99)
- Error rates by service
- Resource utilization
- Tenant usage patterns
- Database query performance

### Grafana Dashboards

Pre-configured dashboards for:
- Platform overview
- Service health
- Tenant metrics
- Resource utilization
- Business metrics

### Log Aggregation

Structured JSON logging with:
- Request tracing IDs
- Tenant context
- Error stack traces
- Performance metrics

### Alerting Rules

Critical alerts configured for:
- Service downtime
- High error rates (>5%)
- Resource exhaustion
- Database connectivity issues
- Tenant quota violations

## Security Considerations

### Network Security
- All inter-service communication over TLS
- Network policies restricting pod communication
- External access through load balancer only

### Data Security
- Encryption at rest for all databases
- Row-level security for tenant isolation
- Regular security scans and updates

### Authentication & Authorization
- JWT tokens with short expiration
- Role-based access control (RBAC)
- API key management for service accounts

## Scaling Guidelines

### Horizontal Scaling

#### API Gateway
- Scale based on request volume
- Target: 70% CPU utilization
- Load balancer distributes traffic

#### Workers
- Scale based on queue length
- Monitor job completion rates
- Auto-scaling based on metrics

### Vertical Scaling

#### Database Scaling
- Monitor connection pool usage
- Scale CPU/memory based on query performance
- Consider read replicas for read-heavy workloads

#### Memory Scaling
- Monitor heap usage for LLM processing
- Scale based on concurrent tenant load
- Cache optimization for frequently accessed data

## Backup and Recovery

### Database Backups

#### PostgreSQL
```bash
# Daily full backup
pg_dump -h $DB_HOST -U $DB_USER -d $DB_NAME > backup_$(date +%Y%m%d).sql

# Point-in-time recovery setup
# Configure WAL archiving to S3/GCS
```

#### Neo4j
```bash
# Backup all databases
neo4j-admin database backup --to-path=/backups neo4j
neo4j-admin database backup --to-path=/backups tenant_*
```

### Disaster Recovery
- RTO (Recovery Time Objective): < 4 hours
- RPO (Recovery Point Objective): < 1 hour
- Cross-region replication for critical data
- Automated failover procedures

## Performance Optimization

### Database Optimization
- Index optimization for common queries
- Connection pooling configuration
- Query plan analysis and tuning

### Caching Strategy
- Redis caching for frequently accessed data
- Application-level caching for expensive operations
- CDN for static assets

### Resource Management
- Container resource limits
- JVM tuning for optimal performance
- Memory-mapped file optimization

## Troubleshooting

### Common Issues

#### Service Discovery Problems
```bash
# Check service endpoints
kubectl get endpoints
kubectl describe service api-gateway

# Test connectivity
kubectl run debug --image=busybox -it --rm -- nslookup api-gateway
```

#### Database Connection Issues
```bash
# Check database connectivity
kubectl run postgres-test --image=postgres:14 -it --rm -- \
  psql postgresql://user:pass@postgres:5432/db -c "SELECT 1;"
```

#### Memory Issues
```bash
# Monitor memory usage
kubectl top pods
kubectl describe pod <pod-name>

# Check OOM kills
kubectl get events --field-selector reason=OOMKilling
```

### Debug Mode

Enable debug mode for detailed logging:
```bash
kubectl set env deployment/api-gateway LOG_LEVEL=DEBUG
kubectl rollout restart deployment/api-gateway
```

## Maintenance Procedures

### Rolling Updates
```bash
# Update application version
kubectl set image deployment/api-gateway api-gateway=aichemist/orchestrator:v1.2.0

# Monitor rollout
kubectl rollout status deployment/api-gateway

# Rollback if needed
kubectl rollout undo deployment/api-gateway
```

### Database Maintenance
- Weekly VACUUM operations
- Index rebuilding during low traffic
- Connection pool monitoring and tuning

### Monitoring Maintenance
- Log rotation configuration
- Metric retention policies
- Dashboard updates for new features

## Support and Documentation

### Runbooks
- Service restart procedures
- Escalation procedures for critical alerts
- Performance tuning guidelines

### Documentation
- API documentation: `/docs` endpoint
- Architecture diagrams: `docs/architecture/`
- Troubleshooting guides: `docs/troubleshooting/`

## Contact Information

- **Platform Team**: platform-team@company.com
- **On-Call**: +1-xxx-xxx-xxxx
- **Documentation**: https://docs.aichemist-platform.com
- **Status Page**: https://status.aichemist-platform.com