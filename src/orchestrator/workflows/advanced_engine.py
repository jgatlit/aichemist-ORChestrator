"""
Advanced Workflow Engine with Tool Chaining, Self-Correction, and Parallel Execution.

This module extends the base workflow engine with sophisticated orchestration capabilities
including dynamic tool chaining, self-correction cycles, reflection mechanisms, and
optimized parallel execution patterns.
"""
import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Union, Set, Tuple, Callable
from dataclasses import dataclass, field
from enum import Enum
from concurrent.futures import ThreadPoolExecutor
import logging
import json
import traceback
from collections import defaultdict, deque

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import create_react_agent

from .engine import WorkflowEngine, WorkflowStatus, WorkflowExecution
from .nodes import BaseWorkflowNode, NodeExecutionContext, NodeResult, NodeType
from ..tools.base_tools import BaseTool, ToolResult, global_tool_registry
from ..tools.external_api_tools import CircuitBreaker, CircuitBreakerConfig, ExternalAPIException
from ..agents.base_agent import BaseAgent
from ...shared.logging import get_logger
from ...shared.exceptions import PlatformException

logger = get_logger(__name__)

class ChainExecutionStrategy(Enum):
    """Tool chain execution strategies."""
    SEQUENTIAL = "sequential"      # Execute tools one after another
    PARALLEL = "parallel"         # Execute independent tools in parallel  
    CONDITIONAL = "conditional"   # Execute based on previous results
    PIPELINE = "pipeline"         # Pass output from one tool to the next
    SCATTER_GATHER = "scatter_gather"  # Execute multiple tools and aggregate results

class ReflectionType(Enum):
    """Types of reflection mechanisms."""
    RESULT_VALIDATION = "result_validation"     # Validate tool results
    GOAL_ALIGNMENT = "goal_alignment"          # Check if results align with goals
    ERROR_ANALYSIS = "error_analysis"          # Analyze and learn from errors
    PERFORMANCE_REVIEW = "performance_review"  # Evaluate execution efficiency
    QUALITY_ASSESSMENT = "quality_assessment"  # Assess output quality

@dataclass
class ToolChainStep:
    """Individual step in a tool execution chain."""
    tool_name: str
    parameters: Dict[str, Any]
    dependencies: List[str] = field(default_factory=list)
    retry_policy: Optional[Dict[str, Any]] = None
    timeout: Optional[int] = None
    validation_rules: List[str] = field(default_factory=list)
    success_conditions: List[str] = field(default_factory=list)
    failure_handlers: List[str] = field(default_factory=list)
    
@dataclass
class ToolChain:
    """Complete tool execution chain definition."""
    chain_id: str
    name: str
    description: str
    steps: List[ToolChainStep]
    strategy: ChainExecutionStrategy
    max_retries: int = 3
    timeout: int = 300  # 5 minutes default
    reflection_enabled: bool = True
    self_correction_enabled: bool = True
    parallel_limit: int = 5
    
@dataclass
class ReflectionResult:
    """Result of reflection analysis."""
    reflection_type: ReflectionType
    success: bool
    score: float  # 0.0 - 1.0
    insights: List[str]
    recommendations: List[str]
    corrections_needed: bool = False
    correction_actions: List[str] = field(default_factory=list)

@dataclass
class ChainExecutionResult:
    """Result of tool chain execution."""
    chain_id: str
    success: bool
    execution_time: float
    steps_completed: int
    total_steps: int
    results: Dict[str, ToolResult]
    errors: List[str] = field(default_factory=list)
    reflections: List[ReflectionResult] = field(default_factory=list)
    corrections_applied: int = 0
    performance_metrics: Dict[str, Any] = field(default_factory=dict)

class AdvancedWorkflowEngine:
    """
    Advanced workflow engine with enhanced orchestration capabilities.
    
    Features:
    - Dynamic tool chaining with multiple execution strategies
    - Self-correction cycles with reflection mechanisms
    - Parallel execution with dependency management
    - Circuit breakers for resilience
    - Performance optimization and monitoring
    """
    
    def __init__(self, base_engine: WorkflowEngine):
        self.base_engine = base_engine
        self.tool_registry = global_tool_registry
        
        # Execution tracking
        self.active_chains: Dict[str, ToolChain] = {}
        self.execution_history: deque = deque(maxlen=1000)
        self.performance_metrics: Dict[str, Any] = defaultdict(list)
        
        # Circuit breakers for different tool categories
        self.circuit_breakers = {
            "external_api": CircuitBreaker(CircuitBreakerConfig(failure_threshold=3, timeout=120)),
            "data_processing": CircuitBreaker(CircuitBreakerConfig(failure_threshold=5, timeout=60)),
            "search": CircuitBreaker(CircuitBreakerConfig(failure_threshold=10, timeout=30))
        }
        
        # Parallel execution pool
        self.executor = ThreadPoolExecutor(max_workers=10)
        
        # Reflection agents for different types of analysis
        self.reflection_agents = {}
        self._initialize_reflection_system()
    
    def _initialize_reflection_system(self):
        """Initialize reflection and self-correction system."""
        # This would typically initialize specialized agents for reflection
        # For now, we'll use a simplified rule-based approach
        self.reflection_rules = {
            ReflectionType.RESULT_VALIDATION: self._validate_result_quality,
            ReflectionType.GOAL_ALIGNMENT: self._check_goal_alignment,
            ReflectionType.ERROR_ANALYSIS: self._analyze_errors,
            ReflectionType.PERFORMANCE_REVIEW: self._review_performance,
            ReflectionType.QUALITY_ASSESSMENT: self._assess_output_quality
        }
    
    async def create_tool_chain(self, 
                               chain_definition: Dict[str, Any],
                               strategy: ChainExecutionStrategy = ChainExecutionStrategy.SEQUENTIAL) -> ToolChain:
        """Create a tool execution chain from definition."""
        chain_id = chain_definition.get("id", str(uuid.uuid4()))
        name = chain_definition.get("name", f"Chain-{chain_id[:8]}")
        description = chain_definition.get("description", "")
        
        steps = []
        for step_def in chain_definition.get("steps", []):
            step = ToolChainStep(
                tool_name=step_def["tool_name"],
                parameters=step_def.get("parameters", {}),
                dependencies=step_def.get("dependencies", []),
                retry_policy=step_def.get("retry_policy"),
                timeout=step_def.get("timeout"),
                validation_rules=step_def.get("validation_rules", []),
                success_conditions=step_def.get("success_conditions", []),
                failure_handlers=step_def.get("failure_handlers", [])
            )
            steps.append(step)
        
        chain = ToolChain(
            chain_id=chain_id,
            name=name,
            description=description,
            steps=steps,
            strategy=strategy,
            max_retries=chain_definition.get("max_retries", 3),
            timeout=chain_definition.get("timeout", 300),
            reflection_enabled=chain_definition.get("reflection_enabled", True),
            self_correction_enabled=chain_definition.get("self_correction_enabled", True),
            parallel_limit=chain_definition.get("parallel_limit", 5)
        )
        
        self.active_chains[chain_id] = chain
        return chain
    
    async def execute_tool_chain(self, 
                                chain: ToolChain,
                                context: Dict[str, Any],
                                tenant_id: str) -> ChainExecutionResult:
        """Execute a tool chain with the specified strategy."""
        start_time = time.time()
        
        logger.info(f"Executing tool chain: {chain.name} ({chain.chain_id}) with strategy {chain.strategy.value}")
        
        try:
            if chain.strategy == ChainExecutionStrategy.SEQUENTIAL:
                result = await self._execute_sequential(chain, context, tenant_id)
            elif chain.strategy == ChainExecutionStrategy.PARALLEL:
                result = await self._execute_parallel(chain, context, tenant_id)
            elif chain.strategy == ChainExecutionStrategy.CONDITIONAL:
                result = await self._execute_conditional(chain, context, tenant_id)
            elif chain.strategy == ChainExecutionStrategy.PIPELINE:
                result = await self._execute_pipeline(chain, context, tenant_id)
            elif chain.strategy == ChainExecutionStrategy.SCATTER_GATHER:
                result = await self._execute_scatter_gather(chain, context, tenant_id)
            else:
                raise PlatformException("UnsupportedStrategy", f"Strategy {chain.strategy} not implemented")
            
            execution_time = time.time() - start_time
            result.execution_time = execution_time
            
            # Apply reflection if enabled
            if chain.reflection_enabled:
                reflections = await self._perform_reflection(chain, result, context)
                result.reflections = reflections
                
                # Apply self-correction if needed
                if chain.self_correction_enabled and any(r.corrections_needed for r in reflections):
                    corrected_result = await self._apply_self_correction(chain, result, context, tenant_id)
                    if corrected_result:
                        result = corrected_result
            
            # Record performance metrics
            self._record_performance_metrics(chain, result)
            
            # Add to execution history
            self.execution_history.append({
                "chain_id": chain.chain_id,
                "timestamp": datetime.utcnow().isoformat(),
                "success": result.success,
                "execution_time": execution_time,
                "strategy": chain.strategy.value
            })
            
            logger.info(f"Tool chain {chain.name} completed - Success: {result.success}, "
                       f"Time: {execution_time:.2f}s, Steps: {result.steps_completed}/{result.total_steps}")
            
            return result
            
        except Exception as e:
            execution_time = time.time() - start_time
            logger.error(f"Tool chain execution failed: {e}")
            
            return ChainExecutionResult(
                chain_id=chain.chain_id,
                success=False,
                execution_time=execution_time,
                steps_completed=0,
                total_steps=len(chain.steps),
                results={},
                errors=[str(e)],
                performance_metrics={"error_time": execution_time}
            )
    
    async def _execute_sequential(self, 
                                 chain: ToolChain, 
                                 context: Dict[str, Any],
                                 tenant_id: str) -> ChainExecutionResult:
        """Execute tools sequentially, one after another."""
        results = {}
        errors = []
        steps_completed = 0
        
        # Build execution context that accumulates results
        execution_context = context.copy()
        
        for step in chain.steps:
            try:
                # Get tool instance
                tool = await self._get_tool_instance(step.tool_name)
                if not tool:
                    error = f"Tool {step.tool_name} not found"
                    errors.append(error)
                    break
                
                # Prepare parameters with context substitution
                parameters = self._substitute_context_parameters(step.parameters, execution_context)
                
                # Execute tool with circuit breaker protection
                tool_result = await self._execute_tool_with_protection(tool, parameters, execution_context, tenant_id)
                
                results[step.tool_name] = tool_result
                steps_completed += 1
                
                # Validate result if rules specified
                if step.validation_rules and not self._validate_step_result(tool_result, step.validation_rules):
                    errors.append(f"Validation failed for {step.tool_name}")
                    if not tool_result.success:
                        break
                
                # Add result to execution context for next steps
                execution_context[f"{step.tool_name}_result"] = tool_result.data
                execution_context["last_result"] = tool_result.data
                
                # Check success conditions
                if step.success_conditions and not self._check_success_conditions(tool_result, step.success_conditions):
                    errors.append(f"Success conditions not met for {step.tool_name}")
                
            except Exception as e:
                error = f"Error executing {step.tool_name}: {e}"
                errors.append(error)
                logger.error(error)
                
                # Apply failure handlers if specified
                if step.failure_handlers:
                    await self._apply_failure_handlers(step.failure_handlers, e, execution_context)
                
                break
        
        return ChainExecutionResult(
            chain_id=chain.chain_id,
            success=len(errors) == 0 and steps_completed == len(chain.steps),
            execution_time=0.0,  # Will be set by caller
            steps_completed=steps_completed,
            total_steps=len(chain.steps),
            results=results,
            errors=errors
        )
    
    async def _execute_parallel(self, 
                               chain: ToolChain, 
                               context: Dict[str, Any],
                               tenant_id: str) -> ChainExecutionResult:
        """Execute independent tools in parallel."""
        # Build dependency graph
        dependency_graph = self._build_dependency_graph(chain.steps)
        
        results = {}
        errors = []
        completed_steps = set()
        execution_context = context.copy()
        
        # Execute tools in waves based on dependencies
        remaining_steps = set(range(len(chain.steps)))
        
        while remaining_steps:
            # Find steps that can execute now (dependencies satisfied)
            ready_steps = []
            for i in remaining_steps:
                step = chain.steps[i]
                if all(dep in completed_steps for dep_idx, dep in enumerate(chain.steps) if chain.steps[dep_idx].tool_name in step.dependencies):
                    ready_steps.append(i)
            
            if not ready_steps:
                errors.append("Circular dependency detected or unresolvable dependencies")
                break
            
            # Limit parallel execution
            parallel_batch = ready_steps[:chain.parallel_limit]
            
            # Create tasks for parallel execution
            tasks = []
            for step_idx in parallel_batch:
                step = chain.steps[step_idx]
                task = self._execute_step_async(step, execution_context, tenant_id)
                tasks.append((step_idx, task))
            
            # Execute batch in parallel
            batch_results = await asyncio.gather(*[task for _, task in tasks], return_exceptions=True)
            
            # Process results
            for (step_idx, _), result in zip(tasks, batch_results):
                step = chain.steps[step_idx]
                
                if isinstance(result, Exception):
                    errors.append(f"Error executing {step.tool_name}: {result}")
                else:
                    results[step.tool_name] = result
                    execution_context[f"{step.tool_name}_result"] = result.data
                    completed_steps.add(step_idx)
                
                remaining_steps.discard(step_idx)
        
        return ChainExecutionResult(
            chain_id=chain.chain_id,
            success=len(errors) == 0,
            execution_time=0.0,
            steps_completed=len(completed_steps),
            total_steps=len(chain.steps),
            results=results,
            errors=errors
        )
    
    async def _execute_conditional(self, 
                                  chain: ToolChain, 
                                  context: Dict[str, Any],
                                  tenant_id: str) -> ChainExecutionResult:
        """Execute tools based on conditional logic from previous results."""
        results = {}
        errors = []
        steps_completed = 0
        execution_context = context.copy()
        
        for step in chain.steps:
            # Check if step should execute based on conditions
            if step.dependencies:
                should_execute = self._evaluate_dependencies(step.dependencies, execution_context, results)
                if not should_execute:
                    continue
            
            try:
                tool = await self._get_tool_instance(step.tool_name)
                if not tool:
                    errors.append(f"Tool {step.tool_name} not found")
                    continue
                
                parameters = self._substitute_context_parameters(step.parameters, execution_context)
                tool_result = await self._execute_tool_with_protection(tool, parameters, execution_context, tenant_id)
                
                results[step.tool_name] = tool_result
                execution_context[f"{step.tool_name}_result"] = tool_result.data
                steps_completed += 1
                
            except Exception as e:
                errors.append(f"Error executing {step.tool_name}: {e}")
        
        return ChainExecutionResult(
            chain_id=chain.chain_id,
            success=len(errors) == 0,
            execution_time=0.0,
            steps_completed=steps_completed,
            total_steps=len([s for s in chain.steps if not s.dependencies or self._evaluate_dependencies(s.dependencies, execution_context, results)]),
            results=results,
            errors=errors
        )
    
    async def _execute_pipeline(self, 
                               chain: ToolChain, 
                               context: Dict[str, Any],
                               tenant_id: str) -> ChainExecutionResult:
        """Execute tools in pipeline mode where output flows from one tool to the next."""
        results = {}
        errors = []
        steps_completed = 0
        
        current_data = context.get("input_data", {})
        
        for step in chain.steps:
            try:
                tool = await self._get_tool_instance(step.tool_name)
                if not tool:
                    errors.append(f"Tool {step.tool_name} not found")
                    break
                
                # Use current data as input for this step
                parameters = step.parameters.copy()
                parameters["input_data"] = current_data
                
                tool_result = await self._execute_tool_with_protection(tool, parameters, context, tenant_id)
                
                results[step.tool_name] = tool_result
                steps_completed += 1
                
                # Pass result data to next step
                current_data = tool_result.data
                
                if not tool_result.success:
                    errors.append(f"Tool {step.tool_name} failed: {tool_result.error}")
                    break
                    
            except Exception as e:
                errors.append(f"Error executing {step.tool_name}: {e}")
                break
        
        return ChainExecutionResult(
            chain_id=chain.chain_id,
            success=len(errors) == 0 and steps_completed == len(chain.steps),
            execution_time=0.0,
            steps_completed=steps_completed,
            total_steps=len(chain.steps),
            results=results,
            errors=errors
        )
    
    async def _execute_scatter_gather(self, 
                                     chain: ToolChain, 
                                     context: Dict[str, Any],
                                     tenant_id: str) -> ChainExecutionResult:
        """Execute multiple tools and aggregate results."""
        # Execute all tools in parallel
        tasks = []
        for step in chain.steps:
            task = self._execute_step_async(step, context, tenant_id)
            tasks.append((step.tool_name, task))
        
        # Wait for all to complete
        task_results = await asyncio.gather(*[task for _, task in tasks], return_exceptions=True)
        
        # Process and aggregate results
        results = {}
        errors = []
        aggregated_data = {}
        
        for (tool_name, _), result in zip(tasks, task_results):
            if isinstance(result, Exception):
                errors.append(f"Error executing {tool_name}: {result}")
            else:
                results[tool_name] = result
                # Aggregate successful results
                if result.success:
                    aggregated_data[tool_name] = result.data
        
        # Create aggregated result
        final_result = ToolResult(
            success=len(errors) == 0,
            data={
                "aggregated_results": aggregated_data,
                "individual_results": {name: r.data for name, r in results.items()},
                "summary": {
                    "total_tools": len(chain.steps),
                    "successful_tools": len([r for r in results.values() if r.success]),
                    "failed_tools": len(errors)
                }
            },
            error="; ".join(errors) if errors else None,
            metadata={"aggregation_strategy": "scatter_gather"}
        )
        
        return ChainExecutionResult(
            chain_id=chain.chain_id,
            success=len(errors) == 0,
            execution_time=0.0,
            steps_completed=len(results),
            total_steps=len(chain.steps),
            results=results,
            errors=errors
        )
    
    async def _perform_reflection(self, 
                                 chain: ToolChain, 
                                 result: ChainExecutionResult,
                                 context: Dict[str, Any]) -> List[ReflectionResult]:
        """Perform reflection analysis on execution results."""
        reflections = []
        
        # Result validation reflection
        validation_result = await self.reflection_rules[ReflectionType.RESULT_VALIDATION](result, context)
        reflections.append(validation_result)
        
        # Goal alignment reflection
        if context.get("goals"):
            alignment_result = await self.reflection_rules[ReflectionType.GOAL_ALIGNMENT](result, context)
            reflections.append(alignment_result)
        
        # Error analysis if there were errors
        if result.errors:
            error_result = await self.reflection_rules[ReflectionType.ERROR_ANALYSIS](result, context)
            reflections.append(error_result)
        
        # Performance review
        performance_result = await self.reflection_rules[ReflectionType.PERFORMANCE_REVIEW](result, context)
        reflections.append(performance_result)
        
        # Quality assessment
        quality_result = await self.reflection_rules[ReflectionType.QUALITY_ASSESSMENT](result, context)
        reflections.append(quality_result)
        
        return reflections
    
    async def _apply_self_correction(self, 
                                   chain: ToolChain,
                                   result: ChainExecutionResult,
                                   context: Dict[str, Any],
                                   tenant_id: str) -> Optional[ChainExecutionResult]:
        """Apply self-correction based on reflection results."""
        corrections_to_apply = []
        
        for reflection in result.reflections:
            if reflection.corrections_needed:
                corrections_to_apply.extend(reflection.correction_actions)
        
        if not corrections_to_apply:
            return None
        
        logger.info(f"Applying {len(corrections_to_apply)} corrections to chain {chain.name}")
        
        # Create corrected chain
        corrected_chain = self._create_corrected_chain(chain, corrections_to_apply)
        
        # Execute corrected chain
        corrected_result = await self.execute_tool_chain(corrected_chain, context, tenant_id)
        corrected_result.corrections_applied = len(corrections_to_apply)
        
        return corrected_result
    
    # Helper methods for reflection system
    
    async def _validate_result_quality(self, result: ChainExecutionResult, context: Dict[str, Any]) -> ReflectionResult:
        """Validate the quality of execution results."""
        score = 1.0 if result.success else 0.5
        insights = []
        recommendations = []
        corrections_needed = False
        
        if not result.success:
            insights.append("Execution had failures")
            recommendations.append("Review error handling and retry policies")
            corrections_needed = True
        
        if result.steps_completed < result.total_steps:
            score -= 0.3
            insights.append(f"Only {result.steps_completed}/{result.total_steps} steps completed")
            recommendations.append("Improve dependency resolution and error recovery")
        
        return ReflectionResult(
            reflection_type=ReflectionType.RESULT_VALIDATION,
            success=score > 0.7,
            score=score,
            insights=insights,
            recommendations=recommendations,
            corrections_needed=corrections_needed,
            correction_actions=["retry_failed_steps", "improve_error_handling"] if corrections_needed else []
        )
    
    async def _check_goal_alignment(self, result: ChainExecutionResult, context: Dict[str, Any]) -> ReflectionResult:
        """Check if results align with stated goals."""
        goals = context.get("goals", [])
        if not goals:
            return ReflectionResult(
                reflection_type=ReflectionType.GOAL_ALIGNMENT,
                success=True,
                score=1.0,
                insights=["No explicit goals provided"],
                recommendations=[]
            )
        
        # Simple goal alignment check based on success and completeness
        alignment_score = 0.8 if result.success else 0.3
        
        return ReflectionResult(
            reflection_type=ReflectionType.GOAL_ALIGNMENT,
            success=alignment_score > 0.7,
            score=alignment_score,
            insights=[f"Goal alignment score: {alignment_score:.2f}"],
            recommendations=["Define more specific success criteria"] if alignment_score < 0.7 else [],
            corrections_needed=alignment_score < 0.5,
            correction_actions=["refine_goal_targeting"] if alignment_score < 0.5 else []
        )
    
    async def _analyze_errors(self, result: ChainExecutionResult, context: Dict[str, Any]) -> ReflectionResult:
        """Analyze errors for patterns and learning opportunities."""
        error_patterns = defaultdict(int)
        
        for error in result.errors:
            if "timeout" in error.lower():
                error_patterns["timeout"] += 1
            elif "rate limit" in error.lower():
                error_patterns["rate_limit"] += 1
            elif "not found" in error.lower():
                error_patterns["missing_resource"] += 1
            else:
                error_patterns["other"] += 1
        
        insights = [f"{pattern}: {count}" for pattern, count in error_patterns.items()]
        recommendations = []
        correction_actions = []
        
        if error_patterns["timeout"] > 0:
            recommendations.append("Increase timeout values or optimize tool performance")
            correction_actions.append("increase_timeouts")
        
        if error_patterns["rate_limit"] > 0:
            recommendations.append("Implement better rate limiting and backoff strategies")
            correction_actions.append("improve_rate_limiting")
        
        return ReflectionResult(
            reflection_type=ReflectionType.ERROR_ANALYSIS,
            success=len(result.errors) == 0,
            score=max(0.0, 1.0 - (len(result.errors) / result.total_steps)),
            insights=insights,
            recommendations=recommendations,
            corrections_needed=len(correction_actions) > 0,
            correction_actions=correction_actions
        )
    
    async def _review_performance(self, result: ChainExecutionResult, context: Dict[str, Any]) -> ReflectionResult:
        """Review performance metrics and identify optimization opportunities."""
        execution_time = result.execution_time
        expected_time = context.get("expected_execution_time", 60.0)  # Default 1 minute
        
        performance_score = min(1.0, expected_time / max(execution_time, 1.0))
        
        insights = [f"Execution time: {execution_time:.2f}s vs expected: {expected_time:.2f}s"]
        recommendations = []
        
        if execution_time > expected_time * 1.5:
            recommendations.append("Consider optimizing slow steps or increasing parallelism")
            recommendations.append("Review tool selection for performance")
        
        if result.steps_completed < result.total_steps:
            recommendations.append("Improve error recovery to complete more steps")
        
        return ReflectionResult(
            reflection_type=ReflectionType.PERFORMANCE_REVIEW,
            success=performance_score > 0.7,
            score=performance_score,
            insights=insights,
            recommendations=recommendations,
            corrections_needed=performance_score < 0.5,
            correction_actions=["optimize_performance"] if performance_score < 0.5 else []
        )
    
    async def _assess_output_quality(self, result: ChainExecutionResult, context: Dict[str, Any]) -> ReflectionResult:
        """Assess the quality of output data."""
        quality_score = 0.8  # Base quality score
        insights = []
        recommendations = []
        
        # Check if all expected outputs are present
        expected_outputs = context.get("expected_outputs", [])
        if expected_outputs:
            actual_outputs = set(result.results.keys())
            expected_set = set(expected_outputs)
            missing_outputs = expected_set - actual_outputs
            
            if missing_outputs:
                quality_score -= 0.3
                insights.append(f"Missing expected outputs: {missing_outputs}")
                recommendations.append("Ensure all required tools execute successfully")
        
        # Check for empty or null results
        empty_results = [name for name, tool_result in result.results.items() 
                        if not tool_result.data or tool_result.data == {}]
        
        if empty_results:
            quality_score -= 0.2
            insights.append(f"Tools with empty results: {empty_results}")
            recommendations.append("Review tools that produce empty results")
        
        return ReflectionResult(
            reflection_type=ReflectionType.QUALITY_ASSESSMENT,
            success=quality_score > 0.7,
            score=quality_score,
            insights=insights,
            recommendations=recommendations,
            corrections_needed=quality_score < 0.6,
            correction_actions=["improve_output_quality"] if quality_score < 0.6 else []
        )
    
    # Utility methods
    
    async def _get_tool_instance(self, tool_name: str) -> Optional[BaseTool]:
        """Get tool instance from registry."""
        return self.tool_registry.get_tool(tool_name)
    
    async def _execute_tool_with_protection(self, 
                                           tool: BaseTool,
                                           parameters: Dict[str, Any],
                                           context: Dict[str, Any],
                                           tenant_id: str) -> ToolResult:
        """Execute tool with circuit breaker protection."""
        tool_category = self._get_tool_category(tool)
        circuit_breaker = self.circuit_breakers.get(tool_category)
        
        if circuit_breaker:
            return await circuit_breaker.call(tool.execute, parameters, context)
        else:
            return await tool.execute(parameters, context)
    
    def _get_tool_category(self, tool: BaseTool) -> str:
        """Determine tool category for circuit breaker selection."""
        if hasattr(tool, 'tool_type'):
            if tool.tool_type.value == "external_api":
                return "external_api"
            elif tool.tool_type.value in ["search", "document"]:
                return "search"
        return "data_processing"
    
    async def _execute_step_async(self, 
                                 step: ToolChainStep, 
                                 context: Dict[str, Any],
                                 tenant_id: str) -> ToolResult:
        """Execute a single step asynchronously."""
        tool = await self._get_tool_instance(step.tool_name)
        if not tool:
            return ToolResult(
                success=False,
                data={},
                error=f"Tool {step.tool_name} not found"
            )
        
        parameters = self._substitute_context_parameters(step.parameters, context)
        return await self._execute_tool_with_protection(tool, parameters, context, tenant_id)
    
    def _substitute_context_parameters(self, 
                                     parameters: Dict[str, Any], 
                                     context: Dict[str, Any]) -> Dict[str, Any]:
        """Substitute context variables in parameters."""
        substituted = {}
        
        for key, value in parameters.items():
            if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
                # Context variable substitution
                var_name = value[2:-1]
                substituted[key] = context.get(var_name, value)
            else:
                substituted[key] = value
        
        return substituted
    
    def _build_dependency_graph(self, steps: List[ToolChainStep]) -> Dict[str, List[str]]:
        """Build dependency graph for parallel execution planning."""
        graph = {}
        tool_names = [step.tool_name for step in steps]
        
        for step in steps:
            graph[step.tool_name] = [dep for dep in step.dependencies if dep in tool_names]
        
        return graph
    
    def _validate_step_result(self, result: ToolResult, validation_rules: List[str]) -> bool:
        """Validate step result against validation rules."""
        for rule in validation_rules:
            if rule == "success_required" and not result.success:
                return False
            elif rule == "data_not_empty" and not result.data:
                return False
            elif rule.startswith("contains:"):
                required_key = rule.split(":", 1)[1]
                if required_key not in result.data:
                    return False
        
        return True
    
    def _check_success_conditions(self, result: ToolResult, conditions: List[str]) -> bool:
        """Check if result meets success conditions."""
        for condition in conditions:
            if condition == "must_succeed" and not result.success:
                return False
            # Add more condition types as needed
        
        return True
    
    def _evaluate_dependencies(self, 
                              dependencies: List[str], 
                              context: Dict[str, Any],
                              results: Dict[str, ToolResult]) -> bool:
        """Evaluate if dependencies are satisfied for conditional execution."""
        for dep in dependencies:
            if dep.startswith("if:"):
                # Conditional dependency
                condition = dep[3:]
                if not self._evaluate_condition(condition, context, results):
                    return False
            else:
                # Simple tool dependency
                if dep not in results or not results[dep].success:
                    return False
        
        return True
    
    def _evaluate_condition(self, 
                           condition: str, 
                           context: Dict[str, Any],
                           results: Dict[str, ToolResult]) -> bool:
        """Evaluate a conditional expression."""
        # Simple condition evaluation - can be expanded
        if "==" in condition:
            left, right = condition.split("==", 1)
            left_val = context.get(left.strip())
            right_val = right.strip().strip('"').strip("'")
            return str(left_val) == right_val
        
        # Add more condition types as needed
        return True
    
    async def _apply_failure_handlers(self, 
                                    handlers: List[str], 
                                    error: Exception,
                                    context: Dict[str, Any]):
        """Apply failure handlers for error recovery."""
        for handler in handlers:
            if handler == "log_error":
                logger.error(f"Failure handler - Error: {error}")
            elif handler == "continue_on_error":
                context["continue_on_error"] = True
            # Add more handler types as needed
    
    def _create_corrected_chain(self, 
                               original_chain: ToolChain,
                               corrections: List[str]) -> ToolChain:
        """Create a corrected version of the chain based on reflection feedback."""
        corrected_steps = original_chain.steps.copy()
        
        for correction in corrections:
            if correction == "increase_timeouts":
                for step in corrected_steps:
                    if step.timeout:
                        step.timeout *= 2
                    else:
                        step.timeout = 60
            elif correction == "retry_failed_steps":
                for step in corrected_steps:
                    if not step.retry_policy:
                        step.retry_policy = {"max_retries": 3, "backoff_factor": 2}
            # Add more correction types as needed
        
        corrected_chain = ToolChain(
            chain_id=f"{original_chain.chain_id}_corrected",
            name=f"{original_chain.name} (Corrected)",
            description=f"Corrected version of {original_chain.description}",
            steps=corrected_steps,
            strategy=original_chain.strategy,
            max_retries=original_chain.max_retries,
            timeout=original_chain.timeout,
            reflection_enabled=False,  # Disable reflection for corrected execution
            self_correction_enabled=False,
            parallel_limit=original_chain.parallel_limit
        )
        
        return corrected_chain
    
    def _record_performance_metrics(self, chain: ToolChain, result: ChainExecutionResult):
        """Record performance metrics for analysis and optimization."""
        metrics = {
            "chain_id": chain.chain_id,
            "strategy": chain.strategy.value,
            "execution_time": result.execution_time,
            "success_rate": result.steps_completed / result.total_steps,
            "error_count": len(result.errors),
            "corrections_applied": result.corrections_applied,
            "timestamp": datetime.utcnow().isoformat()
        }
        
        self.performance_metrics[chain.strategy.value].append(metrics)
    
    def get_performance_summary(self) -> Dict[str, Any]:
        """Get performance summary across all chain executions."""
        summary = {
            "total_executions": len(self.execution_history),
            "success_rate": len([h for h in self.execution_history if h["success"]]) / max(len(self.execution_history), 1),
            "average_execution_time": sum(h["execution_time"] for h in self.execution_history) / max(len(self.execution_history), 1),
            "strategy_performance": {}
        }
        
        for strategy, metrics in self.performance_metrics.items():
            if metrics:
                summary["strategy_performance"][strategy] = {
                    "executions": len(metrics),
                    "average_time": sum(m["execution_time"] for m in metrics) / len(metrics),
                    "success_rate": sum(m["success_rate"] for m in metrics) / len(metrics),
                    "average_error_count": sum(m["error_count"] for m in metrics) / len(metrics)
                }
        
        return summary
    
    async def cleanup(self):
        """Clean up resources."""
        if self.executor:
            self.executor.shutdown(wait=True)
        
        # Close circuit breakers
        for cb in self.circuit_breakers.values():
            # Circuit breakers don't need explicit cleanup in our implementation
            pass