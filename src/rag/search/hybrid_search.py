"""
Hybrid search service orchestrating RAG pipeline components.
"""
from typing import List, Dict, Any, Optional, Tuple
import asyncio
from datetime import datetime
from dataclasses import dataclass

from src.shared.logging import get_logger
from src.shared.config import get_settings
from src.rag.embeddings.embedding_manager import EmbeddingManager, EmbeddingResult
from src.rag.storage.vector_store import VectorStore, VectorSearchResult
from src.rag.processors.adaptive_chunker import AdaptiveContentProcessor, ContentMetadata, ProcessedChunk

logger = get_logger(__name__)
settings = get_settings()


@dataclass
class SearchRequest:
    """Search request with query and filters."""
    query: str
    tenant_id: str
    project_id: Optional[str] = None
    content_types: Optional[List[str]] = None
    semantic_density: Optional[str] = None
    limit: int = 10
    similarity_threshold: float = 0.7
    vector_weight: float = 0.7
    text_weight: float = 0.3
    metadata_filters: Optional[Dict[str, Any]] = None


@dataclass
class SearchResponse:
    """Search response with results and metadata."""
    results: List[VectorSearchResult]
    query: str
    total_results: int
    processing_time: float
    search_metadata: Dict[str, Any]


@dataclass
class IngestRequest:
    """Document ingestion request."""
    content: str
    tenant_id: str
    project_id: str
    source_url: Optional[str] = None
    content_type: str = "long_doc"
    language: str = "en"
    tags: List[str] = None
    processing_config: Dict[str, Any] = None


@dataclass
class IngestResponse:
    """Document ingestion response."""
    chunk_ids: List[str]
    vector_ids: List[str]
    chunks_created: int
    processing_time: float
    content_metadata: Dict[str, Any]


class HybridSearchService:
    """
    Orchestrates the complete RAG pipeline for content ingestion and search.
    """
    
    def __init__(self):
        self.processor = AdaptiveContentProcessor()
        self.embedding_manager = EmbeddingManager()
        self.vector_store = VectorStore()
        self._initialized = False
    
    async def initialize(self) -> None:
        """
        Initialize all components.
        """
        if not self._initialized:
            logger.info("Initializing hybrid search service")
            await self.vector_store.initialize()
            self._initialized = True
            logger.info("Hybrid search service initialized")
    
    async def ingest_content(self, request: IngestRequest) -> IngestResponse:
        """
        Complete content ingestion pipeline: process -> embed -> store.
        """
        start_time = asyncio.get_event_loop().time()
        
        try:
            if not self._initialized:
                await self.initialize()
            
            logger.info(
                "Starting content ingestion",
                tenant_id=request.tenant_id,
                project_id=request.project_id,
                content_length=len(request.content),
                content_type=request.content_type
            )
            
            # Step 1: Process content into chunks
            from src.rag.processors.adaptive_chunker import ContentType
            content_metadata = ContentMetadata(
                source_url=request.source_url,
                content_type=ContentType(request.content_type),
                language=request.language,
                word_count=len(request.content.split()),
                extraction_date=datetime.now(),
                tenant_id=request.tenant_id,
                project_id=request.project_id,
                tags=request.tags or [],
                processing_config=request.processing_config or {}
            )
            
            chunks = await self.processor.process_content(
                content=request.content,
                metadata=content_metadata
            )
            
            logger.info(
                "Content processed into chunks",
                chunks_created=len(chunks),
                tenant_id=request.tenant_id
            )
            
            # Step 2: Generate embeddings
            embeddings = await self.embedding_manager.generate_embeddings(chunks)
            
            logger.info(
                "Embeddings generated",
                embeddings_count=len(embeddings),
                model=self.embedding_manager.model
            )
            
            # Step 3: Store vectors
            # Enrich embedding metadata with chunk content
            enriched_embeddings = []
            for embedding, chunk in zip(embeddings, chunks):
                embedding.metadata['chunk_content'] = chunk.content
                enriched_embeddings.append(embedding)
            
            vector_ids = await self.vector_store.store_embeddings(
                embeddings=enriched_embeddings,
                tenant_id=request.tenant_id,
                project_id=request.project_id
            )
            
            processing_time = asyncio.get_event_loop().time() - start_time
            
            logger.info(
                "Content ingestion completed",
                chunks_created=len(chunks),
                vectors_stored=len(vector_ids),
                processing_time=processing_time,
                tenant_id=request.tenant_id
            )
            
            return IngestResponse(
                chunk_ids=[chunk.id for chunk in chunks],
                vector_ids=vector_ids,
                chunks_created=len(chunks),
                processing_time=processing_time,
                content_metadata={
                    "content_type": request.content_type,
                    "word_count": content_metadata.word_count,
                    "language": request.language,
                    "chunks_created": len(chunks),
                    "embedding_model": self.embedding_manager.model
                }
            )
            
        except Exception as e:
            logger.error(
                "Content ingestion failed",
                error=str(e),
                tenant_id=request.tenant_id,
                exc_info=e
            )
            raise
    
    async def search(self, request: SearchRequest) -> SearchResponse:
        """
        Complete search pipeline: embed query -> search vectors -> rerank.
        """
        start_time = asyncio.get_event_loop().time()
        
        try:
            if not self._initialized:
                await self.initialize()
            
            logger.info(
                "Starting hybrid search",
                query=request.query[:100] + "..." if len(request.query) > 100 else request.query,
                tenant_id=request.tenant_id,
                limit=request.limit
            )
            
            # Step 1: Generate query embedding
            from src.rag.processors.adaptive_chunker import ProcessedChunk, ContentMetadata, ContentType
            
            # Create a temporary chunk for the query to generate embedding
            query_metadata = ContentMetadata(
                source_url=None,
                content_type=ContentType.STRUCTURED_DATA,
                language="en",
                word_count=len(request.query.split()),
                extraction_date=datetime.now(),
                tenant_id=request.tenant_id,
                project_id=request.project_id or "query",
                tags=["query"],
                processing_config={}
            )
            
            query_chunk = ProcessedChunk(
                id="query_temp",
                content=request.query,
                chunk_index=0,
                metadata=query_metadata.__dict__,
                semantic_density="high",
                structural_context={"type": "query"}
            )
            
            query_embeddings = await self.embedding_manager.generate_embeddings([query_chunk])
            query_embedding = query_embeddings[0].embedding
            
            # Step 2: Search vectors using hybrid search
            search_filters = {}
            if request.project_id:
                search_filters['project_id'] = request.project_id
            if request.semantic_density:
                search_filters['semantic_density'] = request.semantic_density
            if request.metadata_filters:
                search_filters.update(request.metadata_filters)
            
            results = await self.vector_store.hybrid_search(
                query_embedding=query_embedding,
                query_text=request.query,
                tenant_id=request.tenant_id,
                limit=request.limit,
                vector_weight=request.vector_weight,
                text_weight=request.text_weight,
                **search_filters
            )
            
            # Step 3: Filter by content type if specified
            if request.content_types:
                filtered_results = []
                for result in results:
                    result_content_type = result.metadata.get('content_type')
                    if result_content_type and str(result_content_type) in request.content_types:
                        filtered_results.append(result)
                results = filtered_results
            
            processing_time = asyncio.get_event_loop().time() - start_time
            
            logger.info(
                "Hybrid search completed",
                results_found=len(results),
                processing_time=processing_time,
                tenant_id=request.tenant_id,
                avg_similarity=sum(r.similarity_score for r in results) / len(results) if results else 0.0
            )
            
            return SearchResponse(
                results=results,
                query=request.query,
                total_results=len(results),
                processing_time=processing_time,
                search_metadata={
                    "vector_weight": request.vector_weight,
                    "text_weight": request.text_weight,
                    "similarity_threshold": request.similarity_threshold,
                    "embedding_model": self.embedding_manager.model,
                    "search_type": "hybrid"
                }
            )
            
        except Exception as e:
            logger.error(
                "Hybrid search failed",
                error=str(e),
                tenant_id=request.tenant_id,
                query=request.query[:100],
                exc_info=e
            )
            raise
    
    async def vector_only_search(self, request: SearchRequest) -> SearchResponse:
        """
        Vector-only similarity search (no text search component).
        """
        start_time = asyncio.get_event_loop().time()
        
        try:
            if not self._initialized:
                await self.initialize()
            
            logger.info(
                "Starting vector-only search",
                query=request.query[:100] + "..." if len(request.query) > 100 else request.query,
                tenant_id=request.tenant_id
            )
            
            # Generate query embedding
            from src.rag.processors.adaptive_chunker import ProcessedChunk, ContentMetadata, ContentType
            
            query_metadata = ContentMetadata(
                source_url=None,
                content_type=ContentType.STRUCTURED_DATA,
                language="en",
                word_count=len(request.query.split()),
                extraction_date=datetime.now(),
                tenant_id=request.tenant_id,
                project_id=request.project_id or "query",
                tags=["query"],
                processing_config={}
            )
            
            query_chunk = ProcessedChunk(
                id="query_temp",
                content=request.query,
                chunk_index=0,
                metadata=query_metadata.__dict__,
                semantic_density="high",
                structural_context={"type": "query"}
            )
            
            query_embeddings = await self.embedding_manager.generate_embeddings([query_chunk])
            query_embedding = query_embeddings[0].embedding
            
            # Vector similarity search
            search_filters = {}
            if request.project_id:
                search_filters['project_id'] = request.project_id
            if request.semantic_density:
                search_filters['semantic_density'] = request.semantic_density
            if request.metadata_filters:
                search_filters.update(request.metadata_filters)
            
            results = await self.vector_store.similarity_search(
                query_embedding=query_embedding,
                tenant_id=request.tenant_id,
                limit=request.limit,
                similarity_threshold=request.similarity_threshold,
                **search_filters
            )
            
            processing_time = asyncio.get_event_loop().time() - start_time
            
            logger.info(
                "Vector search completed",
                results_found=len(results),
                processing_time=processing_time
            )
            
            return SearchResponse(
                results=results,
                query=request.query,
                total_results=len(results),
                processing_time=processing_time,
                search_metadata={
                    "similarity_threshold": request.similarity_threshold,
                    "embedding_model": self.embedding_manager.model,
                    "search_type": "vector_only"
                }
            )
            
        except Exception as e:
            logger.error(
                "Vector search failed",
                error=str(e),
                tenant_id=request.tenant_id,
                exc_info=e
            )
            raise
    
    async def get_document_chunks(self, 
                                 tenant_id: str,
                                 project_id: str,
                                 limit: int = 50) -> List[VectorSearchResult]:
        """
        Get all document chunks for a project (useful for document management).
        """
        try:
            if not self._initialized:
                await self.initialize()
            
            # Use a dummy query to get all vectors for the project
            dummy_embedding = [0.0] * self.embedding_manager.dimensions
            
            results = await self.vector_store.similarity_search(
                query_embedding=dummy_embedding,
                tenant_id=tenant_id,
                project_id=project_id,
                limit=limit,
                similarity_threshold=0.0  # Get all results
            )
            
            logger.info(
                "Retrieved document chunks",
                tenant_id=tenant_id,
                project_id=project_id,
                chunk_count=len(results)
            )
            
            return results
            
        except Exception as e:
            logger.error(
                "Failed to get document chunks",
                error=str(e),
                tenant_id=tenant_id,
                project_id=project_id,
                exc_info=e
            )
            raise
    
    async def delete_content(self,
                            tenant_id: str,
                            project_id: Optional[str] = None,
                            chunk_ids: Optional[List[str]] = None) -> int:
        """
        Delete content from vector store.
        """
        try:
            if not self._initialized:
                await self.initialize()
            
            deleted_count = await self.vector_store.delete_vectors(
                tenant_id=tenant_id,
                project_id=project_id,
                chunk_ids=chunk_ids
            )
            
            logger.info(
                "Content deleted",
                tenant_id=tenant_id,
                project_id=project_id,
                deleted_count=deleted_count
            )
            
            return deleted_count
            
        except Exception as e:
            logger.error(
                "Failed to delete content",
                error=str(e),
                tenant_id=tenant_id,
                exc_info=e
            )
            raise
    
    async def get_service_stats(self, tenant_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Get comprehensive service statistics.
        """
        try:
            if not self._initialized:
                await self.initialize()
            
            # Vector store stats
            vector_stats = await self.vector_store.get_stats(tenant_id)
            
            # Embedding manager stats
            embedding_stats = self.embedding_manager.get_cache_stats()
            
            return {
                "vector_stats": {
                    "total_vectors": vector_stats.total_vectors,
                    "dimensions": vector_stats.dimensions,
                    "tenant_vectors": vector_stats.tenant_vectors,
                    "storage_size_mb": vector_stats.storage_size_mb,
                    "last_updated": vector_stats.last_updated.isoformat()
                },
                "embedding_stats": embedding_stats,
                "service_info": {
                    "initialized": self._initialized,
                    "embedding_model": self.embedding_manager.model,
                    "embedding_dimensions": self.embedding_manager.dimensions
                }
            }
            
        except Exception as e:
            logger.error(
                "Failed to get service stats",
                error=str(e),
                exc_info=e
            )
            raise
    
    async def close(self) -> None:
        """
        Close all service connections.
        """
        try:
            await self.vector_store.close()
            self._initialized = False
            logger.info("Hybrid search service closed")
        except Exception as e:
            logger.error(
                "Error closing hybrid search service",
                error=str(e),
                exc_info=e
            )