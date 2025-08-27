"""
PGVector-based vector storage with multi-tenant isolation.
"""
from typing import List, Dict, Any, Optional, Tuple, Union
import asyncio
import json
from datetime import datetime, timezone
from dataclasses import dataclass
import numpy as np
from contextlib import asynccontextmanager

import asyncpg
from asyncpg import Connection, Record
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.logging import get_logger
from src.shared.config import get_settings
from src.shared.database import get_session
from src.rag.embeddings.embedding_manager import EmbeddingResult
from src.rag.processors.adaptive_chunker import ProcessedChunk

logger = get_logger(__name__)
settings = get_settings()


@dataclass
class VectorSearchResult:
    """Result of vector similarity search."""
    chunk_id: str
    content: str
    similarity_score: float
    metadata: Dict[str, Any]
    tenant_id: str
    project_id: str
    semantic_density: str
    structural_context: Dict[str, Any]


@dataclass
class VectorStats:
    """Vector storage statistics."""
    total_vectors: int
    dimensions: int
    tenant_vectors: Dict[str, int]
    storage_size_mb: float
    last_updated: datetime


class VectorStore:
    """
    Multi-tenant vector storage using PGVector with cosine similarity search.
    """
    
    def __init__(self):
        self.dimensions = settings.embedding_dimensions
        self.connection_pool: Optional[asyncpg.Pool] = None
        
    async def initialize(self) -> None:
        """
        Initialize PGVector extension and create necessary tables.
        """
        try:
            logger.info("Initializing PGVector storage")
            
            # Create connection pool for direct pgvector operations
            self.connection_pool = await asyncpg.create_pool(
                settings.database_url.replace("postgresql+asyncpg://", "postgresql://"),
                min_size=2,
                max_size=10,
                command_timeout=60
            )
            
            async with self.connection_pool.acquire() as conn:
                # Enable vector extension
                await conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                
                # Create vectors table with tenant isolation
                await conn.execute("""
                    CREATE TABLE IF NOT EXISTS vectors (
                        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        chunk_id VARCHAR(255) NOT NULL,
                        tenant_id VARCHAR(100) NOT NULL,
                        project_id VARCHAR(100) NOT NULL,
                        content TEXT NOT NULL,
                        embedding vector(%s) NOT NULL,
                        metadata JSONB DEFAULT '{}',
                        semantic_density VARCHAR(20) DEFAULT 'medium',
                        structural_context JSONB DEFAULT '{}',
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        updated_at TIMESTAMPTZ DEFAULT NOW(),
                        UNIQUE(tenant_id, chunk_id)
                    );
                """ % self.dimensions)
                
                # Create indexes for efficient querying
                indexes = [
                    "CREATE INDEX IF NOT EXISTS idx_vectors_tenant_id ON vectors (tenant_id);",
                    "CREATE INDEX IF NOT EXISTS idx_vectors_project_id ON vectors (project_id);",
                    "CREATE INDEX IF NOT EXISTS idx_vectors_semantic_density ON vectors (semantic_density);",
                    "CREATE INDEX IF NOT EXISTS idx_vectors_created_at ON vectors (created_at);",
                    f"CREATE INDEX IF NOT EXISTS idx_vectors_embedding_cosine ON vectors USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);",
                    "CREATE INDEX IF NOT EXISTS idx_vectors_metadata_gin ON vectors USING gin (metadata);"
                ]
                
                for index_sql in indexes:
                    try:
                        await conn.execute(index_sql)
                    except asyncpg.exceptions.DuplicateTableError:
                        # Index already exists
                        pass
                
                logger.info(
                    "PGVector storage initialized",
                    dimensions=self.dimensions,
                    pool_size=self.connection_pool.get_size()
                )
                
        except Exception as e:
            logger.error(
                "Failed to initialize PGVector storage",
                error=str(e),
                exc_info=e
            )
            raise
    
    async def store_embeddings(self, 
                              embeddings: List[EmbeddingResult],
                              tenant_id: str,
                              project_id: str) -> List[str]:
        """
        Store embeddings in PGVector with tenant isolation.
        """
        if not self.connection_pool:
            await self.initialize()
        
        try:
            logger.info(
                "Storing embeddings",
                count=len(embeddings),
                tenant_id=tenant_id,
                project_id=project_id
            )
            
            stored_ids = []
            
            async with self.connection_pool.acquire() as conn:
                async with conn.transaction():
                    for embedding_result in embeddings:
                        # Upsert vector (insert or update if exists)
                        vector_id = await conn.fetchval("""
                            INSERT INTO vectors (
                                chunk_id, tenant_id, project_id, content, 
                                embedding, metadata, semantic_density, 
                                structural_context, updated_at
                            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                            ON CONFLICT (tenant_id, chunk_id) 
                            DO UPDATE SET
                                content = EXCLUDED.content,
                                embedding = EXCLUDED.embedding,
                                metadata = EXCLUDED.metadata,
                                semantic_density = EXCLUDED.semantic_density,
                                structural_context = EXCLUDED.structural_context,
                                updated_at = EXCLUDED.updated_at
                            RETURNING id;
                        """,
                        embedding_result.chunk_id,
                        tenant_id,
                        project_id,
                        # Extract content from metadata (should be from original chunk)
                        embedding_result.metadata.get('chunk_content', ''),
                        embedding_result.embedding,
                        json.dumps(embedding_result.metadata),
                        embedding_result.metadata.get('semantic_density', 'medium'),
                        json.dumps(embedding_result.metadata.get('structural_context', {})),
                        datetime.now(timezone.utc)
                        )
                        
                        stored_ids.append(str(vector_id))
            
            logger.info(
                "Embeddings stored successfully",
                stored_count=len(stored_ids),
                tenant_id=tenant_id
            )
            
            return stored_ids
            
        except Exception as e:
            logger.error(
                "Failed to store embeddings",
                error=str(e),
                tenant_id=tenant_id,
                count=len(embeddings),
                exc_info=e
            )
            raise
    
    async def similarity_search(self,
                               query_embedding: List[float],
                               tenant_id: str,
                               limit: int = 10,
                               similarity_threshold: float = 0.7,
                               project_id: Optional[str] = None,
                               semantic_density: Optional[str] = None,
                               metadata_filters: Optional[Dict[str, Any]] = None) -> List[VectorSearchResult]:
        """
        Perform cosine similarity search with tenant isolation.
        """
        if not self.connection_pool:
            await self.initialize()
        
        try:
            logger.info(
                "Performing similarity search",
                tenant_id=tenant_id,
                limit=limit,
                threshold=similarity_threshold,
                project_id=project_id,
                semantic_density=semantic_density
            )
            
            # Build dynamic query with filters
            where_clauses = ["tenant_id = $2"]
            params = [query_embedding, tenant_id]
            param_idx = 3
            
            if project_id:
                where_clauses.append(f"project_id = ${param_idx}")
                params.append(project_id)
                param_idx += 1
            
            if semantic_density:
                where_clauses.append(f"semantic_density = ${param_idx}")
                params.append(semantic_density)
                param_idx += 1
            
            # Add metadata filters using JSONB containment
            if metadata_filters:
                for key, value in metadata_filters.items():
                    where_clauses.append(f"metadata @> ${param_idx}::jsonb")
                    params.append(json.dumps({key: value}))
                    param_idx += 1
            
            where_clause = " AND ".join(where_clauses)
            
            # Cosine similarity query with distance threshold
            query = f"""
                SELECT 
                    chunk_id,
                    content,
                    1 - (embedding <=> $1::vector) as similarity_score,
                    metadata,
                    tenant_id,
                    project_id,
                    semantic_density,
                    structural_context
                FROM vectors
                WHERE {where_clause}
                    AND 1 - (embedding <=> $1::vector) >= ${param_idx}
                ORDER BY embedding <=> $1::vector
                LIMIT ${param_idx + 1};
            """
            
            params.extend([similarity_threshold, limit])
            
            async with self.connection_pool.acquire() as conn:
                rows = await conn.fetch(query, *params)
            
            # Convert to result objects
            results = []
            for row in rows:
                result = VectorSearchResult(
                    chunk_id=row['chunk_id'],
                    content=row['content'],
                    similarity_score=float(row['similarity_score']),
                    metadata=row['metadata'],
                    tenant_id=row['tenant_id'],
                    project_id=row['project_id'],
                    semantic_density=row['semantic_density'],
                    structural_context=row['structural_context']
                )
                results.append(result)
            
            logger.info(
                "Similarity search completed",
                results_count=len(results),
                tenant_id=tenant_id,
                avg_similarity=np.mean([r.similarity_score for r in results]) if results else 0.0
            )
            
            return results
            
        except Exception as e:
            logger.error(
                "Similarity search failed",
                error=str(e),
                tenant_id=tenant_id,
                exc_info=e
            )
            raise
    
    async def hybrid_search(self,
                           query_embedding: List[float],
                           query_text: str,
                           tenant_id: str,
                           limit: int = 10,
                           vector_weight: float = 0.7,
                           text_weight: float = 0.3,
                           **filters) -> List[VectorSearchResult]:
        """
        Hybrid search combining vector similarity and text search.
        """
        try:
            logger.info(
                "Performing hybrid search",
                tenant_id=tenant_id,
                vector_weight=vector_weight,
                text_weight=text_weight
            )
            
            # Get vector similarity results
            vector_results = await self.similarity_search(
                query_embedding=query_embedding,
                tenant_id=tenant_id,
                limit=limit * 2,  # Get more for reranking
                **filters
            )
            
            # Get text search results using PostgreSQL full-text search
            text_results = await self._text_search(
                query_text=query_text,
                tenant_id=tenant_id,
                limit=limit * 2,
                **filters
            )
            
            # Combine and rerank results
            combined_results = self._combine_search_results(
                vector_results=vector_results,
                text_results=text_results,
                vector_weight=vector_weight,
                text_weight=text_weight
            )
            
            # Return top results
            final_results = combined_results[:limit]
            
            logger.info(
                "Hybrid search completed",
                vector_results=len(vector_results),
                text_results=len(text_results),
                final_results=len(final_results)
            )
            
            return final_results
            
        except Exception as e:
            logger.error(
                "Hybrid search failed",
                error=str(e),
                tenant_id=tenant_id,
                exc_info=e
            )
            raise
    
    async def _text_search(self,
                          query_text: str,
                          tenant_id: str,
                          limit: int = 20,
                          **filters) -> List[VectorSearchResult]:
        """
        Full-text search using PostgreSQL's text search capabilities.
        """
        if not self.connection_pool:
            await self.initialize()
        
        try:
            # Build search query with filters
            where_clauses = ["tenant_id = $2"]
            params = [query_text, tenant_id]
            param_idx = 3
            
            # Add same filters as similarity search
            if filters.get('project_id'):
                where_clauses.append(f"project_id = ${param_idx}")
                params.append(filters['project_id'])
                param_idx += 1
            
            if filters.get('semantic_density'):
                where_clauses.append(f"semantic_density = ${param_idx}")
                params.append(filters['semantic_density'])
                param_idx += 1
            
            where_clause = " AND ".join(where_clauses)
            
            # Full-text search query
            query = f"""
                SELECT 
                    chunk_id,
                    content,
                    ts_rank_cd(to_tsvector('english', content), plainto_tsquery('english', $1)) as text_score,
                    metadata,
                    tenant_id,
                    project_id,
                    semantic_density,
                    structural_context
                FROM vectors
                WHERE {where_clause}
                    AND to_tsvector('english', content) @@ plainto_tsquery('english', $1)
                ORDER BY text_score DESC
                LIMIT ${param_idx};
            """
            
            params.append(limit)
            
            async with self.connection_pool.acquire() as conn:
                rows = await conn.fetch(query, *params)
            
            # Convert to result objects
            results = []
            for row in rows:
                result = VectorSearchResult(
                    chunk_id=row['chunk_id'],
                    content=row['content'],
                    similarity_score=float(row['text_score']),  # Use text score as similarity
                    metadata=row['metadata'],
                    tenant_id=row['tenant_id'],
                    project_id=row['project_id'],
                    semantic_density=row['semantic_density'],
                    structural_context=row['structural_context']
                )
                results.append(result)
            
            return results
            
        except Exception as e:
            logger.error(
                "Text search failed",
                error=str(e),
                tenant_id=tenant_id,
                exc_info=e
            )
            return []  # Return empty results on failure
    
    def _combine_search_results(self,
                               vector_results: List[VectorSearchResult],
                               text_results: List[VectorSearchResult],
                               vector_weight: float,
                               text_weight: float) -> List[VectorSearchResult]:
        """
        Combine and rerank vector and text search results.
        """
        # Create lookup for text scores
        text_scores = {r.chunk_id: r.similarity_score for r in text_results}
        
        # Create combined results with weighted scores
        combined = {}
        
        # Add vector results with weighted scores
        for result in vector_results:
            chunk_id = result.chunk_id
            vector_score = result.similarity_score * vector_weight
            text_score = text_scores.get(chunk_id, 0.0) * text_weight
            combined_score = vector_score + text_score
            
            combined[chunk_id] = VectorSearchResult(
                chunk_id=result.chunk_id,
                content=result.content,
                similarity_score=combined_score,
                metadata=result.metadata,
                tenant_id=result.tenant_id,
                project_id=result.project_id,
                semantic_density=result.semantic_density,
                structural_context=result.structural_context
            )
        
        # Add text-only results that weren't in vector results
        for result in text_results:
            chunk_id = result.chunk_id
            if chunk_id not in combined:
                text_score = result.similarity_score * text_weight
                combined[chunk_id] = VectorSearchResult(
                    chunk_id=result.chunk_id,
                    content=result.content,
                    similarity_score=text_score,
                    metadata=result.metadata,
                    tenant_id=result.tenant_id,
                    project_id=result.project_id,
                    semantic_density=result.semantic_density,
                    structural_context=result.structural_context
                )
        
        # Sort by combined score
        sorted_results = sorted(
            combined.values(),
            key=lambda x: x.similarity_score,
            reverse=True
        )
        
        return sorted_results
    
    async def delete_vectors(self,
                            tenant_id: str,
                            project_id: Optional[str] = None,
                            chunk_ids: Optional[List[str]] = None) -> int:
        """
        Delete vectors with tenant isolation.
        """
        if not self.connection_pool:
            await self.initialize()
        
        try:
            where_clauses = ["tenant_id = $1"]
            params = [tenant_id]
            param_idx = 2
            
            if project_id:
                where_clauses.append(f"project_id = ${param_idx}")
                params.append(project_id)
                param_idx += 1
            
            if chunk_ids:
                where_clauses.append(f"chunk_id = ANY(${param_idx})")
                params.append(chunk_ids)
                param_idx += 1
            
            where_clause = " AND ".join(where_clauses)
            
            async with self.connection_pool.acquire() as conn:
                result = await conn.execute(
                    f"DELETE FROM vectors WHERE {where_clause}",
                    *params
                )
            
            deleted_count = int(result.split()[-1])
            
            logger.info(
                "Vectors deleted",
                deleted_count=deleted_count,
                tenant_id=tenant_id,
                project_id=project_id
            )
            
            return deleted_count
            
        except Exception as e:
            logger.error(
                "Failed to delete vectors",
                error=str(e),
                tenant_id=tenant_id,
                exc_info=e
            )
            raise
    
    async def get_stats(self, tenant_id: Optional[str] = None) -> VectorStats:
        """
        Get vector storage statistics.
        """
        if not self.connection_pool:
            await self.initialize()
        
        try:
            async with self.connection_pool.acquire() as conn:
                # Total vectors
                if tenant_id:
                    total_vectors = await conn.fetchval(
                        "SELECT COUNT(*) FROM vectors WHERE tenant_id = $1",
                        tenant_id
                    )
                    tenant_vectors = {tenant_id: total_vectors}
                else:
                    total_vectors = await conn.fetchval("SELECT COUNT(*) FROM vectors")
                    
                    # Per-tenant breakdown
                    tenant_rows = await conn.fetch("""
                        SELECT tenant_id, COUNT(*) as count
                        FROM vectors
                        GROUP BY tenant_id
                    """)
                    tenant_vectors = {row['tenant_id']: row['count'] for row in tenant_rows}
                
                # Storage size estimation
                table_size = await conn.fetchval("""
                    SELECT pg_total_relation_size('vectors') / 1024.0 / 1024.0 as size_mb
                """)
                
                # Last updated
                last_updated_row = await conn.fetchrow(
                    "SELECT MAX(updated_at) as last_updated FROM vectors"
                )
                last_updated = last_updated_row['last_updated'] if last_updated_row else datetime.now(timezone.utc)
                
                return VectorStats(
                    total_vectors=total_vectors,
                    dimensions=self.dimensions,
                    tenant_vectors=tenant_vectors,
                    storage_size_mb=float(table_size or 0),
                    last_updated=last_updated
                )
            
        except Exception as e:
            logger.error(
                "Failed to get vector stats",
                error=str(e),
                tenant_id=tenant_id,
                exc_info=e
            )
            raise
    
    async def close(self) -> None:
        """
        Close connection pool.
        """
        if self.connection_pool:
            await self.connection_pool.close()
            logger.info("Vector store connection pool closed")