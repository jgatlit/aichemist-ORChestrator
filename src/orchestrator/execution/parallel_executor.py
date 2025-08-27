"""
Parallel Execution Engine with Advanced Timeout and Resource Management.

This module provides sophisticated parallel execution capabilities with intelligent
resource allocation, timeout handling, and adaptive concurrency control.
"""
import asyncio
import time
import threading
import signal
import psutil
from typing import Dict, Any, List, Optional, Callable, Awaitable, Union, Set
from dataclasses import dataclass, field
from enum import Enum
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed
from contextlib import asynccontextmanager
import queue
import logging
from datetime import datetime, timezone

from ...shared.logging import get_logger
from ...shared.exceptions import PlatformException
from ..tools.base_tools import BaseTool, ToolResult

logger = get_logger(__name__)

class ExecutionMode(Enum):
    """Parallel execution modes."""
    THREAD_POOL = "thread_pool"           # Async/thread-based parallelism
    PROCESS_POOL = "process_pool"         # Process-based parallelism
    COROUTINE = "coroutine"              # Pure async coroutine parallelism
    HYBRID = "hybrid"                    # Adaptive hybrid approach

class TimeoutStrategy(Enum):
    """Timeout handling strategies."""
    FAIL_FAST = "fail_fast"             # Cancel all on first timeout
    BEST_EFFORT = "best_effort"         # Continue with successful tasks
    GRACEFUL_DEGRADATION = "graceful_degradation"  # Retry with reduced load
    ADAPTIVE = "adaptive"                # Dynamically adjust timeouts

@dataclass
class ExecutionConfig:
    """Configuration for parallel execution."""
    max_concurrency: int = 10
    default_timeout: float = 30.0
    timeout_strategy: TimeoutStrategy = TimeoutStrategy.BEST_EFFORT
    execution_mode: ExecutionMode = ExecutionMode.HYBRID
    resource_limits: Dict[str, Any] = field(default_factory=dict)
    retry_config: Dict[str, Any] = field(default_factory=dict)
    monitoring_enabled: bool = True
    
@dataclass
class TaskDefinition:
    """Definition of a task to be executed."""
    task_id: str
    callable_func: Callable[..., Awaitable[Any]]
    args: tuple = field(default_factory=tuple)
    kwargs: Dict[str, Any] = field(default_factory=dict)
    timeout: Optional[float] = None
    priority: int = 0  # Higher = more priority
    dependencies: Set[str] = field(default_factory=set)
    retry_count: int = 0
    max_retries: int = 3
    tags: Set[str] = field(default_factory=set)

@dataclass
class ExecutionResult:
    """Result of parallel execution."""
    task_id: str
    success: bool
    result: Any = None
    error: Optional[Exception] = None
    execution_time: float = 0.0
    start_time: datetime = field(default_factory=lambda: datetime.utcnow())
    end_time: Optional[datetime] = None
    retry_count: int = 0
    resource_usage: Dict[str, Any] = field(default_factory=dict)

@dataclass
class ExecutionSummary:
    """Summary of batch execution."""
    total_tasks: int
    successful_tasks: int
    failed_tasks: int
    timed_out_tasks: int
    total_execution_time: float
    average_task_time: float
    resource_peak_usage: Dict[str, Any]
    error_summary: Dict[str, int]

class ResourceMonitor:
    """Monitor system resources during execution."""
    
    def __init__(self, monitoring_interval: float = 1.0):
        self.monitoring_interval = monitoring_interval
        self.monitoring = False
        self.metrics = {
            "cpu_percent": [],
            "memory_percent": [],
            "memory_mb": [],
            "active_tasks": [],
            "timestamps": []
        }
        
    async def start_monitoring(self):
        """Start resource monitoring."""
        self.monitoring = True
        asyncio.create_task(self._monitor_resources())
        
    async def stop_monitoring(self):
        """Stop resource monitoring."""
        self.monitoring = False
        
    async def _monitor_resources(self):
        """Monitor system resources continuously."""
        while self.monitoring:
            try:
                cpu_percent = psutil.cpu_percent(interval=None)
                memory = psutil.virtual_memory()
                
                self.metrics["cpu_percent"].append(cpu_percent)
                self.metrics["memory_percent"].append(memory.percent)
                self.metrics["memory_mb"].append(memory.used / (1024 * 1024))
                self.metrics["timestamps"].append(time.time())
                
                # Keep only recent metrics (last 1000 points)
                for key in self.metrics:
                    if len(self.metrics[key]) > 1000:
                        self.metrics[key] = self.metrics[key][-1000:]
                        
            except Exception as e:
                logger.warning(f"Resource monitoring error: {e}")
                
            await asyncio.sleep(self.monitoring_interval)
    
    def get_peak_usage(self) -> Dict[str, Any]:
        """Get peak resource usage."""
        if not self.metrics["cpu_percent"]:
            return {}
            
        return {
            "peak_cpu_percent": max(self.metrics["cpu_percent"]),
            "peak_memory_percent": max(self.metrics["memory_percent"]),
            "peak_memory_mb": max(self.metrics["memory_mb"]),
            "avg_cpu_percent": sum(self.metrics["cpu_percent"]) / len(self.metrics["cpu_percent"]),
            "avg_memory_percent": sum(self.metrics["memory_percent"]) / len(self.metrics["memory_percent"])
        }

class AdaptiveTimeoutManager:
    """Manage adaptive timeouts based on execution patterns."""
    
    def __init__(self):
        self.execution_history = {}  # task_type -> [execution_times]
        self.timeout_adjustments = {}  # task_type -> adjustment_factor
        
    def record_execution(self, task_type: str, execution_time: float, success: bool):
        """Record task execution for timeout adaptation."""
        if task_type not in self.execution_history:
            self.execution_history[task_type] = []
            
        self.execution_history[task_type].append({
            "time": execution_time,
            "success": success,
            "timestamp": time.time()
        })
        
        # Keep only recent history (last 100 executions)
        if len(self.execution_history[task_type]) > 100:
            self.execution_history[task_type] = self.execution_history[task_type][-100:]
            
        # Update timeout adjustment
        self._update_timeout_adjustment(task_type)
    
    def _update_timeout_adjustment(self, task_type: str):
        """Update timeout adjustment factor based on history."""
        history = self.execution_history[task_type]
        if len(history) < 5:  # Need minimum data points
            return
            
        recent_history = history[-20:]  # Last 20 executions
        successful_times = [h["time"] for h in recent_history if h["success"]]
        
        if not successful_times:
            return
            
        # Calculate percentiles for adaptive timeout
        successful_times.sort()
        p90_time = successful_times[int(len(successful_times) * 0.9)]
        avg_time = sum(successful_times) / len(successful_times)
        
        # Adaptive adjustment: if tasks are consistently faster, reduce timeout
        # If they're slower, increase timeout
        target_timeout_ratio = p90_time / max(avg_time, 1.0)
        self.timeout_adjustments[task_type] = min(3.0, max(0.5, target_timeout_ratio))
        
    def get_adaptive_timeout(self, task_type: str, base_timeout: float) -> float:
        """Get adaptive timeout for task type."""
        adjustment = self.timeout_adjustments.get(task_type, 1.0)
        return base_timeout * adjustment

class ParallelExecutor:
    """
    Advanced parallel execution engine with sophisticated timeout handling,
    resource management, and adaptive concurrency control.
    """
    
    def __init__(self, config: ExecutionConfig = None):
        self.config = config or ExecutionConfig()
        self.resource_monitor = ResourceMonitor()
        self.timeout_manager = AdaptiveTimeoutManager()
        
        # Execution state
        self.active_tasks: Dict[str, TaskDefinition] = {}
        self.completed_tasks: Dict[str, ExecutionResult] = {}
        self.task_dependencies: Dict[str, Set[str]] = {}
        
        # Thread pools for different execution modes
        self.thread_pool = None
        self.process_pool = None
        
        # Semaphore for concurrency control
        self.semaphore = asyncio.Semaphore(self.config.max_concurrency)
        
        # Statistics
        self.execution_stats = {
            "total_executions": 0,
            "successful_executions": 0,
            "failed_executions": 0,
            "timeout_executions": 0,
            "retry_executions": 0
        }
    
    async def initialize(self):
        """Initialize the parallel executor."""
        # Initialize thread pools based on configuration
        if self.config.execution_mode in [ExecutionMode.THREAD_POOL, ExecutionMode.HYBRID]:
            self.thread_pool = ThreadPoolExecutor(
                max_workers=min(self.config.max_concurrency, 20),
                thread_name_prefix="ParallelExecutor"
            )
            
        if self.config.execution_mode in [ExecutionMode.PROCESS_POOL, ExecutionMode.HYBRID]:
            self.process_pool = ProcessPoolExecutor(
                max_workers=min(self.config.max_concurrency // 2, psutil.cpu_count())
            )
        
        # Start resource monitoring if enabled
        if self.config.monitoring_enabled:
            await self.resource_monitor.start_monitoring()
            
        logger.info(f"Parallel executor initialized with mode: {self.config.execution_mode.value}, "
                   f"max_concurrency: {self.config.max_concurrency}")
    
    async def execute_batch(self, 
                           tasks: List[TaskDefinition],
                           timeout_strategy: Optional[TimeoutStrategy] = None) -> ExecutionSummary:
        """Execute a batch of tasks in parallel with sophisticated timeout handling."""
        if not tasks:
            return ExecutionSummary(0, 0, 0, 0, 0.0, 0.0, {}, {})
        
        start_time = time.time()
        strategy = timeout_strategy or self.config.timeout_strategy
        
        logger.info(f"Starting batch execution of {len(tasks)} tasks with strategy: {strategy.value}")
        
        # Build dependency graph
        self._build_dependency_graph(tasks)
        
        # Execute tasks based on strategy
        if strategy == TimeoutStrategy.FAIL_FAST:
            results = await self._execute_fail_fast(tasks)
        elif strategy == TimeoutStrategy.BEST_EFFORT:
            results = await self._execute_best_effort(tasks)
        elif strategy == TimeoutStrategy.GRACEFUL_DEGRADATION:
            results = await self._execute_graceful_degradation(tasks)
        elif strategy == TimeoutStrategy.ADAPTIVE:
            results = await self._execute_adaptive(tasks)
        else:
            results = await self._execute_best_effort(tasks)  # Default fallback
        
        # Calculate execution summary
        total_time = time.time() - start_time
        successful = len([r for r in results.values() if r.success])
        failed = len([r for r in results.values() if not r.success and not r.error])
        timed_out = len([r for r in results.values() if isinstance(r.error, asyncio.TimeoutError)])
        
        # Update statistics
        self.execution_stats["total_executions"] += len(tasks)
        self.execution_stats["successful_executions"] += successful
        self.execution_stats["failed_executions"] += failed
        self.execution_stats["timeout_executions"] += timed_out
        
        # Collect error summary
        error_summary = {}
        for result in results.values():
            if result.error:
                error_type = type(result.error).__name__
                error_summary[error_type] = error_summary.get(error_type, 0) + 1
        
        summary = ExecutionSummary(
            total_tasks=len(tasks),
            successful_tasks=successful,
            failed_tasks=failed,
            timed_out_tasks=timed_out,
            total_execution_time=total_time,
            average_task_time=total_time / len(tasks) if tasks else 0.0,
            resource_peak_usage=self.resource_monitor.get_peak_usage(),
            error_summary=error_summary
        )
        
        logger.info(f"Batch execution completed - Success: {successful}/{len(tasks)}, "
                   f"Time: {total_time:.2f}s, Avg: {summary.average_task_time:.2f}s/task")
        
        return summary
    
    async def _execute_fail_fast(self, tasks: List[TaskDefinition]) -> Dict[str, ExecutionResult]:
        """Execute with fail-fast strategy - cancel all on first timeout."""
        results = {}
        
        try:
            # Create task coroutines with timeout
            task_coroutines = []
            for task in tasks:
                timeout = self._get_effective_timeout(task)
                coro = self._execute_single_task_with_timeout(task, timeout)
                task_coroutines.append((task.task_id, coro))
            
            # Execute all tasks concurrently
            async_tasks = [asyncio.create_task(coro) for _, coro in task_coroutines]
            
            # Wait for first completion or timeout
            done, pending = await asyncio.wait(
                async_tasks,
                return_when=asyncio.FIRST_EXCEPTION,
                timeout=self.config.default_timeout
            )
            
            # Process completed tasks
            for i, async_task in enumerate(async_tasks):
                task_id = task_coroutines[i][0]
                
                if async_task in done:
                    try:
                        result = await async_task
                        results[task_id] = result
                        
                        # If any task failed/timed out, cancel remaining
                        if not result.success:
                            logger.warning(f"Task {task_id} failed, cancelling remaining tasks")
                            for pending_task in pending:
                                pending_task.cancel()
                            break
                            
                    except Exception as e:
                        results[task_id] = ExecutionResult(
                            task_id=task_id,
                            success=False,
                            error=e,
                            end_time=datetime.utcnow()
                        )
                        # Cancel remaining tasks
                        for pending_task in pending:
                            pending_task.cancel()
                        break
                else:
                    # Task was cancelled or timed out
                    async_task.cancel()
                    results[task_id] = ExecutionResult(
                        task_id=task_id,
                        success=False,
                        error=asyncio.TimeoutError("Task cancelled due to fail-fast strategy"),
                        end_time=datetime.utcnow()
                    )
                    
        except asyncio.TimeoutError:
            # Global timeout reached
            for task in tasks:
                if task.task_id not in results:
                    results[task.task_id] = ExecutionResult(
                        task_id=task.task_id,
                        success=False,
                        error=asyncio.TimeoutError("Global timeout exceeded"),
                        end_time=datetime.utcnow()
                    )
        
        return results
    
    async def _execute_best_effort(self, tasks: List[TaskDefinition]) -> Dict[str, ExecutionResult]:
        """Execute with best-effort strategy - continue with successful tasks."""
        results = {}
        
        # Create semaphore for concurrency control
        async with asyncio.Semaphore(self.config.max_concurrency):
            # Create task coroutines
            task_coroutines = []
            for task in tasks:
                timeout = self._get_effective_timeout(task)
                coro = self._execute_single_task_with_timeout(task, timeout)
                task_coroutines.append(asyncio.create_task(coro))
            
            # Wait for all tasks to complete (or timeout individually)
            completed_results = await asyncio.gather(*task_coroutines, return_exceptions=True)
            
            # Process results
            for i, result in enumerate(completed_results):
                task = tasks[i]
                
                if isinstance(result, ExecutionResult):
                    results[task.task_id] = result
                elif isinstance(result, Exception):
                    results[task.task_id] = ExecutionResult(
                        task_id=task.task_id,
                        success=False,
                        error=result,
                        end_time=datetime.utcnow()
                    )
                else:
                    # Unexpected result type
                    results[task.task_id] = ExecutionResult(
                        task_id=task.task_id,
                        success=True,
                        result=result,
                        end_time=datetime.utcnow()
                    )
        
        return results
    
    async def _execute_graceful_degradation(self, tasks: List[TaskDefinition]) -> Dict[str, ExecutionResult]:
        """Execute with graceful degradation - retry with reduced load on failures."""
        results = {}
        remaining_tasks = tasks.copy()
        current_concurrency = self.config.max_concurrency
        
        while remaining_tasks and current_concurrency > 0:
            # Execute current batch
            batch_size = min(len(remaining_tasks), current_concurrency)
            current_batch = remaining_tasks[:batch_size]
            remaining_tasks = remaining_tasks[batch_size:]
            
            batch_results = await self._execute_best_effort(current_batch)
            
            # Check for timeouts/failures
            failures = [r for r in batch_results.values() if not r.success]
            failure_rate = len(failures) / len(batch_results)
            
            # Update results
            results.update(batch_results)
            
            # If failure rate is high, reduce concurrency for next batch
            if failure_rate > 0.5:
                current_concurrency = max(1, current_concurrency // 2)
                logger.info(f"High failure rate ({failure_rate:.1%}), reducing concurrency to {current_concurrency}")
                
                # Retry failed tasks if they have retries remaining
                retry_tasks = []
                for failure in failures:
                    original_task = next((t for t in current_batch if t.task_id == failure.task_id), None)
                    if original_task and original_task.retry_count < original_task.max_retries:
                        original_task.retry_count += 1
                        retry_tasks.append(original_task)
                
                remaining_tasks.extend(retry_tasks)
        
        return results
    
    async def _execute_adaptive(self, tasks: List[TaskDefinition]) -> Dict[str, ExecutionResult]:
        """Execute with adaptive strategy - dynamically adjust based on performance."""
        results = {}
        
        # Start with conservative concurrency
        adaptive_concurrency = min(self.config.max_concurrency // 2, 5)
        
        # Execute in adaptive waves
        remaining_tasks = tasks.copy()
        
        while remaining_tasks:
            # Determine batch size based on current performance
            batch_size = min(len(remaining_tasks), adaptive_concurrency)
            current_batch = remaining_tasks[:batch_size]
            remaining_tasks = remaining_tasks[batch_size:]
            
            # Execute batch with performance monitoring
            batch_start = time.time()
            batch_results = await self._execute_best_effort(current_batch)
            batch_time = time.time() - batch_start
            
            # Analyze performance
            success_rate = len([r for r in batch_results.values() if r.success]) / len(batch_results)
            avg_task_time = batch_time / len(batch_results)
            
            # Update results
            results.update(batch_results)
            
            # Adapt concurrency based on performance
            if success_rate > 0.9 and avg_task_time < self.config.default_timeout * 0.5:
                # High success rate and fast execution - increase concurrency
                adaptive_concurrency = min(adaptive_concurrency * 2, self.config.max_concurrency)
            elif success_rate < 0.7 or avg_task_time > self.config.default_timeout * 0.8:
                # Low success rate or slow execution - decrease concurrency
                adaptive_concurrency = max(1, adaptive_concurrency // 2)
            
            logger.debug(f"Adaptive execution - Success rate: {success_rate:.1%}, "
                        f"Avg time: {avg_task_time:.2f}s, Next concurrency: {adaptive_concurrency}")
        
        return results
    
    async def _execute_single_task_with_timeout(self, 
                                               task: TaskDefinition,
                                               timeout: float) -> ExecutionResult:
        """Execute a single task with timeout protection."""
        start_time = time.time()
        task_start = datetime.utcnow()
        
        try:
            # Acquire semaphore for concurrency control
            async with self.semaphore:
                # Execute task with timeout
                result = await asyncio.wait_for(
                    self._execute_single_task(task),
                    timeout=timeout
                )
                
                execution_time = time.time() - start_time
                
                # Record execution for adaptive timeout
                task_type = ",".join(task.tags) if task.tags else "default"
                self.timeout_manager.record_execution(task_type, execution_time, True)
                
                return ExecutionResult(
                    task_id=task.task_id,
                    success=True,
                    result=result,
                    execution_time=execution_time,
                    start_time=task_start,
                    end_time=datetime.utcnow(),
                    retry_count=task.retry_count
                )
                
        except asyncio.TimeoutError:
            execution_time = time.time() - start_time
            
            # Record timeout for adaptive learning
            task_type = ",".join(task.tags) if task.tags else "default"
            self.timeout_manager.record_execution(task_type, execution_time, False)
            
            return ExecutionResult(
                task_id=task.task_id,
                success=False,
                error=asyncio.TimeoutError(f"Task timed out after {timeout:.1f}s"),
                execution_time=execution_time,
                start_time=task_start,
                end_time=datetime.utcnow(),
                retry_count=task.retry_count
            )
            
        except Exception as e:
            execution_time = time.time() - start_time
            
            return ExecutionResult(
                task_id=task.task_id,
                success=False,
                error=e,
                execution_time=execution_time,
                start_time=task_start,
                end_time=datetime.utcnow(),
                retry_count=task.retry_count
            )
    
    async def _execute_single_task(self, task: TaskDefinition) -> Any:
        """Execute a single task."""
        self.active_tasks[task.task_id] = task
        
        try:
            # Execute the task function
            if asyncio.iscoroutinefunction(task.callable_func):
                result = await task.callable_func(*task.args, **task.kwargs)
            else:
                # Run synchronous function in thread pool
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(
                    self.thread_pool,
                    lambda: task.callable_func(*task.args, **task.kwargs)
                )
            
            return result
            
        finally:
            self.active_tasks.pop(task.task_id, None)
    
    def _get_effective_timeout(self, task: TaskDefinition) -> float:
        """Get effective timeout for task considering adaptive adjustments."""
        base_timeout = task.timeout or self.config.default_timeout
        
        if task.tags:
            task_type = ",".join(task.tags)
            return self.timeout_manager.get_adaptive_timeout(task_type, base_timeout)
        
        return base_timeout
    
    def _build_dependency_graph(self, tasks: List[TaskDefinition]):
        """Build task dependency graph for execution ordering."""
        self.task_dependencies.clear()
        
        for task in tasks:
            self.task_dependencies[task.task_id] = task.dependencies.copy()
    
    def get_execution_statistics(self) -> Dict[str, Any]:
        """Get comprehensive execution statistics."""
        total = self.execution_stats["total_executions"]
        if total == 0:
            return {"message": "No executions recorded"}
        
        return {
            "total_executions": total,
            "success_rate": self.execution_stats["successful_executions"] / total,
            "failure_rate": self.execution_stats["failed_executions"] / total,
            "timeout_rate": self.execution_stats["timeout_executions"] / total,
            "retry_rate": self.execution_stats["retry_executions"] / total,
            "resource_usage": self.resource_monitor.get_peak_usage(),
            "adaptive_timeouts": dict(self.timeout_manager.timeout_adjustments),
            "active_tasks": len(self.active_tasks)
        }
    
    async def cleanup(self):
        """Clean up resources."""
        # Stop monitoring
        if self.config.monitoring_enabled:
            await self.resource_monitor.stop_monitoring()
        
        # Shutdown thread pools
        if self.thread_pool:
            self.thread_pool.shutdown(wait=True)
        
        if self.process_pool:
            self.process_pool.shutdown(wait=True)
        
        # Cancel active tasks
        for task_id in list(self.active_tasks.keys()):
            logger.warning(f"Cleaning up active task: {task_id}")
        
        logger.info("Parallel executor cleanup completed")

# Global parallel executor instance
_parallel_executor = None

async def get_parallel_executor(config: ExecutionConfig = None) -> ParallelExecutor:
    """Get global parallel executor instance."""
    global _parallel_executor
    if _parallel_executor is None:
        _parallel_executor = ParallelExecutor(config or ExecutionConfig())
        await _parallel_executor.initialize()
    return _parallel_executor