"""
Knowledge graph module for the Hybrid AI Agent Platform.

This module implements the comprehensive GraphRAG system integrating:
- Neo4j knowledge graph construction and management
- Entity extraction using LLM-based NER
- Relationship mining and graph construction
- Hybrid retrieval combining vector and graph-based search
- Text-to-Cypher query generation
- Multi-tenant database isolation
- Graph analytics and centrality measures
- Interactive graph visualization

The implementation follows the research patterns that demonstrate 70% accuracy
improvements on complex multi-hop queries through hybrid approaches.
"""

# Core services
from .database import Neo4jConnection, get_graph_database
from .extraction import EntityExtractor, get_entity_extractor
from .construction import GraphConstructor, get_graph_constructor
from .retrieval import GraphRetrievalService, get_graph_retrieval_service
from .hybrid_service import HybridGraphRAGService, get_hybrid_rag_service
from .analytics import GraphAnalyticsService, get_graph_analytics_service
from .visualization import GraphVisualizationService, get_graph_visualization_service

# Data models and enums
from .extraction import EntityType, RelationshipType, ExtractionResult
from .construction import DocumentMetadata, ChunkMetadata, GraphConstructionResult
from .retrieval import RetrievalMode, GraphRetrievalConfig, EnhancedResult
from .analytics import NodeAnalytics, CommunityInfo, GraphMetrics
from .visualization import VisualizationNode, VisualizationEdge, VisualizationGraph

__all__ = [
    # Core services
    "Neo4jConnection",
    "get_graph_database",
    "EntityExtractor", 
    "get_entity_extractor",
    "GraphConstructor",
    "get_graph_constructor",
    "GraphRetrievalService",
    "get_graph_retrieval_service",
    "HybridGraphRAGService",
    "get_hybrid_rag_service",
    "GraphAnalyticsService",
    "get_graph_analytics_service",
    "GraphVisualizationService",
    "get_graph_visualization_service",
    
    # Data models and enums
    "EntityType",
    "RelationshipType", 
    "ExtractionResult",
    "DocumentMetadata",
    "ChunkMetadata",
    "GraphConstructionResult",
    "RetrievalMode",
    "GraphRetrievalConfig",
    "EnhancedResult",
    "NodeAnalytics",
    "CommunityInfo",
    "GraphMetrics",
    "VisualizationNode",
    "VisualizationEdge",
    "VisualizationGraph",
]