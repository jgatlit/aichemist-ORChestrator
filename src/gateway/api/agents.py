"""
Agent orchestration API endpoints.
"""
from typing import Dict, Any, List, Optional
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field

from src.shared.logging import get_logger
from src.shared.auth import get_current_tenant, TenantInfo
from src.orchestrator.agents import AgentOrchestrator

logger = get_logger(__name__)
router = APIRouter(prefix="/agents", tags=["Agent Orchestration"])
security = HTTPBearer()

# Global orchestrator instance
orchestrator: Optional[AgentOrchestrator] = None


async def get_orchestrator() -> AgentOrchestrator:
    """Get initialized orchestrator instance."""
    global orchestrator
    if orchestrator is None:
        orchestrator = AgentOrchestrator()
        
        # Register available agents
        try:
            from src.orchestrator.agents.rag_agent import RAGAgent
            from src.orchestrator.agents.research_agent import ResearchAgent
            
            # Initialize agents with default config
            rag_agent = RAGAgent(config={"search_limit": 5, "similarity_threshold": 0.7})
            research_agent = ResearchAgent(config={"max_data_points": 10})
            
            orchestrator.register_agent(rag_agent)
            orchestrator.register_agent(research_agent)
            
            # Initialize all agents
            await orchestrator.initialize_agents()
            
            logger.info("Agent orchestrator initialized with all agents")
            
        except Exception as e:
            logger.error(f"Failed to initialize orchestrator: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Agent orchestration service unavailable: {str(e)}"
            )
    
    return orchestrator


# Request/Response models
class RAGQueryRequest(BaseModel):
    """Request model for RAG agent queries."""
    query: str = Field(..., description="Question to ask the RAG agent")
    project_id: Optional[str] = Field(None, description="Limit search to specific project")
    search_limit: int = Field(default=5, ge=1, le=20, description="Maximum search results to use")
    similarity_threshold: float = Field(default=0.7, ge=0.0, le=1.0, description="Minimum similarity threshold")


class ResearchRequest(BaseModel):
    """Request model for research agent."""
    topic: str = Field(..., description="Research topic")
    goals: List[str] = Field(..., description="Research goals and objectives")
    max_data_points: int = Field(default=10, ge=1, le=50, description="Maximum data points to gather")


class AgentResponse(BaseModel):
    """Generic agent response model."""
    success: bool
    agent_name: str
    execution_time: float
    status: str
    result: Dict[str, Any]
    error: Optional[str] = None


class OrchestatorStatsResponse(BaseModel):
    """Orchestrator statistics response."""
    success: bool
    registered_agents: int
    active_executions: int
    total_executions: int
    agents: Dict[str, Dict[str, Any]]


# API Endpoints
@router.post("/rag/ask", response_model=AgentResponse)
async def ask_rag_agent(
    request: RAGQueryRequest,
    tenant_info: TenantInfo = Depends(get_current_tenant),
    orchestrator_service: AgentOrchestrator = Depends(get_orchestrator)
):
    """
    Ask a question using the RAG agent.
    
    The RAG agent will search the knowledge base for relevant context
    and generate an answer based on the retrieved information.
    """
    try:
        logger.info(
            "RAG agent query requested",
            tenant_id=tenant_info.tenant_id,
            query=request.query[:100] + "..." if len(request.query) > 100 else request.query
        )
        
        start_time = datetime.now()
        
        # Get RAG agent and execute
        rag_agent = orchestrator_service.agents.get("rag_agent")
        if not rag_agent:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="RAG agent not available"
            )
        
        # Execute RAG query
        result = await rag_agent.ask_question(
            query=request.query,
            tenant_id=tenant_info.tenant_id,
            project_id=request.project_id,
            search_limit=request.search_limit,
            similarity_threshold=request.similarity_threshold
        )
        
        execution_time = (datetime.now() - start_time).total_seconds()
        
        logger.info(
            "RAG agent query completed",
            tenant_id=tenant_info.tenant_id,
            status=result.get("status"),
            execution_time=execution_time
        )
        
        return AgentResponse(
            success=True,
            agent_name="rag_agent",
            execution_time=execution_time,
            status=result.get("status", "unknown"),
            result=result
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "RAG agent query failed",
            error=str(e),
            tenant_id=tenant_info.tenant_id,
            exc_info=e
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"RAG agent execution failed: {str(e)}"
        )


@router.post("/research", response_model=AgentResponse)
async def conduct_research(
    request: ResearchRequest,
    tenant_info: TenantInfo = Depends(get_current_tenant),
    orchestrator_service: AgentOrchestrator = Depends(get_orchestrator)
):
    """
    Conduct research using the research agent.
    
    The research agent will gather information, analyze data,
    and generate a comprehensive research report.
    """
    try:
        logger.info(
            "Research agent requested",
            tenant_id=tenant_info.tenant_id,
            topic=request.topic,
            goals=len(request.goals)
        )
        
        start_time = datetime.now()
        
        # Get research agent and execute
        research_agent = orchestrator_service.agents.get("research_agent")
        if not research_agent:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Research agent not available"
            )
        
        # Execute research
        result = await research_agent.conduct_research(
            research_topic=request.topic,
            research_goals=request.goals,
            tenant_id=tenant_info.tenant_id,
            max_data_points=request.max_data_points
        )
        
        execution_time = (datetime.now() - start_time).total_seconds()
        
        logger.info(
            "Research agent completed",
            tenant_id=tenant_info.tenant_id,
            status=result.get("status"),
            execution_time=execution_time
        )
        
        return AgentResponse(
            success=True,
            agent_name="research_agent",
            execution_time=execution_time,
            status=result.get("status", "unknown"),
            result=result
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Research agent execution failed",
            error=str(e),
            tenant_id=tenant_info.tenant_id,
            exc_info=e
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Research agent execution failed: {str(e)}"
        )


@router.get("/list")
async def list_available_agents(
    tenant_info: TenantInfo = Depends(get_current_tenant),
    orchestrator_service: AgentOrchestrator = Depends(get_orchestrator)
):
    """
    List all available agents and their capabilities.
    """
    try:
        agents_info = {}
        
        for name, agent in orchestrator_service.agents.items():
            agents_info[name] = {
                "name": agent.name,
                "initialized": agent._initialized,
                "config": agent.config,
                "description": agent.__doc__.strip() if agent.__doc__ else "No description available"
            }
        
        return {
            "success": True,
            "agents": agents_info,
            "total_agents": len(agents_info)
        }
        
    except Exception as e:
        logger.error(f"Failed to list agents: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list agents: {str(e)}"
        )


@router.get("/stats", response_model=OrchestatorStatsResponse)
async def get_orchestrator_stats(
    tenant_info: TenantInfo = Depends(get_current_tenant),
    orchestrator_service: AgentOrchestrator = Depends(get_orchestrator)
):
    """
    Get orchestrator statistics and metrics.
    
    Includes information about registered agents, active executions,
    and performance metrics.
    """
    try:
        stats = orchestrator_service.get_orchestrator_stats()
        
        return OrchestatorStatsResponse(
            success=True,
            registered_agents=stats["registered_agents"],
            active_executions=stats["active_executions"],
            total_executions=stats["total_executions"],
            agents=stats["agents"]
        )
        
    except Exception as e:
        logger.error(f"Failed to get orchestrator stats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get orchestrator stats: {str(e)}"
        )


@router.get("/health")
async def agent_health_check():
    """
    Health check endpoint for agent orchestration service.
    """
    try:
        orchestrator_service = await get_orchestrator()
        
        health_status = {
            "status": "healthy",
            "service": "Agent Orchestration",
            "registered_agents": len(orchestrator_service.agents),
            "active_executions": len([
                e for e in orchestrator_service.active_executions.values() 
                if e["status"] == "running"
            ]),
            "timestamp": datetime.now().isoformat()
        }
        
        # Check individual agent health
        agent_health = {}
        for name, agent in orchestrator_service.agents.items():
            agent_health[name] = {
                "initialized": agent._initialized,
                "name": agent.name
            }
        
        health_status["agents"] = agent_health
        
        return health_status
        
    except Exception as e:
        logger.error(f"Agent health check failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Agent orchestration service unhealthy: {str(e)}"
        )