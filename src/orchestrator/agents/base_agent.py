"""
Base Agent class for LangGraph orchestration.
"""
from typing import Dict, Any, List, Optional, TypeVar, Generic
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from langgraph import StateGraph, START, END
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage

from src.shared.logging import get_logger

logger = get_logger(__name__)

StateT = TypeVar('StateT')


class AgentStatus(Enum):
    """Agent execution status."""
    IDLE = "idle"
    THINKING = "thinking" 
    ACTING = "acting"
    WAITING = "waiting"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class AgentState:
    """Base state for all agents."""
    messages: List[BaseMessage] = field(default_factory=list)
    context: Dict[str, Any] = field(default_factory=dict)
    status: AgentStatus = AgentStatus.IDLE
    current_step: str = ""
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    
    def add_message(self, message: BaseMessage) -> None:
        """Add a message to the state."""
        self.messages.append(message)
        self.updated_at = datetime.now()
    
    def set_status(self, status: AgentStatus, step: str = "") -> None:
        """Update agent status."""
        self.status = status
        self.current_step = step
        self.updated_at = datetime.now()
    
    def set_error(self, error: str) -> None:
        """Set error state."""
        self.error = error
        self.status = AgentStatus.FAILED
        self.updated_at = datetime.now()
    
    def update_context(self, **kwargs) -> None:
        """Update context with new data."""
        self.context.update(kwargs)
        self.updated_at = datetime.now()


class BaseAgent(ABC, Generic[StateT]):
    """
    Base agent class for LangGraph orchestration.
    
    Provides common functionality for all agents including:
    - State management
    - Error handling
    - Logging
    - Graph construction
    """
    
    def __init__(self, name: str, config: Optional[Dict[str, Any]] = None):
        self.name = name
        self.config = config or {}
        self.graph: Optional[StateGraph] = None
        self._initialized = False
        
    @abstractmethod
    def create_initial_state(self, **kwargs) -> StateT:
        """Create initial state for the agent."""
        pass
    
    @abstractmethod
    def build_graph(self) -> StateGraph:
        """Build the LangGraph state graph."""
        pass
    
    async def initialize(self) -> None:
        """Initialize the agent and build the graph."""
        if not self._initialized:
            logger.info(f"Initializing agent: {self.name}")
            
            try:
                self.graph = self.build_graph()
                self._initialized = True
                logger.info(f"Agent {self.name} initialized successfully")
                
            except Exception as e:
                logger.error(f"Failed to initialize agent {self.name}: {e}")
                raise
    
    async def run(self, initial_state: StateT, **kwargs) -> StateT:
        """Execute the agent with given initial state."""
        if not self._initialized:
            await self.initialize()
        
        try:
            logger.info(f"Starting agent execution: {self.name}")
            
            # Update initial state status
            if hasattr(initial_state, 'set_status'):
                initial_state.set_status(AgentStatus.THINKING, "Starting execution")
            
            # Run the graph
            result = await self.graph.ainvoke(initial_state, **kwargs)
            
            logger.info(f"Agent execution completed: {self.name}")
            return result
            
        except Exception as e:
            logger.error(f"Agent execution failed: {self.name}, error: {e}")
            
            # Set error state if possible
            if hasattr(initial_state, 'set_error'):
                initial_state.set_error(str(e))
            
            raise
    
    async def stream(self, initial_state: StateT, **kwargs):
        """Stream agent execution with intermediate states."""
        if not self._initialized:
            await self.initialize()
        
        try:
            logger.info(f"Starting streamed execution: {self.name}")
            
            async for state in self.graph.astream(initial_state, **kwargs):
                yield state
                
        except Exception as e:
            logger.error(f"Streamed execution failed: {self.name}, error: {e}")
            raise
    
    def get_graph_visualization(self) -> str:
        """Get ASCII visualization of the graph."""
        if not self.graph:
            return "Graph not initialized"
        
        try:
            # This would normally use mermaid or another visualization tool
            # For now, return basic information
            nodes = list(self.graph.nodes.keys()) if hasattr(self.graph, 'nodes') else []
            return f"Graph: {self.name}\nNodes: {', '.join(nodes)}"
            
        except Exception as e:
            logger.warning(f"Could not generate graph visualization: {e}")
            return f"Graph: {self.name} (visualization unavailable)"
    
    def validate_state(self, state: StateT) -> bool:
        """Validate state structure."""
        try:
            # Basic validation - can be overridden by subclasses
            if not hasattr(state, 'status'):
                logger.warning(f"State missing status attribute in agent {self.name}")
                return False
            
            return True
            
        except Exception as e:
            logger.error(f"State validation failed: {e}")
            return False
    
    def get_metrics(self) -> Dict[str, Any]:
        """Get agent performance metrics."""
        return {
            "name": self.name,
            "initialized": self._initialized,
            "config": self.config,
            "graph_nodes": len(self.graph.nodes) if self.graph and hasattr(self.graph, 'nodes') else 0
        }


class AgentOrchestrator:
    """
    Orchestrates multiple agents and manages their lifecycle.
    """
    
    def __init__(self):
        self.agents: Dict[str, BaseAgent] = {}
        self.active_executions: Dict[str, Any] = {}
        
    def register_agent(self, agent: BaseAgent) -> None:
        """Register an agent with the orchestrator."""
        logger.info(f"Registering agent: {agent.name}")
        self.agents[agent.name] = agent
    
    async def initialize_agents(self) -> None:
        """Initialize all registered agents."""
        logger.info(f"Initializing {len(self.agents)} agents")
        
        for name, agent in self.agents.items():
            try:
                await agent.initialize()
            except Exception as e:
                logger.error(f"Failed to initialize agent {name}: {e}")
                raise
    
    async def execute_agent(self, agent_name: str, initial_state: Any, **kwargs) -> Any:
        """Execute a specific agent."""
        if agent_name not in self.agents:
            raise ValueError(f"Agent {agent_name} not registered")
        
        agent = self.agents[agent_name]
        execution_id = f"{agent_name}_{datetime.now().timestamp()}"
        
        try:
            self.active_executions[execution_id] = {
                "agent_name": agent_name,
                "started_at": datetime.now(),
                "status": "running"
            }
            
            result = await agent.run(initial_state, **kwargs)
            
            self.active_executions[execution_id]["status"] = "completed"
            self.active_executions[execution_id]["completed_at"] = datetime.now()
            
            return result
            
        except Exception as e:
            self.active_executions[execution_id]["status"] = "failed"
            self.active_executions[execution_id]["error"] = str(e)
            raise
        
        finally:
            # Cleanup old executions (keep last 100)
            if len(self.active_executions) > 100:
                oldest_keys = sorted(self.active_executions.keys())[:50]
                for key in oldest_keys:
                    del self.active_executions[key]
    
    def get_orchestrator_stats(self) -> Dict[str, Any]:
        """Get orchestrator statistics."""
        return {
            "registered_agents": len(self.agents),
            "active_executions": len([e for e in self.active_executions.values() if e["status"] == "running"]),
            "total_executions": len(self.active_executions),
            "agents": {name: agent.get_metrics() for name, agent in self.agents.items()}
        }