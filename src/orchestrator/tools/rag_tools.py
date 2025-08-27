"""
RAG-specific tools for agent tool calling.
"""
from typing import Dict, Any, List, Optional
import json

from src.shared.logging import get_logger
from src.orchestrator.tools.base_tools import BaseTool, ToolType, ToolParameter, ToolResult
from src.rag import HybridSearchService, SearchRequest, IngestRequest

logger = get_logger(__name__)


class SearchKnowledgeBaseTool(BaseTool):
    """
    Tool for searching the knowledge base using RAG.
    """
    
    def __init__(self):
        parameters = [
            ToolParameter(
                name="query",
                type="string", 
                description="The search query or question to find relevant information"
            ),
            ToolParameter(
                name="tenant_id",
                type="string",
                description="Tenant ID for multi-tenant isolation"
            ),
            ToolParameter(
                name="project_id",
                type="string",
                description="Optional project ID to limit search scope",
                required=False
            ),
            ToolParameter(
                name="limit",
                type="integer",
                description="Maximum number of search results to return (1-20)",
                required=False,
                default=5
            ),
            ToolParameter(
                name="similarity_threshold",
                type="number",
                description="Minimum similarity score for results (0.0-1.0)",
                required=False,
                default=0.7
            )
        ]
        
        super().__init__(
            name="search_knowledge_base",
            description="Search the knowledge base for information relevant to a query",
            tool_type=ToolType.SEARCH,
            parameters=parameters
        )
        
        self.search_service: Optional[HybridSearchService] = None
    
    async def initialize(self) -> None:
        """Initialize the search service."""
        try:
            self.search_service = HybridSearchService()
            await self.search_service.initialize()
            await super().initialize()
            
        except Exception as e:
            logger.error(f"Failed to initialize search service: {e}")
            raise
    
    async def execute(self, **kwargs) -> ToolResult:
        """Execute knowledge base search."""
        try:
            query = kwargs["query"]
            tenant_id = kwargs["tenant_id"]
            project_id = kwargs.get("project_id")
            limit = kwargs.get("limit", 5)
            similarity_threshold = kwargs.get("similarity_threshold", 0.7)
            
            logger.info(f"Searching knowledge base: {query[:100]}")
            
            # Create search request
            search_request = SearchRequest(
                query=query,
                tenant_id=tenant_id,
                project_id=project_id,
                limit=min(limit, 20),  # Cap at 20
                similarity_threshold=max(0.0, min(1.0, similarity_threshold))  # Clamp 0-1
            )
            
            # Execute search
            search_result = await self.search_service.search(search_request)
            
            # Format results for agent consumption
            formatted_results = []
            for result in search_result.results:
                formatted_results.append({
                    "content": result.content,
                    "similarity_score": result.similarity_score,
                    "chunk_id": result.chunk_id,
                    "semantic_density": result.semantic_density,
                    "project_id": result.project_id,
                    "metadata": result.metadata
                })
            
            return ToolResult(
                success=True,
                result={
                    "query": search_result.query,
                    "results": formatted_results,
                    "total_results": search_result.total_results,
                    "processing_time": search_result.processing_time,
                    "search_metadata": search_result.search_metadata
                },
                metadata={
                    "tool_type": "search",
                    "results_count": len(formatted_results)
                }
            )
            
        except Exception as e:
            logger.error(f"Knowledge base search failed: {e}")
            return ToolResult(
                success=False,
                result=None,
                error=str(e)
            )


class IngestDocumentTool(BaseTool):
    """
    Tool for ingesting documents into the knowledge base.
    """
    
    def __init__(self):
        parameters = [
            ToolParameter(
                name="content",
                type="string",
                description="The document content to ingest"
            ),
            ToolParameter(
                name="tenant_id", 
                type="string",
                description="Tenant ID for multi-tenant isolation"
            ),
            ToolParameter(
                name="project_id",
                type="string", 
                description="Project ID to organize the document"
            ),
            ToolParameter(
                name="source_url",
                type="string",
                description="Optional source URL of the document",
                required=False
            ),
            ToolParameter(
                name="content_type",
                type="string",
                description="Type of content being ingested",
                required=False,
                default="long_doc",
                enum=["website", "pdf", "transcript", "social", "long_doc", "structured"]
            ),
            ToolParameter(
                name="language",
                type="string", 
                description="Language code of the content",
                required=False,
                default="en"
            ),
            ToolParameter(
                name="tags",
                type="array",
                description="Tags to categorize the document",
                required=False
            )
        ]
        
        super().__init__(
            name="ingest_document",
            description="Ingest a document into the knowledge base for future search and retrieval",
            tool_type=ToolType.DOCUMENT,
            parameters=parameters
        )
        
        self.search_service: Optional[HybridSearchService] = None
    
    async def initialize(self) -> None:
        """Initialize the search service."""
        try:
            self.search_service = HybridSearchService()
            await self.search_service.initialize()
            await super().initialize()
            
        except Exception as e:
            logger.error(f"Failed to initialize search service: {e}")
            raise
    
    async def execute(self, **kwargs) -> ToolResult:
        """Execute document ingestion."""
        try:
            content = kwargs["content"]
            tenant_id = kwargs["tenant_id"]
            project_id = kwargs["project_id"]
            source_url = kwargs.get("source_url")
            content_type = kwargs.get("content_type", "long_doc")
            language = kwargs.get("language", "en")
            tags = kwargs.get("tags", [])
            
            logger.info(f"Ingesting document: {len(content)} chars, type: {content_type}")
            
            # Create ingestion request
            ingest_request = IngestRequest(
                content=content,
                tenant_id=tenant_id,
                project_id=project_id,
                source_url=source_url,
                content_type=content_type,
                language=language,
                tags=tags if isinstance(tags, list) else [],
                processing_config={"tool_ingestion": True}
            )
            
            # Execute ingestion
            ingest_result = await self.search_service.ingest_content(ingest_request)
            
            return ToolResult(
                success=True,
                result={
                    "chunks_created": ingest_result.chunks_created,
                    "chunk_ids": ingest_result.chunk_ids,
                    "processing_time": ingest_result.processing_time,
                    "content_metadata": ingest_result.content_metadata
                },
                metadata={
                    "tool_type": "ingestion",
                    "chunks_created": ingest_result.chunks_created,
                    "content_length": len(content)
                }
            )
            
        except Exception as e:
            logger.error(f"Document ingestion failed: {e}")
            return ToolResult(
                success=False,
                result=None,
                error=str(e)
            )


class GetDocumentChunksTool(BaseTool):
    """
    Tool for retrieving document chunks from a project.
    """
    
    def __init__(self):
        parameters = [
            ToolParameter(
                name="tenant_id",
                type="string",
                description="Tenant ID for multi-tenant isolation"
            ),
            ToolParameter(
                name="project_id",
                type="string",
                description="Project ID to retrieve chunks from"
            ),
            ToolParameter(
                name="limit",
                type="integer",
                description="Maximum number of chunks to return (1-100)",
                required=False,
                default=20
            )
        ]
        
        super().__init__(
            name="get_document_chunks",
            description="Retrieve all document chunks from a specific project",
            tool_type=ToolType.DOCUMENT,
            parameters=parameters
        )
        
        self.search_service: Optional[HybridSearchService] = None
    
    async def initialize(self) -> None:
        """Initialize the search service."""
        try:
            self.search_service = HybridSearchService()
            await self.search_service.initialize()
            await super().initialize()
            
        except Exception as e:
            logger.error(f"Failed to initialize search service: {e}")
            raise
    
    async def execute(self, **kwargs) -> ToolResult:
        """Execute chunk retrieval."""
        try:
            tenant_id = kwargs["tenant_id"]
            project_id = kwargs["project_id"]
            limit = min(kwargs.get("limit", 20), 100)  # Cap at 100
            
            logger.info(f"Retrieving chunks for project: {project_id}")
            
            # Get document chunks
            chunks = await self.search_service.get_document_chunks(
                tenant_id=tenant_id,
                project_id=project_id,
                limit=limit
            )
            
            # Format chunks for agent consumption
            formatted_chunks = []
            for chunk in chunks:
                formatted_chunks.append({
                    "chunk_id": chunk.chunk_id,
                    "content": chunk.content,
                    "semantic_density": chunk.semantic_density,
                    "structural_context": chunk.structural_context,
                    "metadata": chunk.metadata
                })
            
            return ToolResult(
                success=True,
                result={
                    "project_id": project_id,
                    "chunks": formatted_chunks,
                    "chunk_count": len(formatted_chunks)
                },
                metadata={
                    "tool_type": "document_management",
                    "chunks_retrieved": len(formatted_chunks)
                }
            )
            
        except Exception as e:
            logger.error(f"Chunk retrieval failed: {e}")
            return ToolResult(
                success=False,
                result=None,
                error=str(e)
            )