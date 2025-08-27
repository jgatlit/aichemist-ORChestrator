"""
Resource quota management and usage tracking system.

This module provides comprehensive resource quota enforcement, usage tracking,
billing integration, and auto-scaling based on resource consumption patterns.
"""
import asyncio
import time
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple, Set
from dataclasses import dataclass, field
from enum import Enum
import json
import logging
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func, and_, or_
from sqlalchemy.orm import selectinload

from ..shared.models import (
    Tenant, ResourceQuota, UsageRecord, Invoice, BillingAccount,
    UsageMetricType, QuotaType, SubscriptionTier
)
from ..shared.database import get_async_session
from ..shared.logging import get_logger
from ..shared.exceptions import PlatformException

logger = get_logger(__name__)

class QuotaException(PlatformException):
    """Exception for quota and usage management operations."""
    pass

class QuotaEnforcementAction(Enum):
    """Actions to take when quota limits are exceeded."""
    BLOCK_REQUEST = "block_request"       # Block the current request
    THROTTLE = "throttle"                # Apply rate limiting
    NOTIFY_ONLY = "notify_only"          # Send notifications but allow
    UPGRADE_PROMPT = "upgrade_prompt"     # Suggest subscription upgrade
    AUTO_SCALE = "auto_scale"            # Automatically scale resources

@dataclass
class QuotaCheckResult:
    """Result of quota validation check."""
    allowed: bool
    quota_type: Optional[QuotaType] = None
    current_usage: int = 0
    limit_value: int = 0
    percentage_used: float = 0.0
    enforcement_action: Optional[QuotaEnforcementAction] = None
    warning_triggered: bool = False
    reset_date: Optional[datetime] = None
    burst_available: Optional[int] = None

@dataclass
class UsageAggregation:
    """Aggregated usage data for a tenant and metric."""
    tenant_id: str
    metric_type: UsageMetricType
    total_usage: int
    period_start: datetime
    period_end: datetime
    record_count: int
    peak_usage_hour: Optional[int] = None
    average_usage_per_day: float = 0.0

class UsageTracker:
    """
    High-performance usage tracking with batching and aggregation.
    
    Handles real-time usage recording with periodic aggregation for billing
    and quota enforcement.
    """
    
    def __init__(self, batch_size: int = 100, flush_interval: int = 60):
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        
        # In-memory batches for performance
        self.usage_batches: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self.last_flush_time = time.time()
        
        # Real-time usage cache for quota checking
        self.usage_cache: Dict[str, Dict[str, int]] = defaultdict(dict)
        self.cache_timestamps: Dict[str, float] = {}
        
        # Background task handle
        self._flush_task: Optional[asyncio.Task] = None
        self._running = False
    
    async def start_background_processing(self):
        """Start background processing of usage batches."""
        if self._running:
            return
        
        self._running = True
        self._flush_task = asyncio.create_task(self._background_flush_loop())
        logger.info("Usage tracker background processing started")
    
    async def stop_background_processing(self):
        """Stop background processing and flush remaining batches."""
        if not self._running:
            return
        
        self._running = False
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass
        
        # Flush any remaining batches
        await self._flush_all_batches()
        logger.info("Usage tracker background processing stopped")
    
    async def record_usage(self, 
                          tenant_id: str,
                          metric_type: UsageMetricType,
                          quantity: int,
                          resource_id: Optional[str] = None,
                          operation: Optional[str] = None,
                          metadata: Optional[Dict[str, Any]] = None) -> bool:
        """
        Record usage with high-performance batching.
        
        Args:
            tenant_id: Tenant identifier
            metric_type: Type of usage metric
            quantity: Usage quantity
            resource_id: Optional resource identifier
            operation: Optional operation type
            metadata: Optional metadata
            
        Returns:
            True if recorded successfully
        """
        usage_record = {
            "tenant_id": tenant_id,
            "metric_type": metric_type,
            "quantity": quantity,
            "resource_id": resource_id,
            "operation": operation,
            "metadata": metadata or {},
            "recorded_at": datetime.utcnow()
        }
        
        # Add to batch
        batch_key = f"{tenant_id}:{metric_type.value}"
        self.usage_batches[batch_key].append(usage_record)
        
        # Update real-time cache
        cache_key = f"{tenant_id}:{metric_type.value}"
        self.usage_cache[tenant_id][metric_type.value] = (
            self.usage_cache[tenant_id].get(metric_type.value, 0) + quantity
        )
        self.cache_timestamps[cache_key] = time.time()
        
        # Check if batch is ready for flushing
        if len(self.usage_batches[batch_key]) >= self.batch_size:
            await self._flush_batch(batch_key)
        
        return True
    
    async def get_current_usage(self, 
                               tenant_id: str, 
                               metric_type: UsageMetricType,
                               period: str = "monthly") -> int:
        """
        Get current usage for tenant and metric type.
        
        Args:
            tenant_id: Tenant identifier
            metric_type: Usage metric type
            period: Time period (hourly, daily, weekly, monthly)
            
        Returns:
            Current usage count
        """
        # Calculate period boundaries
        now = datetime.utcnow()
        period_start = self._calculate_period_start(now, period)
        
        # Check real-time cache first
        cache_key = f"{tenant_id}:{metric_type.value}"
        cached_usage = self.usage_cache[tenant_id].get(metric_type.value, 0)
        cache_time = self.cache_timestamps.get(cache_key, 0)
        
        # If cache is recent (within 5 minutes), use it
        if time.time() - cache_time < 300:
            return cached_usage
        
        # Query database for accurate count
        async with get_async_session() as session:
            # Check for both individual records and aggregated records
            stmt = (
                select(func.sum(UsageRecord.quantity))
                .where(
                    and_(
                        UsageRecord.tenant_id == tenant_id,
                        UsageRecord.metric_type == metric_type,
                        UsageRecord.recorded_at >= period_start,
                        or_(
                            UsageRecord.aggregation_period.is_(None),  # Individual records
                            UsageRecord.aggregation_period == period   # Matching aggregated records
                        )
                    )
                )
            )
            
            result = await session.execute(stmt)
            db_usage = result.scalar() or 0
            
            # Update cache
            self.usage_cache[tenant_id][metric_type.value] = db_usage
            self.cache_timestamps[cache_key] = time.time()
            
            return db_usage
    
    async def get_usage_aggregation(self, 
                                   tenant_id: str,
                                   metric_type: UsageMetricType,
                                   period_start: datetime,
                                   period_end: datetime) -> UsageAggregation:
        """Get detailed usage aggregation for a time period."""
        async with get_async_session() as session:
            # Aggregate usage data
            stmt = (
                select(
                    func.sum(UsageRecord.quantity).label('total_usage'),
                    func.count(UsageRecord.id).label('record_count'),
                    func.extract('hour', UsageRecord.recorded_at).label('hour'),
                    func.sum(UsageRecord.quantity).label('hourly_usage')
                )
                .where(
                    and_(
                        UsageRecord.tenant_id == tenant_id,
                        UsageRecord.metric_type == metric_type,
                        UsageRecord.recorded_at >= period_start,
                        UsageRecord.recorded_at < period_end
                    )
                )
                .group_by('hour')
                .order_by(func.sum(UsageRecord.quantity).desc())
            )
            
            results = await session.execute(stmt)
            hourly_data = results.fetchall()
            
            if not hourly_data:
                return UsageAggregation(
                    tenant_id=tenant_id,
                    metric_type=metric_type,
                    total_usage=0,
                    period_start=period_start,
                    period_end=period_end,
                    record_count=0
                )
            
            # Calculate aggregations
            total_usage = sum(row.hourly_usage for row in hourly_data)
            total_records = sum(row.record_count for row in hourly_data)
            peak_hour = hourly_data[0].hour if hourly_data else None
            
            # Calculate daily average
            period_days = (period_end - period_start).days or 1
            avg_daily = total_usage / period_days
            
            return UsageAggregation(
                tenant_id=tenant_id,
                metric_type=metric_type,
                total_usage=total_usage,
                period_start=period_start,
                period_end=period_end,
                record_count=total_records,
                peak_usage_hour=peak_hour,
                average_usage_per_day=avg_daily
            )
    
    async def _background_flush_loop(self):
        """Background loop for flushing usage batches."""
        while self._running:
            try:
                current_time = time.time()
                
                # Check if it's time to flush
                if current_time - self.last_flush_time >= self.flush_interval:
                    await self._flush_all_batches()
                    self.last_flush_time = current_time
                
                await asyncio.sleep(10)  # Check every 10 seconds
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in usage tracker background loop: {e}")
                await asyncio.sleep(5)  # Wait before retrying
    
    async def _flush_all_batches(self):
        """Flush all pending usage batches to database."""
        if not self.usage_batches:
            return
        
        batch_keys = list(self.usage_batches.keys())
        flush_tasks = [self._flush_batch(key) for key in batch_keys]
        
        if flush_tasks:
            await asyncio.gather(*flush_tasks, return_exceptions=True)
    
    async def _flush_batch(self, batch_key: str):
        """Flush a specific batch to database."""
        batch = self.usage_batches.get(batch_key, [])
        if not batch:
            return
        
        try:
            async with get_async_session() as session:
                # Create usage record objects
                usage_records = []
                for record_data in batch:
                    usage_record = UsageRecord(
                        tenant_id=record_data["tenant_id"],
                        metric_type=record_data["metric_type"],
                        quantity=record_data["quantity"],
                        resource_id=record_data.get("resource_id"),
                        operation=record_data.get("operation"),
                        metadata=record_data.get("metadata", {}),
                        recorded_at=record_data["recorded_at"]
                    )
                    usage_records.append(usage_record)
                
                # Bulk insert
                session.add_all(usage_records)
                await session.commit()
                
                # Clear the batch
                self.usage_batches[batch_key] = []
                
                logger.debug(f"Flushed {len(usage_records)} usage records for {batch_key}")
                
        except Exception as e:
            logger.error(f"Failed to flush usage batch {batch_key}: {e}")
            # Keep the batch for retry
    
    def _calculate_period_start(self, current_time: datetime, period: str) -> datetime:
        """Calculate the start of the current period."""
        if period == "hourly":
            return current_time.replace(minute=0, second=0, microsecond=0)
        elif period == "daily":
            return current_time.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "weekly":
            days_since_monday = current_time.weekday()
            week_start = current_time - timedelta(days=days_since_monday)
            return week_start.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "monthly":
            return current_time.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        elif period == "yearly":
            return current_time.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            raise ValueError(f"Unknown period: {period}")

class QuotaManager:
    """
    Comprehensive quota management system with enforcement and billing integration.
    
    Provides real-time quota checking, enforcement actions, and integration
    with billing systems for usage-based pricing.
    """
    
    def __init__(self, usage_tracker: UsageTracker):
        self.usage_tracker = usage_tracker
        self.quota_cache: Dict[str, Dict[str, ResourceQuota]] = defaultdict(dict)
        self.cache_timestamps: Dict[str, float] = {}
        self.cache_ttl = 300  # 5 minutes
    
    async def check_quota(self, 
                         tenant_id: str,
                         metric_type: UsageMetricType,
                         requested_quantity: int = 1) -> QuotaCheckResult:
        """
        Check if tenant can use requested quantity within quota limits.
        
        Args:
            tenant_id: Tenant identifier
            metric_type: Usage metric type
            requested_quantity: Quantity requested
            
        Returns:
            QuotaCheckResult with enforcement decision
        """
        # Get quota configuration
        quota = await self._get_quota(tenant_id, metric_type)
        if not quota or not quota.is_active:
            # No quota configured - allow by default
            return QuotaCheckResult(allowed=True)
        
        # Get current usage
        current_usage = await self.usage_tracker.get_current_usage(
            tenant_id, metric_type, quota.reset_period
        )
        
        # Calculate projected usage
        projected_usage = current_usage + requested_quantity
        
        # Check limits based on quota type
        result = QuotaCheckResult(
            quota_type=quota.quota_type,
            current_usage=current_usage,
            limit_value=quota.limit_value,
            percentage_used=(current_usage / quota.limit_value) * 100 if quota.limit_value > 0 else 0
        )
        
        # Determine enforcement action
        if quota.quota_type == QuotaType.HARD_LIMIT:
            result.allowed = projected_usage <= quota.limit_value
            if not result.allowed:
                result.enforcement_action = QuotaEnforcementAction.BLOCK_REQUEST
        
        elif quota.quota_type == QuotaType.SOFT_LIMIT:
            result.allowed = True  # Always allow for soft limits
            if projected_usage > quota.limit_value:
                result.enforcement_action = QuotaEnforcementAction.NOTIFY_ONLY
        
        elif quota.quota_type == QuotaType.BURST_LIMIT:
            if projected_usage <= quota.limit_value:
                result.allowed = True
            elif quota.burst_limit and projected_usage <= quota.burst_limit:
                result.allowed = True
                result.enforcement_action = QuotaEnforcementAction.THROTTLE
                result.burst_available = quota.burst_limit - current_usage
            else:
                result.allowed = False
                result.enforcement_action = QuotaEnforcementAction.BLOCK_REQUEST
        
        # Check warning threshold
        if result.percentage_used >= quota.warning_threshold:
            result.warning_triggered = True
        
        # Set reset date
        result.reset_date = quota.next_reset_at
        
        return result
    
    async def enforce_quota(self, 
                           tenant_id: str,
                           metric_type: UsageMetricType,
                           requested_quantity: int = 1) -> Tuple[bool, QuotaCheckResult]:
        """
        Enforce quota and record usage if allowed.
        
        Args:
            tenant_id: Tenant identifier
            metric_type: Usage metric type
            requested_quantity: Quantity to consume
            
        Returns:
            Tuple of (allowed, quota_check_result)
        """
        # Check quota
        check_result = await self.check_quota(tenant_id, metric_type, requested_quantity)
        
        if check_result.allowed:
            # Record usage
            await self.usage_tracker.record_usage(
                tenant_id=tenant_id,
                metric_type=metric_type,
                quantity=requested_quantity,
                operation="quota_enforcement"
            )
        
        # Handle enforcement actions
        if check_result.enforcement_action:
            await self._handle_enforcement_action(
                tenant_id, metric_type, check_result.enforcement_action, check_result
            )
        
        return check_result.allowed, check_result
    
    async def _handle_enforcement_action(self,
                                       tenant_id: str,
                                       metric_type: UsageMetricType,
                                       action: QuotaEnforcementAction,
                                       result: QuotaCheckResult):
        """Handle quota enforcement actions."""
        if action == QuotaEnforcementAction.NOTIFY_ONLY:
            await self._send_quota_notification(tenant_id, metric_type, result)
        
        elif action == QuotaEnforcementAction.UPGRADE_PROMPT:
            await self._send_upgrade_prompt(tenant_id, metric_type, result)
        
        elif action == QuotaEnforcementAction.THROTTLE:
            await self._apply_throttling(tenant_id, metric_type, result)
        
        elif action == QuotaEnforcementAction.AUTO_SCALE:
            await self._trigger_auto_scale(tenant_id, metric_type, result)
    
    async def _send_quota_notification(self, tenant_id: str, metric_type: UsageMetricType, result: QuotaCheckResult):
        """Send quota warning notification."""
        logger.info(f"Quota notification for tenant {tenant_id}: "
                   f"{metric_type.value} at {result.percentage_used:.1f}% usage")
        # Implementation would send email/webhook notification
    
    async def _send_upgrade_prompt(self, tenant_id: str, metric_type: UsageMetricType, result: QuotaCheckResult):
        """Send subscription upgrade prompt."""
        logger.info(f"Upgrade prompt for tenant {tenant_id}: "
                   f"{metric_type.value} quota exceeded")
        # Implementation would trigger upgrade workflow
    
    async def _apply_throttling(self, tenant_id: str, metric_type: UsageMetricType, result: QuotaCheckResult):
        """Apply rate limiting/throttling."""
        logger.info(f"Applying throttling for tenant {tenant_id}: {metric_type.value}")
        # Implementation would update rate limiting rules
    
    async def _trigger_auto_scale(self, tenant_id: str, metric_type: UsageMetricType, result: QuotaCheckResult):
        """Trigger auto-scaling of resources."""
        logger.info(f"Triggering auto-scale for tenant {tenant_id}: {metric_type.value}")
        # Implementation would scale resources automatically
    
    async def _get_quota(self, tenant_id: str, metric_type: UsageMetricType) -> Optional[ResourceQuota]:
        """Get quota configuration with caching."""
        cache_key = f"{tenant_id}:{metric_type.value}"
        
        # Check cache
        if cache_key in self.quota_cache[tenant_id]:
            cache_time = self.cache_timestamps.get(cache_key, 0)
            if time.time() - cache_time < self.cache_ttl:
                return self.quota_cache[tenant_id][cache_key]
        
        # Load from database
        async with get_async_session() as session:
            stmt = (
                select(ResourceQuota)
                .where(
                    and_(
                        ResourceQuota.tenant_id == tenant_id,
                        ResourceQuota.metric_type == metric_type,
                        ResourceQuota.is_active == True
                    )
                )
                .order_by(ResourceQuota.quota_type)  # Prefer hard limits
            )
            
            result = await session.execute(stmt)
            quota = result.scalar_one_or_none()
            
            # Cache result
            self.quota_cache[tenant_id][cache_key] = quota
            self.cache_timestamps[cache_key] = time.time()
            
            return quota
    
    async def update_quota(self, 
                          tenant_id: str,
                          metric_type: UsageMetricType,
                          limit_value: int,
                          quota_type: QuotaType = QuotaType.HARD_LIMIT,
                          warning_threshold: int = 80) -> bool:
        """Update or create quota for tenant."""
        try:
            async with get_async_session() as session:
                # Check if quota exists
                stmt = (
                    select(ResourceQuota)
                    .where(
                        and_(
                            ResourceQuota.tenant_id == tenant_id,
                            ResourceQuota.metric_type == metric_type,
                            ResourceQuota.quota_type == quota_type
                        )
                    )
                )
                
                result = await session.execute(stmt)
                existing_quota = result.scalar_one_or_none()
                
                if existing_quota:
                    # Update existing quota
                    existing_quota.limit_value = limit_value
                    existing_quota.warning_threshold = warning_threshold
                    existing_quota.updated_at = datetime.utcnow()
                else:
                    # Create new quota
                    new_quota = ResourceQuota(
                        tenant_id=tenant_id,
                        metric_type=metric_type,
                        quota_type=quota_type,
                        limit_value=limit_value,
                        warning_threshold=warning_threshold
                    )
                    session.add(new_quota)
                
                await session.commit()
                
                # Clear cache
                cache_key = f"{tenant_id}:{metric_type.value}"
                if cache_key in self.quota_cache[tenant_id]:
                    del self.quota_cache[tenant_id][cache_key]
                    self.cache_timestamps.pop(cache_key, None)
                
                return True
                
        except Exception as e:
            logger.error(f"Failed to update quota: {e}")
            return False
    
    async def get_tenant_usage_summary(self, tenant_id: str, period: str = "monthly") -> Dict[str, Any]:
        """Get comprehensive usage summary for tenant."""
        summary = {
            "tenant_id": tenant_id,
            "period": period,
            "usage_by_metric": {},
            "quota_status": {},
            "total_overage_charges": 0.0,
            "generated_at": datetime.utcnow().isoformat()
        }
        
        # Get usage for all metric types
        for metric_type in UsageMetricType:
            usage = await self.usage_tracker.get_current_usage(tenant_id, metric_type, period)
            quota_result = await self.check_quota(tenant_id, metric_type, 0)
            
            summary["usage_by_metric"][metric_type.value] = {
                "current_usage": usage,
                "quota_limit": quota_result.limit_value,
                "percentage_used": quota_result.percentage_used,
                "quota_type": quota_result.quota_type.value if quota_result.quota_type else None
            }
            
            summary["quota_status"][metric_type.value] = {
                "within_limits": quota_result.allowed,
                "warning_triggered": quota_result.percentage_used >= 80,
                "enforcement_action": quota_result.enforcement_action.value if quota_result.enforcement_action else None
            }
        
        return summary

# Global instances
_usage_tracker = None
_quota_manager = None

async def get_usage_tracker() -> UsageTracker:
    """Get global usage tracker instance."""
    global _usage_tracker
    if _usage_tracker is None:
        _usage_tracker = UsageTracker()
        await _usage_tracker.start_background_processing()
    return _usage_tracker

async def get_quota_manager() -> QuotaManager:
    """Get global quota manager instance."""
    global _quota_manager
    if _quota_manager is None:
        usage_tracker = await get_usage_tracker()
        _quota_manager = QuotaManager(usage_tracker)
    return _quota_manager