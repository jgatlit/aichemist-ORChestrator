"""
RAG API endpoints for document ingestion and search.
"""
from typing import List, Dict, Any, Optional
import asyncio
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field

from src.shared.logging import get_logger
from src.shared.auth import get_current_tenant, TenantInfo
from src.shared.database import get_session
from src.rag import (
    HybridSearchService, 
    SearchRequest, 
    SearchResponse,
    IngestRequest, 
    IngestResponse
)

logger = get_logger(__name__)
router = APIRouter(prefix="/rag", tags=["RAG"])
security = HTTPBearer()

# Global service instance (will be initialized on first use)
search_service: Optional[HybridSearchService] = None


async def get_search_service() -> HybridSearchService:
    """
    Get initialized search service instance.
    """
    global search_service
    if search_service is None:
        search_service = HybridSearchService()
        await search_service.initialize()
    return search_service


# Request/Response models
class DocumentIngestRequest(BaseModel):
    """Request model for document ingestion."""
    content: str = Field(..., description="Document content to ingest")
    project_id: str = Field(..., description="Project identifier") 
    source_url: Optional[str] = Field(None, description="Source URL of the content")
    content_type: str = Field(default="long_doc", description="Content type (website, pdf, transcript, social, long_doc, structured)")
    language: str = Field(default="en", description="Content language code")
    tags: List[str] = Field(default_factory=list, description="Content tags for categorization")
    processing_config: Dict[str, Any] = Field(default_factory=dict, description="Processing configuration options")


class DocumentIngestResponse(BaseModel):
    """Response model for document ingestion."""
    success: bool
    chunk_ids: List[str]
    chunks_created: int
    processing_time: float
    message: str
    content_metadata: Dict[str, Any]


class SearchQueryRequest(BaseModel):
    """Request model for search queries."""
    query: str = Field(..., description="Search query")
    project_id: Optional[str] = Field(None, description="Limit search to specific project")
    content_types: Optional[List[str]] = Field(None, description="Filter by content types")
    semantic_density: Optional[str] = Field(None, description="Filter by semantic density (low, medium, high)")
    limit: int = Field(default=10, ge=1, le=100, description="Maximum number of results")
    similarity_threshold: float = Field(default=0.7, ge=0.0, le=1.0, description="Minimum similarity score")
    vector_weight: float = Field(default=0.7, ge=0.0, le=1.0, description="Weight for vector similarity in hybrid search")
    text_weight: float = Field(default=0.3, ge=0.0, le=1.0, description="Weight for text search in hybrid search")
    search_type: str = Field(default="hybrid", description="Search type: 'hybrid', 'vector_only'")
    metadata_filters: Optional[Dict[str, Any]] = Field(None, description="Additional metadata filters")


class SearchResult(BaseModel):
    """Individual search result."""
    chunk_id: str
    content: str
    similarity_score: float
    project_id: str
    semantic_density: str
    metadata: Dict[str, Any]
    structural_context: Dict[str, Any]


class SearchQueryResponse(BaseModel):
    """Response model for search queries."""
    success: bool
    results: List[SearchResult]
    query: str
    total_results: int
    processing_time: float
    search_metadata: Dict[str, Any]
    message: str


class ServiceStatsResponse(BaseModel):
    """Response model for service statistics."""
    success: bool
    vector_stats: Dict[str, Any]
    embedding_stats: Dict[str, Any]
    service_info: Dict[str, Any]


class DeleteContentRequest(BaseModel):
    """Request model for content deletion."""
    project_id: Optional[str] = Field(None, description="Delete all content for project")
    chunk_ids: Optional[List[str]] = Field(None, description="Delete specific chunks")


class DeleteContentResponse(BaseModel):
    """Response model for content deletion."""
    success: bool
    deleted_count: int
    message: str


# API Endpoints
@router.post("/documents/ingest", response_model=DocumentIngestResponse)
async def ingest_document(
    request: DocumentIngestRequest,
    background_tasks: BackgroundTasks,
    tenant_info: TenantInfo = Depends(get_current_tenant),
    service: HybridSearchService = Depends(get_search_service)
):
    """
    Ingest a document for RAG processing.
    
    This endpoint processes the document content, generates embeddings,
    and stores them in the vector database for future search operations.
    """
    try:
        logger.info(
            "Document ingestion requested",
            tenant_id=tenant_info.tenant_id,
            project_id=request.project_id,
            content_length=len(request.content),
            content_type=request.content_type
        )
        
        # Create ingestion request
        ingest_req = IngestRequest(
            content=request.content,
            tenant_id=tenant_info.tenant_id,
            project_id=request.project_id,
            source_url=request.source_url,
            content_type=request.content_type,
            language=request.language,
            tags=request.tags,
            processing_config=request.processing_config
        )
        
        # Process ingestion
        result = await service.ingest_content(ingest_req)
        
        logger.info(
            "Document ingestion completed",
            tenant_id=tenant_info.tenant_id,
            chunks_created=result.chunks_created,
            processing_time=result.processing_time
        )
        
        return DocumentIngestResponse(
            success=True,
            chunk_ids=result.chunk_ids,
            chunks_created=result.chunks_created,
            processing_time=result.processing_time,
            message=f"Document successfully ingested into {result.chunks_created} chunks",
            content_metadata=result.content_metadata
        )
        
    except Exception as e:
        logger.error(
            "Document ingestion failed",
            error=str(e),
            tenant_id=tenant_info.tenant_id,
            exc_info=e
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Document ingestion failed: {str(e)}"
        )


@router.post("/search", response_model=SearchQueryResponse)
async def search_documents(
    request: SearchQueryRequest,
    tenant_info: TenantInfo = Depends(get_current_tenant),
    service: HybridSearchService = Depends(get_search_service)
):
    """
    Search documents using hybrid vector and text search.
    
    Supports both vector similarity search and full-text search
    with configurable weighting between the two approaches.
    """
    try:
        logger.info(
            "Search query requested",
            tenant_id=tenant_info.tenant_id,
            query=request.query[:100] + "..." if len(request.query) > 100 else request.query,
            search_type=request.search_type,
            limit=request.limit
        )
        
        # Validate weights sum to reasonable value
        if request.vector_weight + request.text_weight > 1.1:  # Allow small tolerance
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vector weight + text weight should not exceed 1.0"
            )
        
        # Create search request
        search_req = SearchRequest(
            query=request.query,
            tenant_id=tenant_info.tenant_id,
            project_id=request.project_id,
            content_types=request.content_types,
            semantic_density=request.semantic_density,
            limit=request.limit,
            similarity_threshold=request.similarity_threshold,
            vector_weight=request.vector_weight,
            text_weight=request.text_weight,
            metadata_filters=request.metadata_filters
        )
        
        # Execute search based on type
        if request.search_type == "vector_only":
            result = await service.vector_only_search(search_req)
        else:  # hybrid (default)
            result = await service.search(search_req)
        
        # Convert results to API format
        api_results = []
        for vector_result in result.results:
            api_result = SearchResult(
                chunk_id=vector_result.chunk_id,
                content=vector_result.content,
                similarity_score=vector_result.similarity_score,
                project_id=vector_result.project_id,
                semantic_density=vector_result.semantic_density,
                metadata=vector_result.metadata,
                structural_context=vector_result.structural_context
            )
            api_results.append(api_result)
        
        logger.info(
            "Search query completed",
            tenant_id=tenant_info.tenant_id,
            results_count=len(api_results),
            processing_time=result.processing_time
        )
        
        return SearchQueryResponse(
            success=True,
            results=api_results,
            query=result.query,
            total_results=result.total_results,
            processing_time=result.processing_time,
            search_metadata=result.search_metadata,
            message=f"Found {len(api_results)} results"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Search query failed",
            error=str(e),
            tenant_id=tenant_info.tenant_id,
            exc_info=e
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Search failed: {str(e)}"
        )


@router.get("/documents/{project_id}/chunks", response_model=SearchQueryResponse)
async def get_document_chunks(
    project_id: str,
    limit: int = 50,
    tenant_info: TenantInfo = Depends(get_current_tenant),
    service: HybridSearchService = Depends(get_search_service)
):
    """
    Get all document chunks for a specific project.
    
    Useful for document management and content overview.
    """
    try:
        logger.info(
            "Document chunks requested",
            tenant_id=tenant_info.tenant_id,
            project_id=project_id,
            limit=limit
        )
        
        # Get chunks for the project
        vector_results = await service.get_document_chunks(
            tenant_id=tenant_info.tenant_id,
            project_id=project_id,
            limit=limit
        )
        
        # Convert to API format
        api_results = []
        for vector_result in vector_results:
            api_result = SearchResult(
                chunk_id=vector_result.chunk_id,
                content=vector_result.content,
                similarity_score=vector_result.similarity_score,
                project_id=vector_result.project_id,
                semantic_density=vector_result.semantic_density,
                metadata=vector_result.metadata,
                structural_context=vector_result.structural_context
            )
            api_results.append(api_result)
        
        return SearchQueryResponse(
            success=True,
            results=api_results,
            query=f"chunks for project {project_id}",
            total_results=len(api_results),
            processing_time=0.0,
            search_metadata={"search_type": "project_chunks"},
            message=f"Retrieved {len(api_results)} chunks for project"
        )
        
    except Exception as e:
        logger.error(
            "Failed to get document chunks",
            error=str(e),
            tenant_id=tenant_info.tenant_id,
            project_id=project_id,
            exc_info=e
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get document chunks: {str(e)}"
        )


@router.delete("/documents", response_model=DeleteContentResponse)
async def delete_content(
    request: DeleteContentRequest,
    tenant_info: TenantInfo = Depends(get_current_tenant),
    service: HybridSearchService = Depends(get_search_service)
):
    """
    Delete content from the vector store.
    
    Can delete all content for a project or specific chunks by ID.
    """
    try:
        if not request.project_id and not request.chunk_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Must specify either project_id or chunk_ids for deletion"
            )
        
        logger.info(
            "Content deletion requested",
            tenant_id=tenant_info.tenant_id,
            project_id=request.project_id,
            chunk_ids_count=len(request.chunk_ids) if request.chunk_ids else 0
        )
        
        deleted_count = await service.delete_content(
            tenant_id=tenant_info.tenant_id,
            project_id=request.project_id,
            chunk_ids=request.chunk_ids
        )
        
        return DeleteContentResponse(
            success=True,
            deleted_count=deleted_count,
            message=f"Successfully deleted {deleted_count} items"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Content deletion failed",
            error=str(e),
            tenant_id=tenant_info.tenant_id,
            exc_info=e
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Content deletion failed: {str(e)}"
        )


@router.get("/stats", response_model=ServiceStatsResponse)
async def get_rag_stats(
    tenant_info: TenantInfo = Depends(get_current_tenant),
    service: HybridSearchService = Depends(get_search_service)
):
    """
    Get RAG service statistics for the current tenant.
    
    Includes vector storage stats, embedding cache stats, and service information.
    """
    try:
        logger.info(
            "RAG stats requested",
            tenant_id=tenant_info.tenant_id
        )
        
        stats = await service.get_service_stats(tenant_info.tenant_id)
        
        return ServiceStatsResponse(
            success=True,
            vector_stats=stats["vector_stats"],
            embedding_stats=stats["embedding_stats"],
            service_info=stats["service_info"]
        )
        
    except Exception as e:
        logger.error(
            "Failed to get RAG stats",
            error=str(e),
            tenant_id=tenant_info.tenant_id,
            exc_info=e
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get RAG stats: {str(e)}"
        )


@router.get("/health")
async def health_check():
    """
    Health check endpoint for RAG service.
    """
    try:
        service = await get_search_service()
        return {
            "status": "healthy",
            "service": "RAG",
            "initialized": service._initialized,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error("RAG health check failed", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"RAG service unavailable: {str(e)}"
        )