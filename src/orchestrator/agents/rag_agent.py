"""
RAG-powered agent for knowledge-based question answering.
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
from src.rag import HybridSearchService, SearchRequest

logger = get_logger(__name__)
settings = get_settings()


@dataclass
class RAGAgentState(AgentState):
    """State for RAG agent with knowledge context."""
    query: str = ""
    context_documents: List[Dict[str, Any]] = field(default_factory=list)
    answer: str = ""
    confidence_score: float = 0.0
    search_performed: bool = False
    tenant_id: str = ""
    project_id: Optional[str] = None
    
    def add_context_document(self, doc: Dict[str, Any]) -> None:
        """Add a context document to the state."""
        self.context_documents.append(doc)
        self.updated_at = datetime.now()
    
    def set_answer(self, answer: str, confidence: float = 0.0) -> None:
        """Set the final answer with confidence score."""
        self.answer = answer
        self.confidence_score = confidence
        self.updated_at = datetime.now()


class RAGAgent(BaseAgent[RAGAgentState]):
    """
    RAG-powered agent that combines retrieval and generation.
    
    Workflow:
    1. Receive query
    2. Search knowledge base
    3. Retrieve relevant context
    4. Generate answer using LLM
    5. Return structured response
    """
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__("rag_agent", config)
        self.search_service: Optional[HybridSearchService] = None
        self.llm: Optional[ChatOpenAI] = None
        
    async def initialize(self) -> None:
        """Initialize RAG agent with search service and LLM."""
        logger.info("Initializing RAG agent")
        
        try:
            # Initialize search service
            self.search_service = HybridSearchService()
            await self.search_service.initialize()
            
            # Initialize LLM
            self.llm = ChatOpenAI(
                model=settings.default_llm_model,
                temperature=settings.llm_temperature,
                max_tokens=settings.llm_max_tokens
            )
            
            await super().initialize()
            
        except Exception as e:
            logger.error(f"Failed to initialize RAG agent: {e}")
            raise
    
    def create_initial_state(self, 
                           query: str,
                           tenant_id: str,
                           project_id: Optional[str] = None,
                           **kwargs) -> RAGAgentState:
        """Create initial state for RAG processing."""
        state = RAGAgentState(
            query=query,
            tenant_id=tenant_id,
            project_id=project_id
        )
        
        # Add initial system message
        system_msg = SystemMessage(content="""You are a helpful AI assistant that answers questions based on provided context.
        
Guidelines:
- Use only the provided context to answer questions
- If the context doesn't contain relevant information, say so clearly
- Provide specific, accurate answers based on the documents
- Include confidence in your assessment
- Cite relevant parts of the context when possible""")
        
        state.add_message(system_msg)
        state.add_message(HumanMessage(content=query))
        
        return state
    
    def build_graph(self) -> StateGraph:
        """Build the RAG agent state graph."""
        workflow = StateGraph(RAGAgentState)
        
        # Define nodes
        workflow.add_node("search_knowledge", self._search_knowledge)
        workflow.add_node("generate_answer", self._generate_answer)
        workflow.add_node("evaluate_answer", self._evaluate_answer)
        
        # Define edges
        workflow.add_edge(START, "search_knowledge")
        workflow.add_edge("search_knowledge", "generate_answer")
        workflow.add_edge("generate_answer", "evaluate_answer")
        workflow.add_edge("evaluate_answer", END)
        
        return workflow.compile()
    
    async def _search_knowledge(self, state: RAGAgentState) -> RAGAgentState:
        """Search knowledge base for relevant context."""
        try:
            state.set_status(AgentStatus.ACTING, "Searching knowledge base")
            
            logger.info(f"Searching knowledge base for query: {state.query[:100]}")
            
            # Create search request
            search_request = SearchRequest(
                query=state.query,
                tenant_id=state.tenant_id,
                project_id=state.project_id,
                limit=self.config.get("search_limit", 5),
                similarity_threshold=self.config.get("similarity_threshold", 0.7),
                vector_weight=self.config.get("vector_weight", 0.7),
                text_weight=self.config.get("text_weight", 0.3)
            )
            
            # Perform search
            search_result = await self.search_service.search(search_request)
            
            # Add context documents to state
            for result in search_result.results:
                context_doc = {
                    "content": result.content,
                    "similarity_score": result.similarity_score,
                    "metadata": result.metadata,
                    "chunk_id": result.chunk_id,
                    "semantic_density": result.semantic_density
                }
                state.add_context_document(context_doc)
            
            state.search_performed = True
            state.update_context(
                search_time=search_result.processing_time,
                total_results=search_result.total_results
            )
            
            logger.info(f"Found {len(state.context_documents)} relevant documents")
            
            return state
            
        except Exception as e:
            logger.error(f"Knowledge search failed: {e}")
            state.set_error(f"Knowledge search failed: {str(e)}")
            return state
    
    async def _generate_answer(self, state: RAGAgentState) -> RAGAgentState:
        """Generate answer using LLM and retrieved context."""
        try:
            state.set_status(AgentStatus.THINKING, "Generating answer")
            
            logger.info("Generating answer using LLM")
            
            if not state.context_documents:
                state.set_answer("I couldn't find any relevant information to answer your question.", 0.0)
                return state
            
            # Prepare context for LLM
            context_text = self._format_context(state.context_documents)
            
            # Create prompt with context
            context_msg = SystemMessage(content=f"""Based on the following context documents, please answer the user's question.

Context Documents:
{context_text}

Guidelines:
- Provide a clear, direct answer based on the context
- If the context doesn't fully address the question, mention what information is available
- Include confidence in your answer (High/Medium/Low)
- Be specific and cite relevant parts of the context""")
            
            messages = [context_msg] + state.messages
            
            # Generate response
            response = await self.llm.ainvoke(messages)
            
            # Extract confidence score from response (simple heuristic)
            confidence = self._extract_confidence(response.content, state.context_documents)
            
            state.set_answer(response.content, confidence)
            state.add_message(AIMessage(content=response.content))
            
            logger.info(f"Answer generated with confidence: {confidence}")
            
            return state
            
        except Exception as e:
            logger.error(f"Answer generation failed: {e}")
            state.set_error(f"Answer generation failed: {str(e)}")
            return state
    
    async def _evaluate_answer(self, state: RAGAgentState) -> RAGAgentState:
        """Evaluate the quality of the generated answer."""
        try:
            state.set_status(AgentStatus.THINKING, "Evaluating answer")
            
            # Simple evaluation metrics
            evaluation = {
                "answer_length": len(state.answer),
                "context_used": len(state.context_documents),
                "search_quality": sum(doc["similarity_score"] for doc in state.context_documents) / len(state.context_documents) if state.context_documents else 0,
                "confidence_score": state.confidence_score
            }
            
            state.update_context(evaluation=evaluation)
            state.set_status(AgentStatus.COMPLETED, "Answer evaluation complete")
            
            logger.info(f"Answer evaluation completed: {evaluation}")
            
            return state
            
        except Exception as e:
            logger.error(f"Answer evaluation failed: {e}")
            state.set_error(f"Answer evaluation failed: {str(e)}")
            return state
    
    def _format_context(self, context_documents: List[Dict[str, Any]]) -> str:
        """Format context documents for LLM prompt."""
        formatted_context = []
        
        for i, doc in enumerate(context_documents, 1):
            similarity = doc.get("similarity_score", 0.0)
            content = doc.get("content", "")
            
            formatted_context.append(f"""Document {i} (Relevance: {similarity:.2f}):
{content}

---""")
        
        return "\n".join(formatted_context)
    
    def _extract_confidence(self, answer: str, context_documents: List[Dict[str, Any]]) -> float:
        """Extract confidence score from answer and context."""
        # Simple heuristic for confidence calculation
        base_confidence = 0.5
        
        # Boost confidence based on context quality
        if context_documents:
            avg_similarity = sum(doc.get("similarity_score", 0) for doc in context_documents) / len(context_documents)
            base_confidence += avg_similarity * 0.3
        
        # Check for confidence indicators in answer
        answer_lower = answer.lower()
        if any(phrase in answer_lower for phrase in ["high confidence", "very likely", "definitely", "certain"]):
            base_confidence += 0.2
        elif any(phrase in answer_lower for phrase in ["medium confidence", "likely", "probably"]):
            base_confidence += 0.1
        elif any(phrase in answer_lower for phrase in ["low confidence", "uncertain", "might", "possibly"]):
            base_confidence -= 0.1
        
        # Ensure confidence is within [0, 1]
        return max(0.0, min(1.0, base_confidence))
    
    async def ask_question(self, 
                          query: str,
                          tenant_id: str,
                          project_id: Optional[str] = None,
                          **kwargs) -> Dict[str, Any]:
        """Convenience method for asking questions."""
        initial_state = self.create_initial_state(
            query=query,
            tenant_id=tenant_id,
            project_id=project_id,
            **kwargs
        )
        
        final_state = await self.run(initial_state)
        
        return {
            "query": final_state.query,
            "answer": final_state.answer,
            "confidence_score": final_state.confidence_score,
            "context_documents": final_state.context_documents,
            "evaluation": final_state.context.get("evaluation", {}),
            "status": final_state.status.value,
            "error": final_state.error
        }