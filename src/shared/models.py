"""
SQLAlchemy models for multi-tenant architecture with comprehensive tenant isolation.

This module implements a robust multi-tenant system with schema-based separation,
row-level security, resource quotas, and usage tracking.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List
from decimal import Decimal

from sqlalchemy import (
    Column, String, Integer, DateTime, Boolean, Text, JSON, 
    ForeignKey, Index, UniqueConstraint, CheckConstraint,
    Numeric, BigInteger, Float, Enum as SQLEnum
)
from sqlalchemy.dialects.postgresql import UUID, ARRAY
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship, validates
from sqlalchemy.sql import func
from sqlalchemy.ext.hybrid import hybrid_property
from enum import Enum as PyEnum

Base = declarative_base()

class TenantStatus(PyEnum):
    """Tenant status enumeration."""
    ACTIVE = "active"
    SUSPENDED = "suspended"
    PENDING = "pending"
    DEACTIVATED = "deactivated"

class SubscriptionTier(PyEnum):
    """Subscription tier levels."""
    FREE = "free"
    BASIC = "basic"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"
    CUSTOM = "custom"

class UsageMetricType(PyEnum):
    """Types of usage metrics."""
    API_CALLS = "api_calls"
    DOCUMENTS_PROCESSED = "documents_processed"
    STORAGE_MB = "storage_mb"
    COMPUTE_MINUTES = "compute_minutes"
    GRAPH_QUERIES = "graph_queries"
    EMBEDDING_TOKENS = "embedding_tokens"
    LLM_TOKENS = "llm_tokens"

class QuotaType(PyEnum):
    """Types of resource quotas."""
    HARD_LIMIT = "hard_limit"          # Strict enforcement
    SOFT_LIMIT = "soft_limit"          # Warning threshold
    BURST_LIMIT = "burst_limit"        # Temporary overage allowed

class Tenant(Base):
    """
    Main tenant model with comprehensive multi-tenancy support.
    
    Implements schema-based isolation with row-level security policies.
    """
    __tablename__ = "tenants"
    
    # Primary identification
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    slug = Column(String(100), nullable=False, unique=True, index=True)
    
    # Status and subscription
    status = Column(SQLEnum(TenantStatus), nullable=False, default=TenantStatus.PENDING)
    subscription_tier = Column(SQLEnum(SubscriptionTier), nullable=False, default=SubscriptionTier.FREE)
    
    # Contact and organization info
    contact_email = Column(String(255), nullable=False)
    organization_name = Column(String(255))
    domain = Column(String(255))  # For domain-based tenant identification
    
    # Database schema isolation
    schema_name = Column(String(100), nullable=False, unique=True)
    database_url = Column(String(500))  # Optional separate database
    
    # Timestamps and metadata
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=func.now(), onupdate=func.now())
    activated_at = Column(DateTime(timezone=True))
    suspended_at = Column(DateTime(timezone=True))
    
    # Configuration and settings
    settings = Column(JSON, default={})
    features_enabled = Column(ARRAY(String), default=[])
    
    # Security and access control
    api_keys = relationship("TenantAPIKey", back_populates="tenant", cascade="all, delete-orphan")
    users = relationship("TenantUser", back_populates="tenant", cascade="all, delete-orphan")
    quotas = relationship("ResourceQuota", back_populates="tenant", cascade="all, delete-orphan")
    usage_records = relationship("UsageRecord", back_populates="tenant", cascade="all, delete-orphan")
    
    # Indexes for performance
    __table_args__ = (
        Index('ix_tenants_status', 'status'),
        Index('ix_tenants_tier', 'subscription_tier'),
        Index('ix_tenants_domain', 'domain'),
        Index('ix_tenants_created', 'created_at'),
    )
    
    @validates('slug')
    def validate_slug(self, key, slug):
        """Validate tenant slug format."""
        import re
        if not re.match(r'^[a-z0-9][a-z0-9-]*[a-z0-9]$', slug) and len(slug) > 2:
            raise ValueError("Slug must contain only lowercase letters, numbers, and hyphens")
        return slug
    
    @hybrid_property
    def is_active(self):
        """Check if tenant is active."""
        return self.status == TenantStatus.ACTIVE
    
    def get_quota(self, metric_type: UsageMetricType) -> Optional['ResourceQuota']:
        """Get quota for specific metric type."""
        return next((q for q in self.quotas if q.metric_type == metric_type), None)
    
    def get_current_usage(self, metric_type: UsageMetricType, period: str = "monthly") -> int:
        """Get current usage for metric type in specified period."""
        # This would be implemented with aggregation queries
        # For now, return 0 as placeholder
        return 0

class TenantUser(Base):
    """
    Users associated with tenants for access control and permission management.
    """
    __tablename__ = "tenant_users"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    
    # User identification
    email = Column(String(255), nullable=False)
    name = Column(String(255), nullable=False)
    
    # Authentication
    password_hash = Column(String(255))  # Optional - could use external auth
    is_active = Column(Boolean, default=True)
    is_admin = Column(Boolean, default=False)
    
    # Permissions and roles
    roles = Column(ARRAY(String), default=[])
    permissions = Column(JSON, default={})
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    last_login_at = Column(DateTime(timezone=True))
    
    # Relationships
    tenant = relationship("Tenant", back_populates="users")
    
    # Unique constraint for email per tenant
    __table_args__ = (
        UniqueConstraint('tenant_id', 'email', name='uq_tenant_user_email'),
        Index('ix_tenant_users_tenant', 'tenant_id'),
        Index('ix_tenant_users_email', 'email'),
    )

class TenantAPIKey(Base):
    """
    API keys for tenant authentication and access control.
    """
    __tablename__ = "tenant_api_keys"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    
    # Key identification
    name = Column(String(255), nullable=False)
    key_hash = Column(String(255), nullable=False, unique=True)
    key_prefix = Column(String(20), nullable=False)  # For identification in logs
    
    # Permissions and restrictions
    scopes = Column(ARRAY(String), default=[])  # API scopes/permissions
    rate_limit_per_minute = Column(Integer, default=60)
    rate_limit_per_hour = Column(Integer, default=1000)
    
    # Status and lifecycle
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    expires_at = Column(DateTime(timezone=True))
    last_used_at = Column(DateTime(timezone=True))
    
    # Usage tracking
    total_requests = Column(BigInteger, default=0)
    
    # Relationships
    tenant = relationship("Tenant", back_populates="api_keys")
    
    __table_args__ = (
        Index('ix_api_keys_tenant', 'tenant_id'),
        Index('ix_api_keys_prefix', 'key_prefix'),
        Index('ix_api_keys_active', 'is_active'),
    )

class ResourceQuota(Base):
    """
    Resource quotas and limits for tenant isolation and billing.
    """
    __tablename__ = "resource_quotas"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    
    # Quota specification
    metric_type = Column(SQLEnum(UsageMetricType), nullable=False)
    quota_type = Column(SQLEnum(QuotaType), nullable=False, default=QuotaType.HARD_LIMIT)
    
    # Limits and thresholds
    limit_value = Column(BigInteger, nullable=False)
    warning_threshold = Column(Integer, default=80)  # Percentage
    burst_limit = Column(BigInteger)  # For burst quotas
    
    # Time period for quota reset
    reset_period = Column(String(20), default="monthly")  # daily, weekly, monthly, yearly
    reset_day = Column(Integer, default=1)  # Day of month/week for reset
    
    # Status and enforcement
    is_active = Column(Boolean, default=True)
    enforce_limit = Column(Boolean, default=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=func.now(), onupdate=func.now())
    last_reset_at = Column(DateTime(timezone=True))
    next_reset_at = Column(DateTime(timezone=True))
    
    # Relationships
    tenant = relationship("Tenant", back_populates="quotas")
    
    __table_args__ = (
        UniqueConstraint('tenant_id', 'metric_type', 'quota_type', name='uq_tenant_quota_metric'),
        Index('ix_quotas_tenant', 'tenant_id'),
        Index('ix_quotas_metric', 'metric_type'),
        Index('ix_quotas_active', 'is_active'),
    )

class UsageRecord(Base):
    """
    Usage tracking for billing and quota enforcement.
    """
    __tablename__ = "usage_records"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    
    # Usage details
    metric_type = Column(SQLEnum(UsageMetricType), nullable=False)
    quantity = Column(BigInteger, nullable=False)
    
    # Contextual information
    resource_id = Column(String(255))  # ID of the resource being used
    operation = Column(String(100))    # Type of operation
    metadata = Column(JSON, default={})
    
    # Timestamps
    recorded_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    
    # Aggregation period (for pre-aggregated records)
    aggregation_period = Column(String(20))  # hour, day, week, month
    period_start = Column(DateTime(timezone=True))
    period_end = Column(DateTime(timezone=True))
    
    # Relationships
    tenant = relationship("Tenant", back_populates="usage_records")
    
    # Partitioning and indexing for performance
    __table_args__ = (
        Index('ix_usage_tenant_metric', 'tenant_id', 'metric_type'),
        Index('ix_usage_recorded', 'recorded_at'),
        Index('ix_usage_period', 'aggregation_period', 'period_start'),
        # PostgreSQL partitioning would be configured at database level
    )

class TenantSchema(Base):
    """
    Schema management for tenant isolation.
    """
    __tablename__ = "tenant_schemas"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    
    # Schema details
    schema_name = Column(String(100), nullable=False, unique=True)
    database_name = Column(String(100))  # If using separate databases
    
    # Schema status
    is_active = Column(Boolean, default=True)
    is_initialized = Column(Boolean, default=False)
    
    # Migration tracking
    current_version = Column(String(50))
    last_migration_at = Column(DateTime(timezone=True))
    
    # Resource allocation
    max_connections = Column(Integer, default=10)
    storage_quota_mb = Column(BigInteger, default=1024)  # 1GB default
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=func.now(), onupdate=func.now())
    
    __table_args__ = (
        Index('ix_schemas_tenant', 'tenant_id'),
        Index('ix_schemas_name', 'schema_name'),
        Index('ix_schemas_active', 'is_active'),
    )

class TenantConfiguration(Base):
    """
    Tenant-specific configuration and feature flags.
    """
    __tablename__ = "tenant_configurations"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    
    # Configuration
    config_key = Column(String(255), nullable=False)
    config_value = Column(JSON)
    data_type = Column(String(50), default="json")  # json, string, number, boolean
    
    # Metadata
    description = Column(Text)
    is_sensitive = Column(Boolean, default=False)  # For secrets/credentials
    is_readonly = Column(Boolean, default=False)   # System-managed configs
    
    # Validation
    validation_schema = Column(JSON)  # JSON schema for validation
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=func.now(), onupdate=func.now())
    
    __table_args__ = (
        UniqueConstraint('tenant_id', 'config_key', name='uq_tenant_config_key'),
        Index('ix_config_tenant', 'tenant_id'),
        Index('ix_config_key', 'config_key'),
    )

class BillingAccount(Base):
    """
    Billing and payment information for tenants.
    """
    __tablename__ = "billing_accounts"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    
    # Billing details
    external_account_id = Column(String(255))  # Stripe customer ID, etc.
    billing_email = Column(String(255), nullable=False)
    
    # Payment method
    payment_method_id = Column(String(255))
    payment_method_type = Column(String(50))  # card, bank_transfer, etc.
    
    # Billing cycle
    billing_cycle = Column(String(20), default="monthly")  # monthly, yearly
    billing_day = Column(Integer, default=1)  # Day of month for billing
    
    # Status
    is_active = Column(Boolean, default=True)
    payment_failed = Column(Boolean, default=False)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=func.now(), onupdate=func.now())
    last_payment_at = Column(DateTime(timezone=True))
    next_payment_at = Column(DateTime(timezone=True))
    
    __table_args__ = (
        Index('ix_billing_tenant', 'tenant_id'),
        Index('ix_billing_external', 'external_account_id'),
        Index('ix_billing_active', 'is_active'),
    )

class Invoice(Base):
    """
    Invoice records for tenant billing.
    """
    __tablename__ = "invoices"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    
    # Invoice details
    invoice_number = Column(String(100), nullable=False, unique=True)
    external_invoice_id = Column(String(255))  # External billing system ID
    
    # Financial details
    subtotal = Column(Numeric(10, 2), nullable=False)
    tax_amount = Column(Numeric(10, 2), default=0.00)
    total_amount = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(3), default="USD")
    
    # Billing period
    period_start = Column(DateTime(timezone=True), nullable=False)
    period_end = Column(DateTime(timezone=True), nullable=False)
    
    # Status
    status = Column(String(50), default="pending")  # pending, paid, failed, cancelled
    payment_method = Column(String(50))
    
    # Usage breakdown
    line_items = Column(JSON, default=[])  # Detailed usage charges
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    due_date = Column(DateTime(timezone=True), nullable=False)
    paid_at = Column(DateTime(timezone=True))
    
    __table_args__ = (
        Index('ix_invoices_tenant', 'tenant_id'),
        Index('ix_invoices_number', 'invoice_number'),
        Index('ix_invoices_status', 'status'),
        Index('ix_invoices_period', 'period_start', 'period_end'),
    )

class AuditLog(Base):
    """
    Audit trail for tenant actions and system events.
    """
    __tablename__ = "audit_logs"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    
    # Event details
    event_type = Column(String(100), nullable=False)
    resource_type = Column(String(100))
    resource_id = Column(String(255))
    
    # Actor information
    actor_type = Column(String(50), nullable=False)  # user, system, api_key
    actor_id = Column(String(255))
    actor_email = Column(String(255))
    
    # Event data
    action = Column(String(100), nullable=False)
    changes = Column(JSON, default={})  # Before/after values
    metadata = Column(JSON, default={})
    
    # Context
    ip_address = Column(String(45))  # IPv6 compatible
    user_agent = Column(Text)
    api_key_id = Column(UUID(as_uuid=True))
    
    # Timestamp
    occurred_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    
    __table_args__ = (
        Index('ix_audit_tenant', 'tenant_id'),
        Index('ix_audit_event', 'event_type'),
        Index('ix_audit_resource', 'resource_type', 'resource_id'),
        Index('ix_audit_occurred', 'occurred_at'),
        Index('ix_audit_actor', 'actor_type', 'actor_id'),
    )

class FeatureFlag(Base):
    """
    Feature flags for tenant-specific functionality.
    """
    __tablename__ = "feature_flags"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    
    # Feature details
    feature_key = Column(String(255), nullable=False)
    is_enabled = Column(Boolean, default=False)
    
    # Targeting and conditions
    conditions = Column(JSON, default={})  # Targeting rules
    rollout_percentage = Column(Integer, default=0)  # 0-100 for gradual rollout
    
    # Metadata
    description = Column(Text)
    tags = Column(ARRAY(String), default=[])
    
    # Lifecycle
    is_permanent = Column(Boolean, default=False)  # Permanent features vs experiments
    created_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=func.now(), onupdate=func.now())
    expires_at = Column(DateTime(timezone=True))
    
    __table_args__ = (
        UniqueConstraint('tenant_id', 'feature_key', name='uq_tenant_feature_key'),
        Index('ix_features_tenant', 'tenant_id'),
        Index('ix_features_key', 'feature_key'),
        Index('ix_features_enabled', 'is_enabled'),
    )

# Row-Level Security (RLS) policies would be created at the database level
# Example SQL for enabling RLS:
"""
-- Enable RLS on tenant-specific tables
ALTER TABLE tenant_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE usage_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE resource_quotas ENABLE ROW LEVEL SECURITY;

-- Create RLS policies
CREATE POLICY tenant_isolation ON tenant_users 
  FOR ALL TO application_role 
  USING (tenant_id = current_setting('app.current_tenant_id')::uuid);

CREATE POLICY tenant_isolation ON usage_records 
  FOR ALL TO application_role 
  USING (tenant_id = current_setting('app.current_tenant_id')::uuid);
"""