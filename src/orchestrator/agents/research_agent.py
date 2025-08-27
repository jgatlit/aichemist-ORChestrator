"""
Research agent for data gathering and analysis.
"""
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
import asyncio

from langgraph import StateGraph, START, END
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
from langchain_openai import ChatOpenAI

from src.shared.logging import get_logger
from src.shared.config import get_settings
from src.orchestrator.agents.base_agent import BaseAgent, AgentState, AgentStatus

logger = get_logger(__name__)
settings = get_settings()


@dataclass
class ResearchAgentState(AgentState):
    """State for research agent."""
    research_topic: str = ""
    research_goals: List[str] = field(default_factory=list)
    gathered_data: List[Dict[str, Any]] = field(default_factory=list)
    analysis_results: Dict[str, Any] = field(default_factory=dict)
    report: str = ""
    tenant_id: str = ""
    
    def add_data_point(self, data: Dict[str, Any]) -> None:
        """Add gathered data point."""
        self.gathered_data.append(data)
        self.updated_at = datetime.now()
    
    def set_analysis(self, analysis: Dict[str, Any]) -> None:
        """Set analysis results."""
        self.analysis_results = analysis
        self.updated_at = datetime.now()
    
    def set_report(self, report: str) -> None:
        """Set final research report."""
        self.report = report
        self.updated_at = datetime.now()


class ResearchAgent(BaseAgent[ResearchAgentState]):
    """
    Research agent that gathers information and performs analysis.
    
    Workflow:
    1. Define research scope
    2. Gather data from multiple sources
    3. Analyze collected information
    4. Generate comprehensive report
    """
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__("research_agent", config)
        self.llm: Optional[ChatOpenAI] = None
        
    async def initialize(self) -> None:
        """Initialize research agent."""
        logger.info("Initializing research agent")
        
        try:
            # Initialize LLM for analysis
            self.llm = ChatOpenAI(
                model=settings.default_llm_model,
                temperature=settings.llm_temperature,
                max_tokens=settings.llm_max_tokens
            )
            
            await super().initialize()
            
        except Exception as e:
            logger.error(f"Failed to initialize research agent: {e}")
            raise
    
    def create_initial_state(self, 
                           research_topic: str,
                           research_goals: List[str],
                           tenant_id: str,
                           **kwargs) -> ResearchAgentState:
        """Create initial state for research."""
        state = ResearchAgentState(
            research_topic=research_topic,
            research_goals=research_goals,
            tenant_id=tenant_id
        )
        
        # Add initial system message
        system_msg = SystemMessage(content=f"""You are a research analyst conducting research on: {research_topic}

Research Goals:
{chr(10).join(f"- {goal}" for goal in research_goals)}

Your task is to:
1. Gather relevant information from available sources
2. Analyze the collected data systematically
3. Identify key insights and patterns
4. Generate a comprehensive research report""")
        
        state.add_message(system_msg)
        state.add_message(HumanMessage(content=f"Begin research on: {research_topic}"))
        
        return state
    
    def build_graph(self) -> StateGraph:
        """Build research agent state graph."""
        workflow = StateGraph(ResearchAgentState)
        
        # Define nodes
        workflow.add_node("plan_research", self._plan_research)
        workflow.add_node("gather_data", self._gather_data)
        workflow.add_node("analyze_data", self._analyze_data)
        workflow.add_node("generate_report", self._generate_report)
        
        # Define edges
        workflow.add_edge(START, "plan_research")
        workflow.add_edge("plan_research", "gather_data")
        workflow.add_edge("gather_data", "analyze_data")
        workflow.add_edge("analyze_data", "generate_report")
        workflow.add_edge("generate_report", END)
        
        return workflow.compile()
    
    async def _plan_research(self, state: ResearchAgentState) -> ResearchAgentState:
        """Plan the research approach and identify data sources."""
        try:
            state.set_status(AgentStatus.THINKING, "Planning research approach")
            
            logger.info(f"Planning research for topic: {state.research_topic}")
            
            # Use LLM to plan research approach
            planning_prompt = f"""Plan a research approach for the topic: "{state.research_topic}"

Goals:
{chr(10).join(f"- {goal}" for goal in state.research_goals)}

Please provide:
1. Key areas to investigate
2. Types of data to collect
3. Research methodology
4. Success criteria

Format your response as a structured plan."""
            
            messages = state.messages + [HumanMessage(content=planning_prompt)]
            response = await self.llm.ainvoke(messages)
            
            state.add_message(AIMessage(content=response.content))
            state.update_context(research_plan=response.content)
            
            logger.info("Research plan created")
            
            return state
            
        except Exception as e:
            logger.error(f"Research planning failed: {e}")
            state.set_error(f"Research planning failed: {str(e)}")
            return state
    
    async def _gather_data(self, state: ResearchAgentState) -> ResearchAgentState:
        """Gather data from available sources."""
        try:
            state.set_status(AgentStatus.ACTING, "Gathering research data")
            
            logger.info("Gathering research data")
            
            # In a full implementation, this would:
            # 1. Search internal knowledge bases
            # 2. Query external APIs
            # 3. Analyze documents
            # 4. Collect structured data
            
            # For now, simulate data gathering
            simulated_data = [
                {
                    "source": "internal_knowledge",
                    "type": "document",
                    "relevance_score": 0.85,
                    "summary": f"Key information about {state.research_topic} from internal documents"
                },
                {
                    "source": "external_api",
                    "type": "structured_data", 
                    "relevance_score": 0.78,
                    "summary": f"Statistical data related to {state.research_topic}"
                },
                {
                    "source": "analysis",
                    "type": "insight",
                    "relevance_score": 0.92,
                    "summary": f"Analytical insights on {state.research_topic} trends"
                }
            ]
            
            for data_point in simulated_data:
                state.add_data_point(data_point)
            
            state.update_context(data_sources=len(state.gathered_data))
            
            logger.info(f"Gathered {len(state.gathered_data)} data points")
            
            return state
            
        except Exception as e:
            logger.error(f"Data gathering failed: {e}")
            state.set_error(f"Data gathering failed: {str(e)}")
            return state
    
    async def _analyze_data(self, state: ResearchAgentState) -> ResearchAgentState:
        """Analyze the gathered data."""
        try:
            state.set_status(AgentStatus.THINKING, "Analyzing data")
            
            logger.info("Analyzing gathered data")
            
            # Prepare data summary for LLM analysis
            data_summary = self._format_data_for_analysis(state.gathered_data)
            
            analysis_prompt = f"""Analyze the following research data for the topic: "{state.research_topic}"

Data Summary:
{data_summary}

Research Goals:
{chr(10).join(f"- {goal}" for goal in state.research_goals)}

Please provide:
1. Key findings and insights
2. Patterns and trends identified
3. Gaps in the data
4. Recommendations
5. Confidence level in findings

Format as a structured analysis."""
            
            messages = state.messages + [HumanMessage(content=analysis_prompt)]
            response = await self.llm.ainvoke(messages)
            
            # Parse analysis results
            analysis_results = {
                "summary": response.content,
                "data_points_analyzed": len(state.gathered_data),
                "analysis_timestamp": datetime.now(),
                "confidence_indicators": self._extract_confidence_indicators(response.content)
            }
            
            state.set_analysis(analysis_results)
            state.add_message(AIMessage(content=response.content))
            
            logger.info("Data analysis completed")
            
            return state
            
        except Exception as e:
            logger.error(f"Data analysis failed: {e}")
            state.set_error(f"Data analysis failed: {str(e)}")
            return state
    
    async def _generate_report(self, state: ResearchAgentState) -> ResearchAgentState:
        """Generate final research report."""
        try:
            state.set_status(AgentStatus.ACTING, "Generating research report")
            
            logger.info("Generating final research report")
            
            # Create comprehensive report prompt
            report_prompt = f"""Generate a comprehensive research report based on the analysis conducted.

Research Topic: {state.research_topic}

Research Goals:
{chr(10).join(f"- {goal}" for goal in state.research_goals)}

Analysis Results:
{state.analysis_results.get('summary', 'No analysis available')}

Please create a professional research report with:
1. Executive Summary
2. Research Methodology
3. Key Findings
4. Data Analysis
5. Conclusions and Recommendations
6. Next Steps

Format as a well-structured report suitable for stakeholders."""
            
            messages = state.messages + [HumanMessage(content=report_prompt)]
            response = await self.llm.ainvoke(messages)
            
            state.set_report(response.content)
            state.add_message(AIMessage(content=response.content))
            state.set_status(AgentStatus.COMPLETED, "Research report complete")
            
            # Update final context
            state.update_context(
                report_length=len(response.content),
                total_data_points=len(state.gathered_data),
                research_duration=(datetime.now() - state.created_at).total_seconds()
            )
            
            logger.info("Research report generated successfully")
            
            return state
            
        except Exception as e:
            logger.error(f"Report generation failed: {e}")
            state.set_error(f"Report generation failed: {str(e)}")
            return state
    
    def _format_data_for_analysis(self, data_points: List[Dict[str, Any]]) -> str:
        """Format gathered data for LLM analysis."""
        formatted_data = []
        
        for i, data_point in enumerate(data_points, 1):
            source = data_point.get("source", "unknown")
            data_type = data_point.get("type", "unknown")
            relevance = data_point.get("relevance_score", 0.0)
            summary = data_point.get("summary", "No summary available")
            
            formatted_data.append(f"""Data Point {i}:
Source: {source}
Type: {data_type}
Relevance: {relevance:.2f}
Summary: {summary}

---""")
        
        return "\n".join(formatted_data)
    
    def _extract_confidence_indicators(self, analysis_text: str) -> Dict[str, Any]:
        """Extract confidence indicators from analysis text."""
        text_lower = analysis_text.lower()
        
        confidence_indicators = {
            "high_confidence_phrases": sum(1 for phrase in ["high confidence", "strong evidence", "clear pattern"] if phrase in text_lower),
            "uncertainty_phrases": sum(1 for phrase in ["uncertain", "unclear", "limited data"] if phrase in text_lower),
            "recommendation_strength": "strong" if "strongly recommend" in text_lower else "moderate" if "recommend" in text_lower else "weak"
        }
        
        return confidence_indicators
    
    async def conduct_research(self,
                              research_topic: str,
                              research_goals: List[str],
                              tenant_id: str,
                              **kwargs) -> Dict[str, Any]:
        """Convenience method for conducting research."""
        initial_state = self.create_initial_state(
            research_topic=research_topic,
            research_goals=research_goals,
            tenant_id=tenant_id,
            **kwargs
        )
        
        final_state = await self.run(initial_state)
        
        return {
            "topic": final_state.research_topic,
            "goals": final_state.research_goals,
            "report": final_state.report,
            "analysis": final_state.analysis_results,
            "data_points": len(final_state.gathered_data),
            "status": final_state.status.value,
            "error": final_state.error,
            "context": final_state.context
        }