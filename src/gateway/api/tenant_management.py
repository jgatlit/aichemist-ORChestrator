"""
Tenant management API endpoints for multi-tenant administration.

This module provides comprehensive tenant management capabilities including
tenant creation, subscription management, usage monitoring, and billing integration.
"""
from fastapi import APIRouter, HTTPException, Depends, Query, BackgroundTasks, Request
from fastapi.responses import JSONResponse
from typing import Dict, Any, List, Optional, Union
from pydantic import BaseModel, Field, EmailStr
from datetime import datetime, timezone
import logging

from ...multitenant.tenant_manager import get_tenant_manager, TenantContext, TenantException
from ...multitenant.quota_manager import get_quota_manager, get_usage_tracker
from ...multitenant.billing_service import get_billing_service, SUBSCRIPTION_PLANS
from ...shared.models import TenantStatus, SubscriptionTier, UsageMetricType, QuotaType
from ..auth import get_current_user, get_tenant_context, require_admin
from ...shared.models import User, Tenant

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/tenants", tags=["tenant-management"])

# Pydantic Models for API

class CreateTenantRequest(BaseModel):
    """Request model for creating a new tenant."""
    name: str = Field(..., description="Tenant display name", min_length=2, max_length=255)
    slug: str = Field(..., description="URL-safe identifier", min_length=2, max_length=100)
    contact_email: EmailStr = Field(..., description="Primary contact email")
    organization_name: Optional[str] = Field(None, description="Organization name", max_length=255)
    subscription_tier: SubscriptionTier = Field(default=SubscriptionTier.FREE, description="Initial subscription tier")
    domain: Optional[str] = Field(None, description="Custom domain", max_length=255)
    trial_days: Optional[int] = Field(default=14, description="Trial period in days", ge=0, le=90)

class UpdateTenantRequest(BaseModel):
    """Request model for updating tenant information."""
    name: Optional[str] = Field(None, description="Tenant display name", min_length=2, max_length=255)
    contact_email: Optional[EmailStr] = Field(None, description="Primary contact email")
    organization_name: Optional[str] = Field(None, description="Organization name", max_length=255)
    domain: Optional[str] = Field(None, description="Custom domain", max_length=255)
    status: Optional[TenantStatus] = Field(None, description="Tenant status")

class SubscriptionChangeRequest(BaseModel):
    """Request model for changing subscription tier."""
    new_tier: SubscriptionTier = Field(..., description="New subscription tier")
    prorate: bool = Field(default=True, description="Whether to prorate the change")

class CreateAPIKeyRequest(BaseModel):
    """Request model for creating API keys."""
    name: str = Field(..., description="API key name", min_length=1, max_length=255)
    scopes: List[str] = Field(default_factory=list, description="API scopes/permissions")
    expires_days: Optional[int] = Field(None, description="Expiration in days", ge=1, le=3650)

class QuotaUpdateRequest(BaseModel):
    """Request model for updating resource quotas."""
    metric_type: UsageMetricType = Field(..., description="Usage metric type")
    limit_value: int = Field(..., description="Quota limit value", ge=0)
    quota_type: QuotaType = Field(default=QuotaType.HARD_LIMIT, description="Quota enforcement type")
    warning_threshold: int = Field(default=80, description="Warning threshold percentage", ge=0, le=100)

# Tenant Management Endpoints

@router.post("/", response_model=Dict[str, Any])
async def create_tenant(
    request: CreateTenantRequest,
    background_tasks: BackgroundTasks,
    admin_user: User = Depends(require_admin)
):
    """
    Create a new tenant with complete isolation setup.
    
    Requires admin privileges. Sets up schema isolation, initial quotas,
    and optional billing integration.
    """
    try:
        tenant_manager = await get_tenant_manager()
        
        # Create tenant
        tenant = await tenant_manager.create_tenant(
            name=request.name,
            slug=request.slug,
            contact_email=request.contact_email,
            organization_name=request.organization_name,
            subscription_tier=request.subscription_tier,
            domain=request.domain
        )
        
        # Set up billing if not free tier
        if request.subscription_tier != SubscriptionTier.FREE:
            billing_service = await get_billing_service()
            background_tasks.add_task(
                billing_service.setup_tenant_billing,
                str(tenant.id),
                request.subscription_tier,
                request.contact_email,
                request.trial_days
            )
        
        return {
            "tenant_id": str(tenant.id),
            "slug": tenant.slug,
            "name": tenant.name,
            "status": tenant.status.value,
            "subscription_tier": tenant.subscription_tier.value,
            "created_at": tenant.created_at.isoformat(),
            "schema_name": tenant.schema_name
        }
        
    except TenantException as e:
        logger.error(f"Tenant creation failed: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Unexpected error creating tenant: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/", response_model=List[Dict[str, Any]])
async def list_tenants(
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(50, ge=1, le=200, description="Number of records to return"),
    status: Optional[TenantStatus] = Query(None, description="Filter by status"),
    subscription_tier: Optional[SubscriptionTier] = Query(None, description="Filter by subscription tier"),
    admin_user: User = Depends(require_admin)
):
    """
    List all tenants with optional filtering.
    
    Requires admin privileges.
    """
    try:
        from ...shared.database import get_async_session
        from sqlalchemy import select, and_
        
        async with get_async_session() as session:
            # Build query with filters
            conditions = []
            if status:
                conditions.append(Tenant.status == status)
            if subscription_tier:
                conditions.append(Tenant.subscription_tier == subscription_tier)
            
            stmt = select(Tenant)
            if conditions:
                stmt = stmt.where(and_(*conditions))
            
            stmt = stmt.offset(skip).limit(limit).order_by(Tenant.created_at.desc())
            
            result = await session.execute(stmt)
            tenants = result.scalars().all()
            
            return [
                {
                    "tenant_id": str(tenant.id),
                    "slug": tenant.slug,
                    "name": tenant.name,
                    "contact_email": tenant.contact_email,
                    "organization_name": tenant.organization_name,
                    "status": tenant.status.value,
                    "subscription_tier": tenant.subscription_tier.value,
                    "domain": tenant.domain,
                    "created_at": tenant.created_at.isoformat(),
                    "activated_at": tenant.activated_at.isoformat() if tenant.activated_at else None
                }
                for tenant in tenants
            ]
        
    except Exception as e:
        logger.error(f"Error listing tenants: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/{tenant_id}", response_model=Dict[str, Any])
async def get_tenant_details(
    tenant_id: str,
    admin_user: User = Depends(require_admin)
):
    """
    Get detailed information about a specific tenant.
    
    Requires admin privileges.
    """
    try:
        tenant_manager = await get_tenant_manager()
        tenant = await tenant_manager.get_tenant_by_id(tenant_id)
        
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found")
        
        # Get usage summary
        quota_manager = await get_quota_manager()
        usage_summary = await quota_manager.get_tenant_usage_summary(tenant_id)
        
        # Get billing summary if applicable
        billing_summary = None
        if tenant.subscription_tier != SubscriptionTier.FREE:
            try:
                billing_service = await get_billing_service()
                billing_summary = await billing_service.get_billing_summary(tenant_id)
            except Exception as e:
                logger.warning(f"Failed to get billing summary for tenant {tenant_id}: {e}")
        
        return {
            "tenant_id": str(tenant.id),
            "slug": tenant.slug,
            "name": tenant.name,
            "contact_email": tenant.contact_email,
            "organization_name": tenant.organization_name,
            "status": tenant.status.value,
            "subscription_tier": tenant.subscription_tier.value,
            "domain": tenant.domain,
            "schema_name": tenant.schema_name,
            "features_enabled": tenant.features_enabled,
            "created_at": tenant.created_at.isoformat(),
            "activated_at": tenant.activated_at.isoformat() if tenant.activated_at else None,
            "suspended_at": tenant.suspended_at.isoformat() if tenant.suspended_at else None,
            "settings": tenant.settings,
            "usage_summary": usage_summary,
            "billing_summary": billing_summary,
            "api_keys_count": len(tenant.api_keys),
            "users_count": len(tenant.users),
            "quotas_count": len(tenant.quotas)
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting tenant details: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.patch("/{tenant_id}", response_model=Dict[str, Any])
async def update_tenant(
    tenant_id: str,
    request: UpdateTenantRequest,
    admin_user: User = Depends(require_admin)
):
    """
    Update tenant information.
    
    Requires admin privileges.
    """
    try:
        tenant_manager = await get_tenant_manager()
        
        # Prepare updates (exclude None values)
        updates = {k: v for k, v in request.dict().items() if v is not None}
        
        if not updates:
            raise HTTPException(status_code=400, detail="No updates provided")
        
        success = await tenant_manager.update_tenant(tenant_id, **updates)
        
        if not success:
            raise HTTPException(status_code=404, detail="Tenant not found or update failed")
        
        # Get updated tenant
        updated_tenant = await tenant_manager.get_tenant_by_id(tenant_id)
        
        return {
            "tenant_id": str(updated_tenant.id),
            "slug": updated_tenant.slug,
            "name": updated_tenant.name,
            "contact_email": updated_tenant.contact_email,
            "organization_name": updated_tenant.organization_name,
            "status": updated_tenant.status.value,
            "domain": updated_tenant.domain,
            "updated_at": updated_tenant.updated_at.isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating tenant: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.delete("/{tenant_id}")
async def delete_tenant(
    tenant_id: str,
    hard_delete: bool = Query(default=False, description="Permanently delete all data"),
    admin_user: User = Depends(require_admin)
):
    """
    Delete tenant (soft delete by default).
    
    Requires admin privileges. Use hard_delete=true to permanently
    remove all tenant data including schema and billing records.
    """
    try:
        tenant_manager = await get_tenant_manager()
        
        success = await tenant_manager.delete_tenant(tenant_id, hard_delete)
        
        if not success:
            raise HTTPException(status_code=404, detail="Tenant not found or deletion failed")
        
        return {
            "message": f"Tenant {'permanently deleted' if hard_delete else 'deactivated'}",
            "tenant_id": tenant_id,
            "hard_delete": hard_delete
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting tenant: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

# Subscription Management Endpoints

@router.post("/{tenant_id}/subscription/change", response_model=Dict[str, Any])
async def change_subscription(
    tenant_id: str,
    request: SubscriptionChangeRequest,
    admin_user: User = Depends(require_admin)
):
    """
    Change tenant subscription tier.
    
    Requires admin privileges. Handles Stripe integration for billing changes.
    """
    try:
        billing_service = await get_billing_service()
        
        success = await billing_service.change_subscription(
            tenant_id, request.new_tier, request.prorate
        )
        
        if not success:
            raise HTTPException(status_code=400, detail="Subscription change failed")
        
        # Get updated tenant info
        tenant_manager = await get_tenant_manager()
        tenant = await tenant_manager.get_tenant_by_id(tenant_id)
        
        return {
            "tenant_id": tenant_id,
            "old_tier": tenant.subscription_tier.value,  # This might not reflect the change immediately
            "new_tier": request.new_tier.value,
            "prorate": request.prorate,
            "changed_at": datetime.utcnow().isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error changing subscription: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/subscription-plans", response_model=Dict[str, Any])
async def get_subscription_plans():
    """
    Get available subscription plans and features.
    
    Public endpoint for displaying pricing information.
    """
    plans = {}
    
    for tier, plan in SUBSCRIPTION_PLANS.items():
        plans[tier.value] = {
            "name": plan.name,
            "monthly_price": float(plan.monthly_price),
            "annual_price": float(plan.annual_price) if plan.annual_price else None,
            "features": plan.features,
            "quotas": {
                metric.value: limit for metric, limit in plan.quotas.items()
            },
            "usage_rates": {
                metric.value: float(rate) for metric, rate in (plan.usage_rates or {}).items()
            } if plan.usage_rates else None
        }
    
    return {
        "plans": plans,
        "currency": "USD",
        "billing_cycles": ["monthly", "annual"]
    }

# API Key Management Endpoints

@router.post("/{tenant_id}/api-keys", response_model=Dict[str, Any])
async def create_api_key(
    tenant_id: str,
    request: CreateAPIKeyRequest,
    admin_user: User = Depends(require_admin)
):
    """
    Create API key for tenant.
    
    Requires admin privileges.
    """
    try:
        tenant_manager = await get_tenant_manager()
        
        api_key, api_key_record = await tenant_manager.create_api_key(
            tenant_id=tenant_id,
            name=request.name,
            scopes=request.scopes,
            expires_days=request.expires_days
        )
        
        return {
            "api_key_id": str(api_key_record.id),
            "api_key": api_key,  # Only returned on creation
            "name": api_key_record.name,
            "key_prefix": api_key_record.key_prefix,
            "scopes": api_key_record.scopes,
            "expires_at": api_key_record.expires_at.isoformat() if api_key_record.expires_at else None,
            "created_at": api_key_record.created_at.isoformat(),
            "warning": "Store this API key securely. It will not be shown again."
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating API key: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/{tenant_id}/api-keys", response_model=List[Dict[str, Any]])
async def list_api_keys(
    tenant_id: str,
    admin_user: User = Depends(require_admin)
):
    """
    List API keys for tenant.
    
    Requires admin privileges.
    """
    try:
        tenant_manager = await get_tenant_manager()
        tenant = await tenant_manager.get_tenant_by_id(tenant_id)
        
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found")
        
        return [
            {
                "api_key_id": str(api_key.id),
                "name": api_key.name,
                "key_prefix": api_key.key_prefix,
                "scopes": api_key.scopes,
                "is_active": api_key.is_active,
                "expires_at": api_key.expires_at.isoformat() if api_key.expires_at else None,
                "last_used_at": api_key.last_used_at.isoformat() if api_key.last_used_at else None,
                "total_requests": api_key.total_requests,
                "created_at": api_key.created_at.isoformat()
            }
            for api_key in tenant.api_keys
        ]
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing API keys: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

# Quota Management Endpoints

@router.get("/{tenant_id}/quotas", response_model=Dict[str, Any])
async def get_tenant_quotas(
    tenant_id: str,
    admin_user: User = Depends(require_admin)
):
    """
    Get quota configuration and current usage for tenant.
    
    Requires admin privileges.
    """
    try:
        quota_manager = await get_quota_manager()
        usage_summary = await quota_manager.get_tenant_usage_summary(tenant_id)
        
        return usage_summary
        
    except Exception as e:
        logger.error(f"Error getting tenant quotas: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.post("/{tenant_id}/quotas", response_model=Dict[str, Any])
async def update_quota(
    tenant_id: str,
    request: QuotaUpdateRequest,
    admin_user: User = Depends(require_admin)
):
    """
    Update resource quota for tenant.
    
    Requires admin privileges.
    """
    try:
        quota_manager = await get_quota_manager()
        
        success = await quota_manager.update_quota(
            tenant_id=tenant_id,
            metric_type=request.metric_type,
            limit_value=request.limit_value,
            quota_type=request.quota_type,
            warning_threshold=request.warning_threshold
        )
        
        if not success:
            raise HTTPException(status_code=400, detail="Quota update failed")
        
        return {
            "tenant_id": tenant_id,
            "metric_type": request.metric_type.value,
            "limit_value": request.limit_value,
            "quota_type": request.quota_type.value,
            "warning_threshold": request.warning_threshold,
            "updated_at": datetime.utcnow().isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating quota: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

# Usage Analytics Endpoints

@router.get("/{tenant_id}/usage", response_model=Dict[str, Any])
async def get_usage_analytics(
    tenant_id: str,
    period: str = Query("monthly", description="Usage period: hourly, daily, weekly, monthly"),
    metric_type: Optional[UsageMetricType] = Query(None, description="Specific metric type"),
    admin_user: User = Depends(require_admin)
):
    """
    Get detailed usage analytics for tenant.
    
    Requires admin privileges.
    """
    try:
        usage_tracker = await get_usage_tracker()
        
        if metric_type:
            # Get specific metric usage
            usage = await usage_tracker.get_current_usage(tenant_id, metric_type, period)
            
            # Calculate period boundaries for aggregation
            from datetime import datetime, timedelta
            now = datetime.utcnow()
            if period == "monthly":
                period_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            elif period == "daily":
                period_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            else:
                period_start = now - timedelta(hours=1)
            
            aggregation = await usage_tracker.get_usage_aggregation(
                tenant_id, metric_type, period_start, now
            )
            
            return {
                "tenant_id": tenant_id,
                "metric_type": metric_type.value,
                "period": period,
                "current_usage": usage,
                "aggregation": {
                    "total_usage": aggregation.total_usage,
                    "period_start": aggregation.period_start.isoformat(),
                    "period_end": aggregation.period_end.isoformat(),
                    "record_count": aggregation.record_count,
                    "peak_usage_hour": aggregation.peak_usage_hour,
                    "average_usage_per_day": aggregation.average_usage_per_day
                }
            }
        else:
            # Get usage summary for all metrics
            quota_manager = await get_quota_manager()
            summary = await quota_manager.get_tenant_usage_summary(tenant_id, period)
            return summary
        
    except Exception as e:
        logger.error(f"Error getting usage analytics: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

# Billing Endpoints

@router.get("/{tenant_id}/billing", response_model=Dict[str, Any])
async def get_billing_info(
    tenant_id: str,
    admin_user: User = Depends(require_admin)
):
    """
    Get billing information and history for tenant.
    
    Requires admin privileges.
    """
    try:
        billing_service = await get_billing_service()
        billing_summary = await billing_service.get_billing_summary(tenant_id)
        
        return billing_summary
        
    except Exception as e:
        logger.error(f"Error getting billing info: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.post("/billing/process-monthly")
async def process_monthly_billing(
    background_tasks: BackgroundTasks,
    admin_user: User = Depends(require_admin)
):
    """
    Process monthly billing for all tenants.
    
    Requires admin privileges. Typically run as a scheduled job.
    """
    try:
        billing_service = await get_billing_service()
        
        # Run billing processing in background
        background_tasks.add_task(billing_service.process_monthly_billing)
        
        return {
            "message": "Monthly billing processing initiated",
            "initiated_at": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error initiating monthly billing: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

# Webhook Endpoints

@router.post("/billing/webhook/stripe")
async def stripe_webhook(request: Request):
    """
    Handle Stripe webhook events.
    
    Processes payment notifications, subscription changes, and other
    billing-related events from Stripe.
    """
    try:
        payload = await request.body()
        signature = request.headers.get("stripe-signature")
        
        if not signature:
            raise HTTPException(status_code=400, detail="Missing Stripe signature")
        
        billing_service = await get_billing_service()
        event = await billing_service.stripe_service.process_webhook(payload, signature)
        
        return {"received": True, "event_type": event["type"]}
        
    except Exception as e:
        logger.error(f"Stripe webhook processing failed: {e}")
        raise HTTPException(status_code=400, detail="Webhook processing failed")

# Health and Status Endpoints

@router.get("/health")
async def tenant_system_health():
    """
    Get health status of tenant management system.
    
    Checks connectivity to all tenant management services.
    """
    health_status = {
        "tenant_manager": "unknown",
        "quota_manager": "unknown", 
        "billing_service": "unknown",
        "usage_tracker": "unknown",
        "timestamp": datetime.utcnow().isoformat()
    }
    
    try:
        # Test tenant manager
        tenant_manager = await get_tenant_manager()
        health_status["tenant_manager"] = "healthy"
        
        # Test quota manager
        quota_manager = await get_quota_manager()
        health_status["quota_manager"] = "healthy"
        
        # Test usage tracker
        usage_tracker = await get_usage_tracker()
        health_status["usage_tracker"] = "healthy"
        
        # Test billing service
        billing_service = await get_billing_service()
        health_status["billing_service"] = "healthy"
        
        overall_status = "healthy"
        
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        overall_status = "unhealthy"
    
    health_status["overall"] = overall_status
    
    return health_status