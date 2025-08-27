"""
Billing service with Stripe integration for subscription management and usage-based billing.

This module provides comprehensive billing capabilities including subscription management,
usage-based billing, invoice generation, and payment processing through Stripe.
"""
import asyncio
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import hmac

import stripe
from stripe import PaymentIntent, Subscription, Customer, Invoice as StripeInvoice
from stripe.error import StripeError

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, and_
from sqlalchemy.orm import selectinload

from ..shared.models import (
    Tenant, BillingAccount, Invoice, UsageRecord, ResourceQuota,
    SubscriptionTier, UsageMetricType
)
from ..shared.database import get_async_session
from ..shared.config import settings
from ..shared.logging import get_logger
from ..shared.exceptions import PlatformException
from .quota_manager import get_usage_tracker, UsageAggregation

logger = get_logger(__name__)

class BillingException(PlatformException):
    """Exception for billing operations."""
    pass

@dataclass
class SubscriptionPlan:
    """Subscription plan configuration."""
    tier: SubscriptionTier
    stripe_price_id: str
    name: str
    monthly_price: Decimal
    annual_price: Optional[Decimal]
    features: List[str]
    quotas: Dict[UsageMetricType, int]
    usage_rates: Dict[UsageMetricType, Decimal] = None  # Cost per unit over quota

# Subscription plan configurations
SUBSCRIPTION_PLANS = {
    SubscriptionTier.FREE: SubscriptionPlan(
        tier=SubscriptionTier.FREE,
        stripe_price_id="price_free",  # Placeholder - Free tier handled separately
        name="Free",
        monthly_price=Decimal("0.00"),
        annual_price=None,
        features=["Basic RAG", "Limited API calls", "Community support"],
        quotas={
            UsageMetricType.API_CALLS: 1000,
            UsageMetricType.DOCUMENTS_PROCESSED: 10,
            UsageMetricType.STORAGE_MB: 100,
            UsageMetricType.COMPUTE_MINUTES: 60
        }
    ),
    SubscriptionTier.BASIC: SubscriptionPlan(
        tier=SubscriptionTier.BASIC,
        stripe_price_id="price_basic_monthly",  # Configure in Stripe Dashboard
        name="Basic",
        monthly_price=Decimal("29.00"),
        annual_price=Decimal("290.00"),
        features=["Enhanced RAG", "GraphRAG", "Email support", "API access"],
        quotas={
            UsageMetricType.API_CALLS: 10000,
            UsageMetricType.DOCUMENTS_PROCESSED: 100,
            UsageMetricType.STORAGE_MB: 1000,
            UsageMetricType.COMPUTE_MINUTES: 600
        },
        usage_rates={
            UsageMetricType.API_CALLS: Decimal("0.001"),  # $0.001 per API call over quota
            UsageMetricType.DOCUMENTS_PROCESSED: Decimal("0.10"),  # $0.10 per document
            UsageMetricType.STORAGE_MB: Decimal("0.01"),  # $0.01 per MB
            UsageMetricType.COMPUTE_MINUTES: Decimal("0.05")  # $0.05 per minute
        }
    ),
    SubscriptionTier.PROFESSIONAL: SubscriptionPlan(
        tier=SubscriptionTier.PROFESSIONAL,
        stripe_price_id="price_pro_monthly",
        name="Professional",
        monthly_price=Decimal("99.00"),
        annual_price=Decimal("990.00"),
        features=[
            "Advanced GraphRAG", "Multi-agent workflows", "Priority support",
            "Advanced analytics", "Team collaboration"
        ],
        quotas={
            UsageMetricType.API_CALLS: 100000,
            UsageMetricType.DOCUMENTS_PROCESSED: 1000,
            UsageMetricType.STORAGE_MB: 10000,
            UsageMetricType.COMPUTE_MINUTES: 3600
        },
        usage_rates={
            UsageMetricType.API_CALLS: Decimal("0.0008"),
            UsageMetricType.DOCUMENTS_PROCESSED: Decimal("0.08"),
            UsageMetricType.STORAGE_MB: Decimal("0.008"),
            UsageMetricType.COMPUTE_MINUTES: Decimal("0.04")
        }
    ),
    SubscriptionTier.ENTERPRISE: SubscriptionPlan(
        tier=SubscriptionTier.ENTERPRISE,
        stripe_price_id="price_enterprise_monthly",
        name="Enterprise",
        monthly_price=Decimal("299.00"),
        annual_price=Decimal("2990.00"),
        features=[
            "Unlimited GraphRAG", "Custom agents", "24/7 support",
            "On-premise deployment", "Custom integrations", "SLA guarantees"
        ],
        quotas={
            UsageMetricType.API_CALLS: 1000000,
            UsageMetricType.DOCUMENTS_PROCESSED: 10000,
            UsageMetricType.STORAGE_MB: 100000,
            UsageMetricType.COMPUTE_MINUTES: 36000
        },
        usage_rates={
            UsageMetricType.API_CALLS: Decimal("0.0005"),
            UsageMetricType.DOCUMENTS_PROCESSED: Decimal("0.05"),
            UsageMetricType.STORAGE_MB: Decimal("0.005"),
            UsageMetricType.COMPUTE_MINUTES: Decimal("0.03")
        }
    )
}

class StripeService:
    """
    Stripe integration service for payment processing and subscription management.
    
    Handles all interactions with Stripe API including customer management,
    subscriptions, invoicing, and webhook processing.
    """
    
    def __init__(self):
        # Initialize Stripe with API key from settings
        stripe.api_key = settings.stripe_secret_key
        self.webhook_secret = settings.stripe_webhook_secret
        
        # Test the connection
        try:
            stripe.Account.retrieve()
            logger.info("Stripe API connection established")
        except StripeError as e:
            logger.error(f"Failed to connect to Stripe API: {e}")
    
    async def create_customer(self, 
                             tenant: Tenant,
                             email: Optional[str] = None,
                             name: Optional[str] = None) -> Customer:
        """
        Create Stripe customer for tenant.
        
        Args:
            tenant: Tenant instance
            email: Customer email (defaults to tenant contact email)
            name: Customer name (defaults to tenant name)
            
        Returns:
            Stripe Customer object
        """
        try:
            customer = await asyncio.to_thread(
                stripe.Customer.create,
                email=email or tenant.contact_email,
                name=name or tenant.name,
                description=f"Tenant: {tenant.slug}",
                metadata={
                    "tenant_id": str(tenant.id),
                    "tenant_slug": tenant.slug,
                    "organization": tenant.organization_name or ""
                }
            )
            
            logger.info(f"Created Stripe customer {customer.id} for tenant {tenant.slug}")
            return customer
            
        except StripeError as e:
            logger.error(f"Failed to create Stripe customer for tenant {tenant.slug}: {e}")
            raise BillingException("CustomerCreationFailed", str(e))
    
    async def create_subscription(self,
                                 customer_id: str,
                                 price_id: str,
                                 trial_days: Optional[int] = None) -> Subscription:
        """
        Create subscription for customer.
        
        Args:
            customer_id: Stripe customer ID
            price_id: Stripe price ID
            trial_days: Optional trial period in days
            
        Returns:
            Stripe Subscription object
        """
        try:
            subscription_data = {
                "customer": customer_id,
                "items": [{"price": price_id}],
                "payment_behavior": "default_incomplete",
                "payment_settings": {"save_default_payment_method": "on_subscription"},
                "expand": ["latest_invoice.payment_intent"]
            }
            
            if trial_days:
                subscription_data["trial_period_days"] = trial_days
            
            subscription = await asyncio.to_thread(
                stripe.Subscription.create,
                **subscription_data
            )
            
            logger.info(f"Created subscription {subscription.id} for customer {customer_id}")
            return subscription
            
        except StripeError as e:
            logger.error(f"Failed to create subscription: {e}")
            raise BillingException("SubscriptionCreationFailed", str(e))
    
    async def create_usage_record(self,
                                 subscription_item_id: str,
                                 quantity: int,
                                 timestamp: Optional[datetime] = None,
                                 action: str = "increment") -> Dict[str, Any]:
        """
        Create usage record for metered billing.
        
        Args:
            subscription_item_id: Stripe subscription item ID
            quantity: Usage quantity
            timestamp: Usage timestamp (defaults to now)
            action: Usage action (increment, set)
            
        Returns:
            Usage record response
        """
        try:
            usage_record = await asyncio.to_thread(
                stripe.SubscriptionItem.create_usage_record,
                subscription_item_id,
                quantity=quantity,
                timestamp=int((timestamp or datetime.utcnow()).timestamp()),
                action=action
            )
            
            return usage_record
            
        except StripeError as e:
            logger.error(f"Failed to create usage record: {e}")
            raise BillingException("UsageRecordFailed", str(e))
    
    async def retrieve_upcoming_invoice(self, customer_id: str) -> Dict[str, Any]:
        """Retrieve upcoming invoice preview for customer."""
        try:
            invoice = await asyncio.to_thread(
                stripe.Invoice.upcoming,
                customer=customer_id
            )
            
            return {
                "subtotal": invoice.subtotal / 100,  # Convert from cents
                "total": invoice.total / 100,
                "tax": invoice.tax / 100 if invoice.tax else 0,
                "period_start": datetime.fromtimestamp(invoice.period_start),
                "period_end": datetime.fromtimestamp(invoice.period_end),
                "lines": [
                    {
                        "description": line.description,
                        "amount": line.amount / 100,
                        "quantity": line.quantity,
                        "period": {
                            "start": datetime.fromtimestamp(line.period.start),
                            "end": datetime.fromtimestamp(line.period.end)
                        }
                    }
                    for line in invoice.lines.data
                ]
            }
            
        except StripeError as e:
            logger.error(f"Failed to retrieve upcoming invoice: {e}")
            raise BillingException("InvoiceRetrievalFailed", str(e))
    
    async def process_webhook(self, payload: bytes, signature: str) -> Dict[str, Any]:
        """
        Process Stripe webhook event.
        
        Args:
            payload: Raw webhook payload
            signature: Stripe signature header
            
        Returns:
            Webhook event data
        """
        try:
            event = stripe.Webhook.construct_event(
                payload, signature, self.webhook_secret
            )
            
            logger.info(f"Processing Stripe webhook: {event['type']}")
            
            # Handle different event types
            if event["type"] == "invoice.payment_succeeded":
                await self._handle_payment_succeeded(event["data"]["object"])
            elif event["type"] == "invoice.payment_failed":
                await self._handle_payment_failed(event["data"]["object"])
            elif event["type"] == "customer.subscription.updated":
                await self._handle_subscription_updated(event["data"]["object"])
            elif event["type"] == "customer.subscription.deleted":
                await self._handle_subscription_cancelled(event["data"]["object"])
            
            return event
            
        except ValueError as e:
            logger.error(f"Invalid webhook payload: {e}")
            raise BillingException("InvalidWebhook", "Invalid webhook payload")
        except stripe.error.SignatureVerificationError as e:
            logger.error(f"Webhook signature verification failed: {e}")
            raise BillingException("WebhookVerificationFailed", "Signature verification failed")
    
    async def _handle_payment_succeeded(self, invoice: Dict[str, Any]):
        """Handle successful payment webhook."""
        customer_id = invoice["customer"]
        invoice_id = invoice["id"]
        
        # Update our invoice record
        async with get_async_session() as session:
            stmt = (
                select(Invoice)
                .where(Invoice.external_invoice_id == invoice_id)
            )
            
            result = await session.execute(stmt)
            db_invoice = result.scalar_one_or_none()
            
            if db_invoice:
                db_invoice.status = "paid"
                db_invoice.paid_at = datetime.utcnow()
                await session.commit()
                
                logger.info(f"Marked invoice {invoice_id} as paid")
    
    async def _handle_payment_failed(self, invoice: Dict[str, Any]):
        """Handle failed payment webhook."""
        customer_id = invoice["customer"]
        invoice_id = invoice["id"]
        
        # Update invoice and tenant status
        async with get_async_session() as session:
            stmt = (
                select(Invoice)
                .options(selectinload(Invoice.tenant))
                .where(Invoice.external_invoice_id == invoice_id)
            )
            
            result = await session.execute(stmt)
            db_invoice = result.scalar_one_or_none()
            
            if db_invoice and db_invoice.tenant:
                db_invoice.status = "failed"
                
                # Update billing account
                billing_stmt = (
                    select(BillingAccount)
                    .where(BillingAccount.tenant_id == db_invoice.tenant_id)
                )
                
                billing_result = await session.execute(billing_stmt)
                billing_account = billing_result.scalar_one_or_none()
                
                if billing_account:
                    billing_account.payment_failed = True
                
                await session.commit()
                
                logger.warning(f"Payment failed for invoice {invoice_id}")
    
    async def _handle_subscription_updated(self, subscription: Dict[str, Any]):
        """Handle subscription update webhook."""
        customer_id = subscription["customer"]
        subscription_id = subscription["id"]
        status = subscription["status"]
        
        # Update tenant subscription status based on Stripe subscription
        async with get_async_session() as session:
            # Find tenant by Stripe customer ID
            billing_stmt = (
                select(BillingAccount)
                .options(selectinload(BillingAccount.tenant))
                .where(BillingAccount.external_account_id == customer_id)
            )
            
            result = await session.execute(billing_stmt)
            billing_account = result.scalar_one_or_none()
            
            if billing_account and billing_account.tenant:
                tenant = billing_account.tenant
                
                # Update tenant status based on subscription status
                if status == "active":
                    tenant.status = "active"
                elif status in ["past_due", "unpaid"]:
                    # Don't immediately suspend, allow grace period
                    pass
                elif status in ["canceled", "incomplete_expired"]:
                    tenant.status = "suspended"
                
                await session.commit()
                
                logger.info(f"Updated tenant {tenant.slug} based on subscription {subscription_id}")
    
    async def _handle_subscription_cancelled(self, subscription: Dict[str, Any]):
        """Handle subscription cancellation webhook."""
        await self._handle_subscription_updated(subscription)

class BillingService:
    """
    Comprehensive billing service integrating Stripe for subscription and usage-based billing.
    
    Handles subscription management, usage-based billing, invoice generation,
    and automatic billing processes.
    """
    
    def __init__(self):
        self.stripe_service = StripeService()
        self.usage_tracker = None
    
    async def initialize(self):
        """Initialize billing service dependencies."""
        from .quota_manager import get_usage_tracker
        self.usage_tracker = await get_usage_tracker()
        logger.info("Billing service initialized")
    
    async def setup_tenant_billing(self,
                                  tenant_id: str,
                                  subscription_tier: SubscriptionTier,
                                  billing_email: Optional[str] = None,
                                  trial_days: Optional[int] = 14) -> BillingAccount:
        """
        Set up billing for a tenant with Stripe integration.
        
        Args:
            tenant_id: Tenant ID
            subscription_tier: Desired subscription tier
            billing_email: Billing email (defaults to tenant contact email)
            trial_days: Trial period in days
            
        Returns:
            BillingAccount instance
        """
        if not self.usage_tracker:
            await self.initialize()
        
        async with get_async_session() as session:
            # Get tenant
            tenant = await session.get(Tenant, tenant_id)
            if not tenant:
                raise BillingException("TenantNotFound", f"Tenant {tenant_id} not found")
            
            # Check if billing already exists
            existing_billing = await session.execute(
                select(BillingAccount).where(BillingAccount.tenant_id == tenant_id)
            )
            if existing_billing.scalar_one_or_none():
                raise BillingException("BillingExists", "Billing already configured for tenant")
            
            # Create Stripe customer
            stripe_customer = await self.stripe_service.create_customer(
                tenant, email=billing_email
            )
            
            # Create billing account record
            billing_account = BillingAccount(
                tenant_id=tenant_id,
                external_account_id=stripe_customer.id,
                billing_email=billing_email or tenant.contact_email,
                billing_cycle="monthly"
            )
            
            session.add(billing_account)
            
            # Create subscription if not free tier
            if subscription_tier != SubscriptionTier.FREE:
                plan = SUBSCRIPTION_PLANS[subscription_tier]
                subscription = await self.stripe_service.create_subscription(
                    stripe_customer.id,
                    plan.stripe_price_id,
                    trial_days
                )
                
                # Update tenant subscription tier
                tenant.subscription_tier = subscription_tier
            
            await session.commit()
            
            logger.info(f"Set up billing for tenant {tenant.slug} with tier {subscription_tier.value}")
            
            return billing_account
    
    async def change_subscription(self,
                                 tenant_id: str,
                                 new_tier: SubscriptionTier,
                                 prorate: bool = True) -> bool:
        """
        Change tenant subscription tier.
        
        Args:
            tenant_id: Tenant ID
            new_tier: New subscription tier
            prorate: Whether to prorate the change
            
        Returns:
            True if successful
        """
        try:
            async with get_async_session() as session:
                # Get billing account with tenant
                billing_stmt = (
                    select(BillingAccount)
                    .options(selectinload(BillingAccount.tenant))
                    .where(BillingAccount.tenant_id == tenant_id)
                )
                
                result = await session.execute(billing_stmt)
                billing_account = result.scalar_one_or_none()
                
                if not billing_account:
                    raise BillingException("BillingNotFound", "Billing not configured for tenant")
                
                tenant = billing_account.tenant
                old_tier = tenant.subscription_tier
                
                # Handle tier changes through Stripe
                if new_tier == SubscriptionTier.FREE:
                    # Cancel subscription
                    await self._cancel_stripe_subscription(billing_account.external_account_id)
                elif old_tier == SubscriptionTier.FREE:
                    # Create new subscription
                    plan = SUBSCRIPTION_PLANS[new_tier]
                    await self.stripe_service.create_subscription(
                        billing_account.external_account_id,
                        plan.stripe_price_id
                    )
                else:
                    # Modify existing subscription
                    await self._modify_stripe_subscription(
                        billing_account.external_account_id,
                        new_tier,
                        prorate
                    )
                
                # Update tenant tier
                tenant.subscription_tier = new_tier
                await session.commit()
                
                # Update quotas based on new tier
                await self._update_quotas_for_tier(tenant_id, new_tier)
                
                logger.info(f"Changed subscription for tenant {tenant.slug} from {old_tier.value} to {new_tier.value}")
                
                return True
                
        except Exception as e:
            logger.error(f"Failed to change subscription for tenant {tenant_id}: {e}")
            return False
    
    async def generate_usage_invoice(self,
                                   tenant_id: str,
                                   period_start: datetime,
                                   period_end: datetime) -> Invoice:
        """
        Generate invoice for usage-based billing.
        
        Args:
            tenant_id: Tenant ID
            period_start: Billing period start
            period_end: Billing period end
            
        Returns:
            Generated Invoice instance
        """
        if not self.usage_tracker:
            await self.initialize()
        
        async with get_async_session() as session:
            # Get tenant and billing info
            tenant_stmt = (
                select(Tenant)
                .options(selectinload(Tenant.quotas))
                .where(Tenant.id == tenant_id)
            )
            
            result = await session.execute(tenant_stmt)
            tenant = result.scalar_one_or_none()
            
            if not tenant:
                raise BillingException("TenantNotFound", f"Tenant {tenant_id} not found")
            
            plan = SUBSCRIPTION_PLANS.get(tenant.subscription_tier)
            if not plan or not plan.usage_rates:
                # No usage billing for this tier
                return None
            
            # Calculate usage overage charges
            line_items = []
            subtotal = Decimal("0.00")
            
            for metric_type in UsageMetricType:
                if metric_type not in plan.usage_rates:
                    continue
                
                # Get usage aggregation
                usage_agg = await self.usage_tracker.get_usage_aggregation(
                    tenant_id, metric_type, period_start, period_end
                )
                
                # Calculate overage
                quota_limit = plan.quotas.get(metric_type, 0)
                overage = max(0, usage_agg.total_usage - quota_limit)
                
                if overage > 0:
                    rate = plan.usage_rates[metric_type]
                    line_amount = Decimal(str(overage)) * rate
                    
                    line_items.append({
                        "description": f"{metric_type.value.replace('_', ' ').title()} overage",
                        "quantity": overage,
                        "unit_price": float(rate),
                        "amount": float(line_amount),
                        "metric_type": metric_type.value
                    })
                    
                    subtotal += line_amount
            
            # Only create invoice if there are charges
            if subtotal == 0:
                return None
            
            # Generate invoice number
            invoice_number = f"INV-{tenant.slug.upper()}-{period_start.strftime('%Y%m')}-{int(time.time())}"
            
            # Create invoice record
            invoice = Invoice(
                tenant_id=tenant_id,
                invoice_number=invoice_number,
                subtotal=subtotal,
                total_amount=subtotal,  # No tax calculation for now
                currency="USD",
                period_start=period_start,
                period_end=period_end,
                status="pending",
                line_items=line_items,
                due_date=datetime.utcnow() + timedelta(days=30)
            )
            
            session.add(invoice)
            await session.commit()
            
            logger.info(f"Generated usage invoice {invoice_number} for tenant {tenant.slug}: ${subtotal}")
            
            return invoice
    
    async def process_monthly_billing(self) -> Dict[str, Any]:
        """
        Process monthly billing for all tenants with usage-based billing.
        
        This would typically be run as a scheduled job.
        """
        if not self.usage_tracker:
            await self.initialize()
        
        results = {
            "processed_tenants": 0,
            "invoices_generated": 0,
            "total_billed": Decimal("0.00"),
            "errors": []
        }
        
        # Calculate previous month period
        now = datetime.utcnow()
        period_end = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        period_start = (period_end - timedelta(days=1)).replace(day=1)
        
        async with get_async_session() as session:
            # Get all active tenants with usage-based billing
            stmt = (
                select(Tenant)
                .where(
                    and_(
                        Tenant.status == "active",
                        Tenant.subscription_tier.in_([
                            SubscriptionTier.BASIC,
                            SubscriptionTier.PROFESSIONAL,
                            SubscriptionTier.ENTERPRISE
                        ])
                    )
                )
            )
            
            result = await session.execute(stmt)
            tenants = result.scalars().all()
            
            for tenant in tenants:
                try:
                    invoice = await self.generate_usage_invoice(
                        str(tenant.id), period_start, period_end
                    )
                    
                    if invoice:
                        results["invoices_generated"] += 1
                        results["total_billed"] += invoice.total_amount
                    
                    results["processed_tenants"] += 1
                    
                except Exception as e:
                    error_msg = f"Failed to process billing for tenant {tenant.slug}: {e}"
                    logger.error(error_msg)
                    results["errors"].append(error_msg)
        
        logger.info(f"Monthly billing processed: {results['processed_tenants']} tenants, "
                   f"{results['invoices_generated']} invoices, ${results['total_billed']} total")
        
        return results
    
    async def get_billing_summary(self, tenant_id: str) -> Dict[str, Any]:
        """Get comprehensive billing summary for tenant."""
        async with get_async_session() as session:
            # Get tenant with billing account
            tenant_stmt = (
                select(Tenant)
                .where(Tenant.id == tenant_id)
            )
            
            tenant_result = await session.execute(tenant_stmt)
            tenant = tenant_result.scalar_one_or_none()
            
            if not tenant:
                raise BillingException("TenantNotFound", f"Tenant {tenant_id} not found")
            
            # Get billing account
            billing_stmt = (
                select(BillingAccount)
                .where(BillingAccount.tenant_id == tenant_id)
            )
            
            billing_result = await session.execute(billing_stmt)
            billing_account = billing_result.scalar_one_or_none()
            
            # Get recent invoices
            invoice_stmt = (
                select(Invoice)
                .where(Invoice.tenant_id == tenant_id)
                .order_by(Invoice.created_at.desc())
                .limit(10)
            )
            
            invoice_result = await session.execute(invoice_stmt)
            invoices = invoice_result.scalars().all()
            
            # Get current month usage
            now = datetime.utcnow()
            month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            
            current_usage = {}
            if self.usage_tracker:
                for metric_type in UsageMetricType:
                    usage = await self.usage_tracker.get_current_usage(
                        tenant_id, metric_type, "monthly"
                    )
                    current_usage[metric_type.value] = usage
            
            plan = SUBSCRIPTION_PLANS.get(tenant.subscription_tier)
            
            summary = {
                "tenant_id": tenant_id,
                "subscription_tier": tenant.subscription_tier.value,
                "plan_details": {
                    "name": plan.name if plan else "Unknown",
                    "monthly_price": float(plan.monthly_price) if plan else 0,
                    "features": plan.features if plan else []
                } if plan else None,
                "billing_account": {
                    "external_account_id": billing_account.external_account_id if billing_account else None,
                    "billing_email": billing_account.billing_email if billing_account else None,
                    "payment_failed": billing_account.payment_failed if billing_account else False
                } if billing_account else None,
                "current_usage": current_usage,
                "recent_invoices": [
                    {
                        "invoice_number": inv.invoice_number,
                        "total_amount": float(inv.total_amount),
                        "status": inv.status,
                        "due_date": inv.due_date.isoformat() if inv.due_date else None,
                        "paid_at": inv.paid_at.isoformat() if inv.paid_at else None
                    }
                    for inv in invoices
                ],
                "next_billing_date": billing_account.next_payment_at.isoformat() if billing_account and billing_account.next_payment_at else None
            }
            
            return summary
    
    async def _cancel_stripe_subscription(self, customer_id: str):
        """Cancel Stripe subscription for customer."""
        # Implementation would retrieve and cancel active subscriptions
        pass
    
    async def _modify_stripe_subscription(self, customer_id: str, new_tier: SubscriptionTier, prorate: bool):
        """Modify existing Stripe subscription."""
        # Implementation would update subscription items with new prices
        pass
    
    async def _update_quotas_for_tier(self, tenant_id: str, tier: SubscriptionTier):
        """Update tenant quotas based on subscription tier."""
        from .quota_manager import get_quota_manager
        
        plan = SUBSCRIPTION_PLANS.get(tier)
        if not plan:
            return
        
        quota_manager = await get_quota_manager()
        
        for metric_type, limit_value in plan.quotas.items():
            await quota_manager.update_quota(
                tenant_id, metric_type, limit_value
            )

# Global billing service instance
_billing_service = None

async def get_billing_service() -> BillingService:
    """Get global billing service instance."""
    global _billing_service
    if _billing_service is None:
        _billing_service = BillingService()
        await _billing_service.initialize()
    return _billing_service