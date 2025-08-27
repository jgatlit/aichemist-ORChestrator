"""
Embedding generation and management for multi-modal RAG implementation.
"""
from typing import List, Dict, Any, Optional, Tuple
import asyncio
import hashlib
from datetime import datetime
from dataclasses import dataclass
import numpy as np

import openai
from openai import AsyncOpenAI

from src.shared.logging import get_logger
from src.shared.config import get_settings
from src.rag.processors.adaptive_chunker import ProcessedChunk

logger = get_logger(__name__)
settings = get_settings()


@dataclass
class EmbeddingResult:
    """Result of embedding generation."""
    chunk_id: str
    embedding: List[float]
    model: str
    dimensions: int
    token_count: int
    processing_time: float
    metadata: Dict[str, Any]


class EmbeddingManager:
    """
    Manages embedding generation with batch processing, caching, and error handling.
    """
    
    def __init__(self):
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)
        self.model = settings.embedding_model
        self.dimensions = settings.embedding_dimensions
        self.batch_size = settings.embedding_batch_size
        self.cache = {}  # Simple in-memory cache for development
        
    async def generate_embeddings(self, 
                                 chunks: List[ProcessedChunk]) -> List[EmbeddingResult]:
        """
        Generate embeddings for processed chunks with batch processing.
        """
        try:
            logger.info(
                "Starting embedding generation",
                chunk_count=len(chunks),
                model=self.model,
                dimensions=self.dimensions
            )
            
            results = []
            
            # Process in batches for API efficiency
            for i in range(0, len(chunks), self.batch_size):
                batch = chunks[i:i + self.batch_size]
                batch_results = await self._process_batch(batch)
                results.extend(batch_results)
                
                logger.debug(
                    "Batch processed",
                    batch_size=len(batch),
                    total_processed=len(results),
                    remaining=len(chunks) - len(results)
                )
            
            logger.info(
                "Embedding generation completed",
                total_embeddings=len(results),
                model=self.model
            )
            
            return results
            
        except Exception as e:
            logger.error(
                "Embedding generation failed",
                error=str(e),
                chunk_count=len(chunks),
                exc_info=e
            )
            raise
    
    async def _process_batch(self, 
                            chunks: List[ProcessedChunk]) -> List[EmbeddingResult]:
        """
        Process a batch of chunks for embedding generation.
        """
        start_time = asyncio.get_event_loop().time()
        
        # Check cache first
        cached_results = []
        uncached_chunks = []
        
        for chunk in chunks:
            cache_key = self._get_cache_key(chunk)
            if cache_key in self.cache:
                cached_results.append(self.cache[cache_key])
                logger.debug("Cache hit", chunk_id=chunk.id)
            else:
                uncached_chunks.append(chunk)
        
        if not uncached_chunks:
            logger.debug("All chunks found in cache", count=len(chunks))
            return cached_results
        
        # Prepare texts for embedding API
        texts = []
        for chunk in uncached_chunks:
            # Optimize text for embedding based on content type
            optimized_text = self._optimize_for_embedding(chunk)
            texts.append(optimized_text)
        
        try:
            # Call OpenAI embedding API
            response = await self.client.embeddings.create(
                input=texts,
                model=self.model,
                dimensions=self.dimensions
            )
            
            processing_time = asyncio.get_event_loop().time() - start_time
            
            # Process API response
            new_results = []
            for i, (chunk, embedding_data) in enumerate(zip(uncached_chunks, response.data)):
                result = EmbeddingResult(
                    chunk_id=chunk.id,
                    embedding=embedding_data.embedding,
                    model=self.model,
                    dimensions=len(embedding_data.embedding),
                    token_count=response.usage.total_tokens // len(uncached_chunks),  # Approximate
                    processing_time=processing_time / len(uncached_chunks),
                    metadata={
                        **chunk.metadata,
                        "semantic_density": chunk.semantic_density,
                        "structural_context": chunk.structural_context
                    }
                )
                
                # Cache the result
                cache_key = self._get_cache_key(chunk)
                self.cache[cache_key] = result
                new_results.append(result)
            
            # Combine cached and new results
            all_results = cached_results + new_results
            
            logger.info(
                "Batch embedding completed",
                cached_count=len(cached_results),
                new_count=len(new_results),
                total_tokens=response.usage.total_tokens,
                processing_time=processing_time
            )
            
            return all_results
            
        except openai.RateLimitError as e:
            logger.warning(
                "Rate limit hit, retrying with backoff",
                error=str(e),
                batch_size=len(uncached_chunks)
            )
            await asyncio.sleep(5)  # Simple backoff
            return await self._process_batch(chunks)
            
        except Exception as e:
            logger.error(
                "Batch embedding failed",
                error=str(e),
                batch_size=len(uncached_chunks),
                exc_info=e
            )
            raise
    
    def _optimize_for_embedding(self, chunk: ProcessedChunk) -> str:
        """
        Optimize chunk content for embedding generation based on content type.
        """
        content = chunk.content
        context = chunk.structural_context
        
        # Add contextual prefixes based on content type
        if context.get("type") == "heading":
            level = context.get("level", 1)
            prefix = f"Heading Level {level}: "
            content = prefix + content
            
        elif context.get("type") == "transcript":
            speaker = context.get("speaker")
            if speaker:
                content = f"Speaker {speaker}: {content}"
                
        elif context.get("type") == "list":
            content = f"List items: {content}"
            
        elif context.get("type") == "social_post":
            platform = context.get("platform", "social")
            hashtags = context.get("hashtags", [])
            if hashtags:
                hashtag_text = " ".join(hashtags)
                content = f"{platform} post: {content} Tags: {hashtag_text}"
        
        # Truncate if too long (embedding models have token limits)
        max_tokens = 8000  # Conservative limit for text-embedding-3-large
        if len(content.split()) > max_tokens:
            words = content.split()
            content = " ".join(words[:max_tokens])
            logger.debug(
                "Content truncated for embedding",
                chunk_id=chunk.id,
                original_length=len(words),
                truncated_length=max_tokens
            )
        
        return content
    
    def _get_cache_key(self, chunk: ProcessedChunk) -> str:
        """
        Generate cache key for chunk based on content and settings.
        """
        content_hash = hashlib.md5(
            f"{chunk.content}{self.model}{self.dimensions}".encode()
        ).hexdigest()
        return f"{chunk.id}_{content_hash}"
    
    async def get_similar_embeddings(self, 
                                   query_embedding: List[float], 
                                   top_k: int = 10,
                                   similarity_threshold: float = 0.7,
                                   filters: Optional[Dict[str, Any]] = None) -> List[Tuple[str, float]]:
        """
        Find similar embeddings using cosine similarity.
        This is a simplified version - in production, this would query PGVector.
        """
        # This is a placeholder implementation
        # In the full implementation, this would:
        # 1. Query PGVector database with the embedding
        # 2. Apply tenant isolation filters
        # 3. Use pgvector's cosine distance operators
        # 4. Return chunk IDs with similarity scores
        
        logger.info(
            "Similarity search requested",
            top_k=top_k,
            threshold=similarity_threshold,
            filters=filters
        )
        
        # For now, return empty results with logging
        logger.warning("Similarity search not implemented - requires PGVector integration")
        return []
    
    async def update_embedding(self, 
                              chunk: ProcessedChunk) -> EmbeddingResult:
        """
        Update embedding for a single chunk (useful for incremental updates).
        """
        logger.info("Updating embedding for chunk", chunk_id=chunk.id)
        
        # Remove from cache if exists
        cache_key = self._get_cache_key(chunk)
        if cache_key in self.cache:
            del self.cache[cache_key]
        
        # Generate new embedding
        results = await self.generate_embeddings([chunk])
        return results[0] if results else None
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """
        Get embedding cache statistics for monitoring.
        """
        return {
            "cache_size": len(self.cache),
            "model": self.model,
            "dimensions": self.dimensions,
            "batch_size": self.batch_size
        }
    
    def clear_cache(self) -> None:
        """
        Clear embedding cache.
        """
        self.cache.clear()
        logger.info("Embedding cache cleared")


class HybridEmbeddingManager(EmbeddingManager):
    """
    Extended embedding manager with support for multiple embedding models
    and semantic density-aware processing.
    """
    
    def __init__(self):
        super().__init__()
        self.density_models = {
            "high": "text-embedding-3-large",
            "medium": "text-embedding-3-small", 
            "low": "text-embedding-ada-002"
        }
    
    async def generate_embeddings(self, 
                                 chunks: List[ProcessedChunk]) -> List[EmbeddingResult]:
        """
        Generate embeddings with model selection based on semantic density.
        """
        # Group chunks by semantic density
        density_groups = {}
        for chunk in chunks:
            density = chunk.semantic_density
            if density not in density_groups:
                density_groups[density] = []
            density_groups[density].append(chunk)
        
        all_results = []
        
        for density, group_chunks in density_groups.items():
            # Use appropriate model for semantic density
            original_model = self.model
            if density in self.density_models:
                self.model = self.density_models[density]
                logger.info(
                    "Using density-specific model",
                    density=density,
                    model=self.model,
                    chunk_count=len(group_chunks)
                )
            
            # Generate embeddings for this density group
            group_results = await super().generate_embeddings(group_chunks)
            all_results.extend(group_results)
            
            # Restore original model
            self.model = original_model
        
        return all_results