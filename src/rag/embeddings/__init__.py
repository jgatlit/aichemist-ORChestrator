"""
Embedding generation and management package.
"""
from .embedding_manager import (
    EmbeddingManager,
    HybridEmbeddingManager,
    EmbeddingResult
)

__all__ = [
    "EmbeddingManager", 
    "HybridEmbeddingManager",
    "EmbeddingResult"
]