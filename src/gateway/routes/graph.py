"""
FastAPI endpoints for knowledge graph operations and GraphRAG queries.

This module provides comprehensive graph-based query and analysis capabilities
following the GraphRAG patterns from the research documentation.
"""
from fastapi import APIRouter, HTTPException, Depends, Query, BackgroundTasks
from fastapi.responses import JSONResponse
from typing import Dict, Any, List, Optional, Union
from pydantic import BaseModel, Field
from datetime import datetime, timezone
import asyncio
import logging

from ...graph.hybrid_service import get_hybrid_rag_service, HybridGraphRAGService
from ...graph.retrieval import RetrievalMode, GraphRetrievalConfig
from ...graph.construction import DocumentMetadata, GraphConstructionResult
from ...graph.database import get_graph_database
from ...graph.analytics import get_graph_analytics_service
from ...graph.visualization import get_graph_visualization_service
from ..auth import get_current_user, get_tenant_context
from ...shared.models import User, Tenant

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/graph", tags=["knowledge-graph"])

# Pydantic Models for API

class HybridSearchRequest(BaseModel):
    """Request model for hybrid graph-enhanced search."""
    query: str = Field(..., description="Search query")
    max_results: int = Field(default=10, ge=1, le=50, description="Maximum results to return")
    retrieval_mode: str = Field(default="hybrid_weighted", description="Retrieval strategy")
    vector_weight: float = Field(default=0.7, ge=0.0, le=1.0, description="Weight for vector similarity")
    graph_weight: float = Field(default=0.3, ge=0.0, le=1.0, description="Weight for graph relevance")
    min_confidence: float = Field(default=0.5, ge=0.0, le=1.0, description="Minimum confidence threshold")

class DocumentIngestionRequest(BaseModel):
    """Request model for document ingestion into hybrid RAG system."""
    content: str = Field(..., description="Document content")
    title: str = Field(..., description="Document title")
    source_url: Optional[str] = Field(None, description="Source URL")
    content_type: str = Field(default="text", description="Content type")
    language: str = Field(default="en", description="Content language")
    project_id: Optional[str] = Field(None, description="Project identifier")
    tags: List[str] = Field(default_factory=list, description="Content tags")
    domain_hint: Optional[str] = Field(None, description="Domain hint for specialized extraction")

class EntityGraphRequest(BaseModel):
    """Request model for entity subgraph queries."""
    entity_name: str = Field(..., description="Entity name to explore")
    max_depth: int = Field(default=2, ge=1, le=5, description="Maximum traversal depth")

class CypherQueryRequest(BaseModel):
    """Request model for direct Cypher query execution."""
    query: str = Field(..., description="Cypher query to execute")
    parameters: Dict[str, Any] = Field(default_factory=dict, description="Query parameters")

class GraphVisualizationRequest(BaseModel):
    """Request model for graph visualization data."""
    visualization_type: str = Field(..., description="Type of visualization: full, subgraph, path, community")
    max_nodes: int = Field(default=100, ge=1, le=500, description="Maximum nodes to include")
    include_analytics: bool = Field(default=True, description="Include node analytics data")
    layout_algorithm: str = Field(default="force", description="Layout algorithm: force, circular, hierarchical")
    
    # Subgraph-specific parameters
    center_node_id: Optional[str] = Field(None, description="Center node ID for subgraph")
    max_depth: int = Field(default=2, ge=1, le=4, description="Maximum depth for subgraph")
    
    # Path-specific parameters
    source_id: Optional[str] = Field(None, description="Source node ID for path visualization")
    target_id: Optional[str] = Field(None, description="Target node ID for path visualization")
    
    # Community-specific parameters
    algorithm: str = Field(default="louvain", description="Community detection algorithm")
    min_community_size: int = Field(default=3, ge=2, description="Minimum community size")

class NodeAnalyticsRequest(BaseModel):
    """Request model for node analytics computation."""
    limit: int = Field(default=100, ge=1, le=500, description="Maximum nodes to analyze")
    include_centrality: bool = Field(default=True, description="Include centrality measures")
    include_communities: bool = Field(default=True, description="Include community detection")

# Search and Retrieval Endpoints

@router.post("/search", response_model=List[Dict[str, Any]])
async def hybrid_search(
    request: HybridSearchRequest,
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Perform hybrid search combining vector similarity and graph traversal.
    
    This endpoint implements the core GraphRAG functionality with 70% accuracy
    improvement on multi-hop queries as demonstrated in the research.
    """
    try:
        # Validate retrieval mode
        try:
            retrieval_mode = RetrievalMode(request.retrieval_mode)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid retrieval mode: {request.retrieval_mode}"
            )
        
        # Validate weights sum to 1.0 for weighted modes
        if retrieval_mode == RetrievalMode.HYBRID_WEIGHTED:
            weight_sum = request.vector_weight + request.graph_weight
            if abs(weight_sum - 1.0) > 0.01:  # Allow small floating point differences
                raise HTTPException(
                    status_code=400,
                    detail="Vector weight and graph weight must sum to 1.0"
                )
        
        # Get hybrid RAG service
        hybrid_service = await get_hybrid_rag_service()
        
        # Perform hybrid search
        results = await hybrid_service.hybrid_search(
            query=request.query,
            tenant_id=tenant.id,
            max_results=request.max_results,
            retrieval_mode=retrieval_mode,
            vector_weight=request.vector_weight,
            graph_weight=request.graph_weight
        )
        
        # Convert results to API response format
        response_results = []
        for result in results:
            response_results.append({
                "chunk_id": result.chunk_id,
                "content": result.content,
                "similarity_score": result.similarity_score,
                "graph_score": result.graph_score,
                "combined_score": result.combined_score,
                "source_document": result.source_document,
                "entities": result.entities,
                "relationships": result.relationships,
                "related_chunks": result.related_chunks,
                "retrieval_method": result.retrieval_method,
                "metadata": result.metadata
            })
        
        logger.info(f"Hybrid search completed: {len(results)} results for tenant {tenant.id}")
        return response_results
        
    except Exception as e:
        logger.error(f"Hybrid search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/search/vector-only")
async def vector_only_search(
    query: str = Query(..., description="Search query"),
    max_results: int = Query(default=10, ge=1, le=50),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """Perform vector-only search for baseline comparison."""
    try:
        hybrid_service = await get_hybrid_rag_service()
        
        results = await hybrid_service.hybrid_search(
            query=query,
            tenant_id=tenant.id,
            max_results=max_results,
            retrieval_mode=RetrievalMode.VECTOR_ONLY
        )
        
        return [
            {
                "chunk_id": result.chunk_id,
                "content": result.content,
                "similarity_score": result.similarity_score,
                "source_document": result.source_document,
                "entities": result.entities
            }
            for result in results
        ]
        
    except Exception as e:
        logger.error(f"Vector-only search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/search/graph-only")
async def graph_only_search(
    query: str = Query(..., description="Search query"),
    max_results: int = Query(default=10, ge=1, le=50),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """Perform graph-only search using entity relationships."""
    try:
        hybrid_service = await get_hybrid_rag_service()
        
        results = await hybrid_service.hybrid_search(
            query=query,
            tenant_id=tenant.id,
            max_results=max_results,
            retrieval_mode=RetrievalMode.GRAPH_ONLY
        )
        
        return [
            {
                "chunk_id": result.chunk_id,
                "content": result.content,
                "graph_score": result.graph_score,
                "source_document": result.source_document,
                "entities": result.entities,
                "relationships": result.relationships,
                "related_chunks": result.related_chunks
            }
            for result in results
        ]
        
    except Exception as e:
        logger.error(f"Graph-only search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Document Management Endpoints

@router.post("/documents/ingest", response_model=Dict[str, Any])
async def ingest_document(
    request: DocumentIngestionRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Ingest document into hybrid RAG system with parallel vector and graph processing.
    
    This endpoint implements the streaming ingestion pipeline with entity extraction
    and knowledge graph construction as specified in the research.
    """
    try:
        # Generate document ID
        import uuid
        document_id = f"doc_{uuid.uuid4().hex[:12]}"
        
        # Create document metadata
        metadata = DocumentMetadata(
            document_id=document_id,
            title=request.title,
            source_url=request.source_url,
            content_type=request.content_type,
            language=request.language,
            word_count=len(request.content.split()),
            created_at=datetime.now(timezone.utc),
            tenant_id=tenant.id,
            project_id=request.project_id,
            tags=request.tags
        )
        
        # Get hybrid RAG service
        hybrid_service = await get_hybrid_rag_service()
        
        # Perform document ingestion
        result = await hybrid_service.ingest_document(
            content=request.content,
            metadata=metadata,
            domain_hint=request.domain_hint
        )
        
        logger.info(f"Document ingestion completed: {document_id} for tenant {tenant.id}")
        
        return {
            "document_id": result.document_id,
            "chunks_processed": result.chunks_processed,
            "entities_extracted": result.entities_extracted,
            "relationships_created": result.relationships_created,
            "graph_nodes_created": result.graph_nodes_created,
            "vector_embeddings_stored": result.vector_embeddings_stored,
            "processing_time_ms": result.processing_time_ms,
            "success": result.success,
            "errors": result.errors,
            "tenant_id": tenant.id
        }
        
    except Exception as e:
        logger.error(f"Document ingestion failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/documents/{document_id}")
async def delete_document(
    document_id: str,
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """Delete document from both vector and graph stores."""
    try:
        hybrid_service = await get_hybrid_rag_service()
        
        success = await hybrid_service.delete_document(document_id, tenant.id)
        
        if success:
            logger.info(f"Document deleted: {document_id} for tenant {tenant.id}")
            return {"message": "Document deleted successfully", "document_id": document_id}
        else:
            raise HTTPException(status_code=404, detail="Document not found or deletion failed")
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Document deletion failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/documents/{document_id}/entities")
async def get_document_entities(
    document_id: str,
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """Get all entities mentioned in a specific document."""
    try:
        hybrid_service = await get_hybrid_rag_service()
        
        entities = await hybrid_service.get_document_entities(document_id, tenant.id)
        
        return {
            "document_id": document_id,
            "entities": entities,
            "entity_count": len(entities),
            "tenant_id": tenant.id
        }
        
    except Exception as e:
        logger.error(f"Failed to get document entities: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Entity and Graph Exploration Endpoints

@router.post("/entities/subgraph", response_model=Dict[str, Any])
async def get_entity_subgraph(
    request: EntityGraphRequest,
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Get entity subgraph for visualization and analysis.
    
    This endpoint enables exploration of entity relationships within
    the knowledge graph structure.
    """
    try:
        hybrid_service = await get_hybrid_rag_service()
        
        subgraph = await hybrid_service.get_entity_graph(
            entity_name=request.entity_name,
            tenant_id=tenant.id,
            max_depth=request.max_depth
        )
        
        return {
            "entity_name": request.entity_name,
            "max_depth": request.max_depth,
            "subgraph": subgraph,
            "tenant_id": tenant.id
        }
        
    except Exception as e:
        logger.error(f"Failed to get entity subgraph: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/entities/search")
async def search_entities(
    query: str = Query(..., description="Entity name to search for"),
    entity_type: Optional[str] = Query(None, description="Filter by entity type"),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """Search for entities by name and optionally filter by type."""
    try:
        graph_db = await get_graph_database()
        
        # Build search query
        where_clauses = ["toLower(entity.name) CONTAINS toLower($query)"]
        parameters = {"query": query}
        
        if entity_type:
            where_clauses.append("entity.type = $entity_type")
            parameters["entity_type"] = entity_type
        
        search_query = f"""
        MATCH (entity:Entity)
        WHERE {" AND ".join(where_clauses)}
        RETURN entity.id as id,
               entity.name as name,
               entity.type as type,
               entity.confidence as confidence,
               entity.description as description,
               entity.mention_count as mention_count
        ORDER BY entity.mention_count DESC, entity.confidence DESC
        LIMIT $limit
        """
        
        parameters["limit"] = limit
        results = await graph_db.execute_query(tenant.id, search_query, parameters)
        
        return {
            "query": query,
            "entity_type": entity_type,
            "entities": results,
            "count": len(results),
            "tenant_id": tenant.id
        }
        
    except Exception as e:
        logger.error(f"Entity search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Direct Graph Query Endpoints

@router.post("/query/cypher")
async def execute_cypher_query(
    request: CypherQueryRequest,
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Execute direct Cypher query on the knowledge graph.
    
    WARNING: This endpoint allows direct database access and should be used
    carefully. Consider implementing query validation and sanitization.
    """
    try:
        graph_db = await get_graph_database()
        
        # Basic safety checks
        dangerous_keywords = ['DELETE', 'DROP', 'CREATE', 'MERGE', 'SET', 'REMOVE']
        query_upper = request.query.upper()
        
        # Allow only read queries by default
        if any(keyword in query_upper for keyword in dangerous_keywords):
            raise HTTPException(
                status_code=403,
                detail="Write operations not allowed through this endpoint"
            )
        
        # Execute query
        results = await graph_db.execute_query(
            tenant.id, 
            request.query, 
            request.parameters
        )
        
        return {
            "query": request.query,
            "parameters": request.parameters,
            "results": results,
            "result_count": len(results),
            "tenant_id": tenant.id
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Cypher query execution failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/query/nlp-to-cypher")
async def natural_language_to_cypher(
    question: str = Query(..., description="Natural language question"),
    execute: bool = Query(default=False, description="Whether to execute the generated query"),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Convert natural language question to Cypher query using LLM.
    
    This endpoint implements text-to-Cypher generation with few-shot examples
    as described in the GraphRAG research patterns.
    """
    try:
        from ...graph.retrieval import get_graph_retrieval_service
        
        graph_retrieval = await get_graph_retrieval_service()
        
        # Generate Cypher query from natural language
        cypher_query = await graph_retrieval._generate_cypher_query(question)
        
        response = {
            "question": question,
            "generated_query": cypher_query,
            "tenant_id": tenant.id
        }
        
        # Optionally execute the generated query
        if execute and cypher_query:
            try:
                graph_db = await get_graph_database()
                results = await graph_db.execute_query(tenant.id, cypher_query)
                response["results"] = results
                response["result_count"] = len(results)
            except Exception as e:
                response["execution_error"] = str(e)
        
        return response
        
    except Exception as e:
        logger.error(f"NLP to Cypher conversion failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Analytics and Statistics Endpoints

@router.get("/statistics")
async def get_graph_statistics(
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """Get comprehensive statistics for tenant's hybrid RAG system."""
    try:
        hybrid_service = await get_hybrid_rag_service()
        
        stats = await hybrid_service.get_tenant_statistics(tenant.id)
        
        return stats
        
    except Exception as e:
        logger.error(f"Failed to get graph statistics: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/health")
async def graph_health_check():
    """Health check for knowledge graph services."""
    try:
        graph_db = await get_graph_database()
        
        # Test basic connectivity
        system_stats = await graph_db.execute_query(
            "system",  # Use system database
            "CALL dbms.components() YIELD versions RETURN versions[0] as version"
        )
        
        return {
            "status": "healthy",
            "neo4j_version": system_stats[0]["version"] if system_stats else "unknown",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "services": {
                "graph_database": "operational",
                "entity_extraction": "operational", 
                "graph_construction": "operational",
                "hybrid_retrieval": "operational"
            }
        }
        
    except Exception as e:
        logger.error(f"Graph health check failed: {e}")
        return {
            "status": "unhealthy",
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

# Graph Analytics Endpoints

@router.post("/analytics/centrality")
async def compute_node_centrality(
    request: NodeAnalyticsRequest,
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Compute centrality measures for knowledge graph nodes.
    
    Returns comprehensive centrality analysis including degree, betweenness,
    closeness, PageRank, and clustering coefficients.
    """
    try:
        analytics_service = await get_graph_analytics_service()
        
        # Compute centrality measures
        node_analytics = await analytics_service.compute_centrality_measures(
            tenant_id=tenant.id,
            limit=request.limit
        )
        
        # Convert to serializable format
        centrality_data = [
            {
                "node_id": na.node_id,
                "name": na.name,
                "node_type": na.node_type,
                "degree": na.degree,
                "in_degree": na.in_degree,
                "out_degree": na.out_degree,
                "betweenness_centrality": na.betweenness_centrality,
                "closeness_centrality": na.closeness_centrality,
                "pagerank": na.pagerank,
                "clustering_coefficient": na.clustering_coefficient,
                "community_id": na.community_id
            } for na in node_analytics
        ]
        
        return {
            "centrality_measures": centrality_data,
            "total_nodes_analyzed": len(centrality_data),
            "tenant_id": tenant.id,
            "computed_at": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Centrality computation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/analytics/communities")
async def detect_graph_communities(
    algorithm: str = Query(default="louvain", description="Community detection algorithm"),
    min_size: int = Query(default=3, ge=2, description="Minimum community size"),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Detect communities in the knowledge graph using specified algorithm.
    
    Supports Louvain and label propagation algorithms for community detection.
    """
    try:
        analytics_service = await get_graph_analytics_service()
        
        # Detect communities
        communities = await analytics_service.detect_communities(
            tenant_id=tenant.id,
            algorithm=algorithm
        )
        
        # Filter by minimum size
        large_communities = [c for c in communities if c.size >= min_size]
        
        # Convert to serializable format
        community_data = [
            {
                "community_id": c.community_id,
                "size": c.size,
                "internal_edges": c.internal_edges,
                "external_edges": c.external_edges,
                "modularity_contribution": c.modularity_contribution,
                "top_entities": c.top_entities,
                "dominant_types": c.dominant_types
            } for c in large_communities
        ]
        
        return {
            "communities": community_data,
            "algorithm": algorithm,
            "total_communities": len(large_communities),
            "min_community_size": min_size,
            "tenant_id": tenant.id,
            "computed_at": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Community detection failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/analytics/metrics")
async def get_graph_metrics(
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Get comprehensive graph metrics and topology analysis.
    
    Returns graph density, clustering, diameter, connected components,
    modularity, and node/relationship type distributions.
    """
    try:
        analytics_service = await get_graph_analytics_service()
        
        # Compute comprehensive metrics
        metrics = await analytics_service.compute_graph_metrics(tenant.id)
        
        return {
            "graph_metrics": {
                "total_nodes": metrics.total_nodes,
                "total_edges": metrics.total_edges,
                "density": metrics.density,
                "average_clustering": metrics.average_clustering,
                "diameter": metrics.diameter,
                "average_path_length": metrics.average_path_length,
                "connected_components": metrics.connected_components,
                "modularity": metrics.modularity,
                "communities_detected": metrics.communities_detected,
                "node_type_distribution": metrics.node_type_distribution,
                "relationship_type_distribution": metrics.relationship_type_distribution
            },
            "tenant_id": tenant.id,
            "computed_at": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Graph metrics computation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/analytics/neighborhood/{node_id}")
async def get_node_neighborhood_analytics(
    node_id: str,
    max_depth: int = Query(default=2, ge=1, le=4, description="Maximum traversal depth"),
    max_nodes: int = Query(default=50, ge=1, le=200, description="Maximum nodes in neighborhood"),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Get neighborhood analytics for a specific node.
    
    Returns the local subgraph with analytics for the specified node
    including its neighbors and local graph properties.
    """
    try:
        analytics_service = await get_graph_analytics_service()
        
        # Get neighborhood with analytics
        neighborhood = await analytics_service.get_node_neighborhood(
            node_id=node_id,
            tenant_id=tenant.id,
            max_depth=max_depth,
            max_nodes=max_nodes
        )
        
        return {
            "neighborhood": neighborhood,
            "center_node_id": node_id,
            "max_depth": max_depth,
            "tenant_id": tenant.id,
            "computed_at": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Neighborhood analytics failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/analytics/paths/{source_id}/{target_id}")
async def find_shortest_paths_analytics(
    source_id: str,
    target_id: str,
    max_depth: int = Query(default=6, ge=1, le=10, description="Maximum path length"),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Find and analyze shortest paths between two nodes.
    
    Returns all shortest paths between source and target nodes
    with path analysis and intermediate node information.
    """
    try:
        analytics_service = await get_graph_analytics_service()
        
        # Find shortest paths
        paths = await analytics_service.find_shortest_paths(
            source_id=source_id,
            target_id=target_id,
            tenant_id=tenant.id,
            max_depth=max_depth
        )
        
        return {
            "shortest_paths": paths,
            "source_id": source_id,
            "target_id": target_id,
            "paths_found": len(paths),
            "shortest_length": paths[0]["path_length"] if paths else None,
            "max_depth_searched": max_depth,
            "tenant_id": tenant.id,
            "computed_at": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Shortest paths analysis failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Graph Visualization Endpoints

@router.post("/visualization")
async def generate_graph_visualization(
    request: GraphVisualizationRequest,
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_tenant_context)
):
    """
    Generate graph visualization data for different visualization types.
    
    Supports full graph, subgraph, path, and community visualizations
    with optimized layouts for interactive exploration.
    """
    try:
        viz_service = await get_graph_visualization_service()
        
        if request.visualization_type == "full":
            visualization = await viz_service.get_full_graph_visualization(
                tenant_id=tenant.id,
                max_nodes=request.max_nodes,
                include_analytics=request.include_analytics,
                layout_algorithm=request.layout_algorithm
            )
            
        elif request.visualization_type == "subgraph":
            if not request.center_node_id:
                raise HTTPException(
                    status_code=400,
                    detail="center_node_id required for subgraph visualization"
                )
            
            visualization = await viz_service.get_subgraph_visualization(
                center_node_id=request.center_node_id,
                tenant_id=tenant.id,
                max_depth=request.max_depth,
                max_nodes=request.max_nodes,
                include_analytics=request.include_analytics
            )
            
        elif request.visualization_type == "path":
            if not request.source_id or not request.target_id:
                raise HTTPException(
                    status_code=400,
                    detail="source_id and target_id required for path visualization"
                )
            
            visualization = await viz_service.get_path_visualization(
                source_id=request.source_id,
                target_id=request.target_id,
                tenant_id=tenant.id,
                max_paths=5
            )
            
        elif request.visualization_type == "community":
            visualization = await viz_service.get_community_visualization(
                tenant_id=tenant.id,
                algorithm=request.algorithm,
                min_community_size=request.min_community_size
            )
            
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported visualization type: {request.visualization_type}"
            )
        
        return {
            "visualization_data": visualization.to_d3_format(),
            "vis_js_format": visualization.to_vis_format(),
            "request_parameters": request.dict(),
            "tenant_id": tenant.id,
            "generated_at": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Graph visualization generation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/visualization/formats")
async def get_visualization_formats():
    """
    Get supported visualization formats and their specifications.
    
    Returns information about D3.js and vis.js data formats,
    layout algorithms, and visualization types.
    """
    return {
        "visualization_types": [
            {
                "type": "full",
                "description": "Complete knowledge graph visualization",
                "parameters": ["max_nodes", "include_analytics", "layout_algorithm"]
            },
            {
                "type": "subgraph", 
                "description": "Neighborhood subgraph around a center node",
                "parameters": ["center_node_id", "max_depth", "max_nodes"]
            },
            {
                "type": "path",
                "description": "Shortest paths between two nodes",
                "parameters": ["source_id", "target_id", "max_paths"]
            },
            {
                "type": "community",
                "description": "Community-based graph visualization",
                "parameters": ["algorithm", "min_community_size"]
            }
        ],
        "layout_algorithms": [
            "force", "circular", "hierarchical", "radial"
        ],
        "output_formats": [
            {
                "name": "d3_format",
                "description": "D3.js compatible nodes/links structure",
                "structure": {"nodes": [], "links": []}
            },
            {
                "name": "vis_format", 
                "description": "vis.js compatible nodes/edges structure",
                "structure": {"nodes": [], "edges": []}
            }
        ],
        "community_algorithms": ["louvain", "label_propagation"],
        "supported_libraries": ["D3.js", "vis.js", "Cytoscape.js", "Sigma.js"]
    }