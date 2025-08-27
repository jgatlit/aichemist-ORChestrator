"""
Graph analytics service for knowledge graph analysis and insights.

This module implements centrality measures, community detection, and graph
statistics to provide actionable insights from the knowledge graph structure.
"""
import asyncio
import logging
from typing import Dict, Any, List, Optional, Set, Tuple
from dataclasses import dataclass, field
from datetime import datetime, timezone
from collections import defaultdict, Counter
import math

from .database import get_graph_database
from ..shared.exceptions import PlatformException

logger = logging.getLogger(__name__)

class GraphAnalyticsException(PlatformException):
    """Exception raised for graph analytics operations."""
    pass

@dataclass
class NodeAnalytics:
    """Analytics data for a single node."""
    node_id: str
    name: str
    node_type: str
    degree: int
    in_degree: int
    out_degree: int
    betweenness_centrality: float
    closeness_centrality: float
    pagerank: float
    clustering_coefficient: float
    community_id: Optional[str] = None

@dataclass
class CommunityInfo:
    """Information about a detected community."""
    community_id: str
    size: int
    internal_edges: int
    external_edges: int
    modularity_contribution: float
    top_entities: List[str]
    dominant_types: List[str]

@dataclass
class GraphMetrics:
    """Overall graph metrics and statistics."""
    total_nodes: int
    total_edges: int
    density: float
    average_clustering: float
    diameter: int
    average_path_length: float
    connected_components: int
    modularity: float
    communities_detected: int
    node_type_distribution: Dict[str, int]
    relationship_type_distribution: Dict[str, int]

class GraphAnalyticsService:
    """
    Graph analytics service providing centrality measures, community detection,
    and comprehensive graph analysis capabilities.
    """
    
    def __init__(self):
        self.graph_db = None
    
    async def initialize(self):
        """Initialize the graph analytics service."""
        logger.info("Initializing Graph Analytics service...")
        self.graph_db = await get_graph_database()
        logger.info("Graph Analytics service initialized successfully")
    
    async def compute_centrality_measures(self, 
                                        tenant_id: str,
                                        limit: int = 100) -> List[NodeAnalytics]:
        """
        Compute comprehensive centrality measures for graph nodes.
        
        Args:
            tenant_id: Tenant identifier for database isolation
            limit: Maximum number of nodes to analyze
            
        Returns:
            List of nodes with centrality measures
        """
        if not self.graph_db:
            await self.initialize()
        
        # Query to get nodes with basic degree information
        degree_query = """
        MATCH (n)-[r]-(m)
        WHERE n:Entity OR n:Document OR n:Chunk
        WITH n, 
             count(r) as degree,
             count(case when startNode(r) = n then r end) as out_degree,
             count(case when endNode(r) = n then r end) as in_degree
        RETURN n.id as node_id, 
               n.name as name,
               head(labels(n)) as node_type,
               degree,
               in_degree,
               out_degree
        ORDER BY degree DESC
        LIMIT $limit
        """
        
        degree_results = await self.graph_db.execute_query(
            tenant_id,
            degree_query,
            {"limit": limit}
        )
        
        # Compute betweenness centrality using approximate algorithm
        betweenness_scores = await self._compute_betweenness_centrality(tenant_id, limit)
        
        # Compute closeness centrality
        closeness_scores = await self._compute_closeness_centrality(tenant_id, limit)
        
        # Compute PageRank
        pagerank_scores = await self._compute_pagerank(tenant_id, limit)
        
        # Compute clustering coefficients
        clustering_scores = await self._compute_clustering_coefficients(tenant_id, limit)
        
        # Combine all metrics
        node_analytics = []
        for result in degree_results:
            node_id = result["node_id"]
            
            analytics = NodeAnalytics(
                node_id=node_id,
                name=result["name"] or node_id,
                node_type=result["node_type"],
                degree=result["degree"],
                in_degree=result["in_degree"],
                out_degree=result["out_degree"],
                betweenness_centrality=betweenness_scores.get(node_id, 0.0),
                closeness_centrality=closeness_scores.get(node_id, 0.0),
                pagerank=pagerank_scores.get(node_id, 0.0),
                clustering_coefficient=clustering_scores.get(node_id, 0.0)
            )
            
            node_analytics.append(analytics)
        
        logger.info(f"Computed centrality measures for {len(node_analytics)} nodes")
        return node_analytics
    
    async def detect_communities(self, 
                               tenant_id: str,
                               algorithm: str = "louvain") -> List[CommunityInfo]:
        """
        Detect communities in the knowledge graph using specified algorithm.
        
        Args:
            tenant_id: Tenant identifier for database isolation
            algorithm: Community detection algorithm ("louvain", "label_propagation")
            
        Returns:
            List of detected communities with statistics
        """
        if not self.graph_db:
            await self.initialize()
        
        if algorithm == "louvain":
            return await self._louvain_communities(tenant_id)
        elif algorithm == "label_propagation":
            return await self._label_propagation_communities(tenant_id)
        else:
            raise GraphAnalyticsException("UnsupportedAlgorithm", 
                                        f"Algorithm {algorithm} not supported")
    
    async def compute_graph_metrics(self, tenant_id: str) -> GraphMetrics:
        """
        Compute comprehensive graph metrics and statistics.
        
        Args:
            tenant_id: Tenant identifier for database isolation
            
        Returns:
            Comprehensive graph metrics
        """
        if not self.graph_db:
            await self.initialize()
        
        # Basic graph statistics
        stats_query = """
        MATCH (n)
        OPTIONAL MATCH (n)-[r]->(m)
        WITH count(distinct n) as node_count,
             count(r) as edge_count,
             collect(distinct head(labels(n))) as node_types,
             collect(distinct type(r)) as rel_types
        
        UNWIND node_types as node_type
        WITH node_count, edge_count, node_type, rel_types,
             size([x in node_types where x = node_type]) as type_count
        
        WITH node_count, edge_count,
             collect({type: node_type, count: type_count}) as node_dist,
             rel_types
        
        UNWIND rel_types as rel_type
        WITH node_count, edge_count, node_dist, rel_type,
             size([x in rel_types where x = rel_type]) as rel_count
        
        RETURN node_count,
               edge_count,
               node_dist,
               collect({type: rel_type, count: rel_count}) as rel_dist
        """
        
        stats_result = await self.graph_db.execute_query(tenant_id, stats_query, {})
        
        if not stats_result:
            return GraphMetrics(
                total_nodes=0, total_edges=0, density=0.0,
                average_clustering=0.0, diameter=0, average_path_length=0.0,
                connected_components=0, modularity=0.0, communities_detected=0,
                node_type_distribution={}, relationship_type_distribution={}
            )
        
        result = stats_result[0]
        total_nodes = result["node_count"]
        total_edges = result["edge_count"]
        
        # Calculate graph density
        max_edges = total_nodes * (total_nodes - 1) / 2 if total_nodes > 1 else 1
        density = total_edges / max_edges if max_edges > 0 else 0.0
        
        # Node type distribution
        node_type_dist = {item["type"]: item["count"] for item in result["node_dist"]}
        rel_type_dist = {item["type"]: item["count"] for item in result["rel_dist"]}
        
        # Compute additional metrics in parallel
        clustering_task = self._compute_average_clustering(tenant_id)
        diameter_task = self._compute_diameter(tenant_id)
        components_task = self._count_connected_components(tenant_id)
        
        avg_clustering, diameter_info, components = await asyncio.gather(
            clustering_task, diameter_task, components_task, 
            return_exceptions=True
        )
        
        # Handle potential exceptions
        avg_clustering = avg_clustering if not isinstance(avg_clustering, Exception) else 0.0
        diameter = diameter_info["diameter"] if not isinstance(diameter_info, Exception) else 0
        avg_path_length = diameter_info.get("avg_path_length", 0.0) if not isinstance(diameter_info, Exception) else 0.0
        components = components if not isinstance(components, Exception) else 1
        
        # Community detection for modularity
        communities = await self.detect_communities(tenant_id, "louvain")
        modularity = await self._compute_modularity(tenant_id, communities)
        
        metrics = GraphMetrics(
            total_nodes=total_nodes,
            total_edges=total_edges,
            density=density,
            average_clustering=avg_clustering,
            diameter=diameter,
            average_path_length=avg_path_length,
            connected_components=components,
            modularity=modularity,
            communities_detected=len(communities),
            node_type_distribution=node_type_dist,
            relationship_type_distribution=rel_type_dist
        )
        
        logger.info(f"Computed graph metrics: {total_nodes} nodes, {total_edges} edges, "
                   f"{len(communities)} communities")
        
        return metrics
    
    async def get_node_neighborhood(self, 
                                  node_id: str,
                                  tenant_id: str,
                                  max_depth: int = 2,
                                  max_nodes: int = 50) -> Dict[str, Any]:
        """
        Get the neighborhood subgraph for a specific node with analytics.
        
        Args:
            node_id: ID of the central node
            tenant_id: Tenant identifier for database isolation
            max_depth: Maximum traversal depth
            max_nodes: Maximum number of nodes to include
            
        Returns:
            Neighborhood subgraph with analytics
        """
        neighborhood_query = f"""
        MATCH (center) WHERE center.id = $node_id
        OPTIONAL MATCH (center)-[r*1..{max_depth}]-(neighbor)
        
        WITH center, collect(DISTINCT neighbor) as neighbors, 
             collect(DISTINCT r) as all_rels
        
        WITH center, 
             neighbors[0..{max_nodes-1}] as limited_neighbors,
             all_rels
        
        UNWIND limited_neighbors as neighbor
        OPTIONAL MATCH (neighbor)-[rel]-(other) 
        WHERE other IN [center] + limited_neighbors
        
        WITH center, limited_neighbors, collect(DISTINCT rel) as subgraph_rels
        
        RETURN {{
            center_node: {{
                id: center.id,
                name: center.name,
                type: head(labels(center)),
                properties: properties(center)
            }},
            neighbors: [
                neighbor IN limited_neighbors | {{
                    id: neighbor.id,
                    name: neighbor.name,
                    type: head(labels(neighbor)),
                    properties: properties(neighbor)
                }}
            ],
            relationships: [
                rel IN subgraph_rels | {{
                    type: type(rel),
                    source: startNode(rel).id,
                    target: endNode(rel).id,
                    properties: properties(rel)
                }}
            ]
        }} as neighborhood
        """
        
        results = await self.graph_db.execute_query(
            tenant_id,
            neighborhood_query,
            {"node_id": node_id}
        )
        
        if not results:
            return {
                "center_node": None,
                "neighbors": [],
                "relationships": [],
                "analytics": {}
            }
        
        neighborhood = results[0]["neighborhood"]
        
        # Compute local analytics for the neighborhood
        local_analytics = await self._compute_local_analytics(
            neighborhood, tenant_id
        )
        
        neighborhood["analytics"] = local_analytics
        
        return neighborhood
    
    async def find_shortest_paths(self, 
                                source_id: str,
                                target_id: str,
                                tenant_id: str,
                                max_depth: int = 6) -> List[Dict[str, Any]]:
        """
        Find shortest paths between two nodes in the knowledge graph.
        
        Args:
            source_id: Source node ID
            target_id: Target node ID
            tenant_id: Tenant identifier for database isolation
            max_depth: Maximum path length to search
            
        Returns:
            List of shortest paths with analytics
        """
        paths_query = f"""
        MATCH (source) WHERE source.id = $source_id
        MATCH (target) WHERE target.id = $target_id
        
        MATCH path = allShortestPaths((source)-[*1..{max_depth}]-(target))
        
        RETURN [
            node IN nodes(path) | {{
                id: node.id,
                name: node.name,
                type: head(labels(node))
            }}
        ] as path_nodes,
        [
            rel IN relationships(path) | {{
                type: type(rel),
                source: startNode(rel).id,
                target: endNode(rel).id
            }}
        ] as path_relationships,
        length(path) as path_length
        
        ORDER BY path_length
        LIMIT 10
        """
        
        results = await self.graph_db.execute_query(
            tenant_id,
            paths_query,
            {"source_id": source_id, "target_id": target_id}
        )
        
        return results
    
    # Private helper methods for centrality calculations
    
    async def _compute_betweenness_centrality(self, 
                                            tenant_id: str, 
                                            limit: int) -> Dict[str, float]:
        """Compute approximate betweenness centrality using sampling."""
        # Simplified betweenness centrality using path counting
        betweenness_query = """
        MATCH (n)
        WHERE n:Entity OR n:Document OR n:Chunk
        
        WITH n
        MATCH (source)-[*1..4]-(n)-[*1..4]-(target)
        WHERE source <> target AND source <> n AND target <> n
        
        WITH n, count(*) as paths_through_node
        
        RETURN n.id as node_id, 
               toFloat(paths_through_node) / 1000.0 as betweenness
        ORDER BY betweenness DESC
        LIMIT $limit
        """
        
        results = await self.graph_db.execute_query(
            tenant_id, betweenness_query, {"limit": limit}
        )
        
        return {r["node_id"]: r["betweenness"] for r in results}
    
    async def _compute_closeness_centrality(self, 
                                          tenant_id: str, 
                                          limit: int) -> Dict[str, float]:
        """Compute closeness centrality based on average path lengths."""
        closeness_query = """
        MATCH (n)
        WHERE n:Entity OR n:Document OR n:Chunk
        
        WITH n
        MATCH (n)-[*1..5]-(other)
        WHERE n <> other
        
        WITH n, count(DISTINCT other) as reachable_nodes
        
        RETURN n.id as node_id,
               1.0 / (reachable_nodes + 1.0) as closeness
        ORDER BY closeness DESC
        LIMIT $limit
        """
        
        results = await self.graph_db.execute_query(
            tenant_id, closeness_query, {"limit": limit}
        )
        
        return {r["node_id"]: r["closeness"] for r in results}
    
    async def _compute_pagerank(self, 
                              tenant_id: str, 
                              limit: int,
                              iterations: int = 20,
                              damping: float = 0.85) -> Dict[str, float]:
        """Compute PageRank using iterative algorithm."""
        # Initialize PageRank scores
        init_query = """
        MATCH (n)
        WHERE n:Entity OR n:Document OR n:Chunk
        SET n.pagerank = 1.0
        RETURN count(n) as node_count
        """
        
        result = await self.graph_db.execute_query(tenant_id, init_query, {})
        node_count = result[0]["node_count"] if result else 1
        
        # Iterative PageRank computation
        for iteration in range(iterations):
            update_query = """
            MATCH (n)
            WHERE n:Entity OR n:Document OR n:Chunk
            
            OPTIONAL MATCH (n)<-[r]-(m)
            WHERE m:Entity OR m:Document OR m:Chunk
            
            WITH n, collect(m) as incoming_nodes
            
            WITH n, 
                 reduce(rank = 0.0, m IN incoming_nodes | 
                   rank + coalesce(m.pagerank, 1.0) / size([(m)-[]->() | 1])
                 ) as incoming_rank
            
            SET n.pagerank = $base_rank + $damping * incoming_rank
            """
            
            await self.graph_db.execute_query(
                tenant_id, 
                update_query, 
                {
                    "base_rank": (1.0 - damping) / node_count,
                    "damping": damping
                }
            )
        
        # Get final PageRank scores
        final_query = """
        MATCH (n)
        WHERE n:Entity OR n:Document OR n:Chunk
        RETURN n.id as node_id, n.pagerank as pagerank
        ORDER BY pagerank DESC
        LIMIT $limit
        """
        
        results = await self.graph_db.execute_query(
            tenant_id, final_query, {"limit": limit}
        )
        
        return {r["node_id"]: r["pagerank"] for r in results}
    
    async def _compute_clustering_coefficients(self, 
                                             tenant_id: str, 
                                             limit: int) -> Dict[str, float]:
        """Compute local clustering coefficients."""
        clustering_query = """
        MATCH (n)-[]-(neighbor1), (n)-[]-(neighbor2)
        WHERE neighbor1 <> neighbor2 AND n:Entity
        
        WITH n, neighbor1, neighbor2
        
        OPTIONAL MATCH (neighbor1)-[]-(neighbor2)
        
        WITH n, 
             count(DISTINCT [neighbor1, neighbor2]) as possible_triangles,
             count(CASE WHEN (neighbor1)-[]-(neighbor2) THEN 1 END) as actual_triangles
        
        WHERE possible_triangles > 0
        
        RETURN n.id as node_id,
               toFloat(actual_triangles) / possible_triangles as clustering
        ORDER BY clustering DESC
        LIMIT $limit
        """
        
        results = await self.graph_db.execute_query(
            tenant_id, clustering_query, {"limit": limit}
        )
        
        return {r["node_id"]: r["clustering"] for r in results}
    
    async def _louvain_communities(self, tenant_id: str) -> List[CommunityInfo]:
        """Detect communities using simplified Louvain-inspired algorithm."""
        # Simplified community detection based on modularity optimization
        community_query = """
        MATCH (n)-[r]-(m)
        WHERE n:Entity AND m:Entity
        
        WITH n, m, count(r) as edge_weight
        ORDER BY edge_weight DESC
        
        WITH collect({node1: n, node2: m, weight: edge_weight}) as edges
        
        // Simple community assignment based on highest weight connections
        UNWIND edges as edge
        
        WITH edge.node1 as n1, edge.node2 as n2, edge.weight as weight
        
        // Assign community based on node with higher degree
        MATCH (n1)-[]-(neighbor1), (n2)-[]-(neighbor2)
        WITH n1, n2, count(DISTINCT neighbor1) as deg1, count(DISTINCT neighbor2) as deg2
        
        WITH n1, n2,
             CASE WHEN deg1 >= deg2 THEN n1.id ELSE n2.id END as community_id
        
        SET n1.community_id = community_id, n2.community_id = community_id
        
        WITH DISTINCT community_id
        
        MATCH (n:Entity) WHERE n.community_id = community_id
        
        OPTIONAL MATCH (n)-[r:RELATES_TO]-(m:Entity) 
        WHERE n.community_id = m.community_id
        
        WITH community_id,
             count(DISTINCT n) as community_size,
             count(r) as internal_edges,
             collect(DISTINCT n.name) as entity_names,
             collect(DISTINCT n.type) as entity_types
        
        RETURN community_id,
               community_size,
               internal_edges,
               entity_names[0..5] as top_entities,
               entity_types
        ORDER BY community_size DESC
        """
        
        results = await self.graph_db.execute_query(tenant_id, community_query, {})
        
        communities = []
        for result in results:
            community = CommunityInfo(
                community_id=result["community_id"],
                size=result["community_size"],
                internal_edges=result["internal_edges"],
                external_edges=0,  # Would need additional computation
                modularity_contribution=0.0,  # Would need additional computation
                top_entities=result["top_entities"],
                dominant_types=result["entity_types"]
            )
            communities.append(community)
        
        return communities
    
    async def _label_propagation_communities(self, tenant_id: str) -> List[CommunityInfo]:
        """Detect communities using label propagation algorithm."""
        # Initialize each node with its own label
        init_query = """
        MATCH (n:Entity)
        SET n.label = n.id
        RETURN count(n) as initialized
        """
        
        await self.graph_db.execute_query(tenant_id, init_query, {})
        
        # Iterative label propagation
        for iteration in range(10):  # Max 10 iterations
            propagation_query = """
            MATCH (n:Entity)-[]-(neighbor:Entity)
            
            WITH n, neighbor.label as neighbor_label
            
            WITH n, neighbor_label, count(*) as label_count
            ORDER BY label_count DESC, neighbor_label
            
            WITH n, collect(neighbor_label)[0] as most_common_label
            
            SET n.label = most_common_label
            """
            
            await self.graph_db.execute_query(tenant_id, propagation_query, {})
        
        # Collect communities
        communities_query = """
        MATCH (n:Entity)
        
        WITH n.label as community_id, collect(n) as nodes
        
        WITH community_id, nodes,
             size(nodes) as community_size
        
        UNWIND nodes as node
        OPTIONAL MATCH (node)-[r:RELATES_TO]-(other)
        WHERE other IN nodes
        
        WITH community_id, community_size,
             collect(DISTINCT node.name) as entity_names,
             collect(DISTINCT node.type) as entity_types,
             count(r) as internal_edges
        
        RETURN community_id,
               community_size,
               internal_edges,
               entity_names[0..5] as top_entities,
               entity_types
        ORDER BY community_size DESC
        """
        
        results = await self.graph_db.execute_query(tenant_id, communities_query, {})
        
        communities = []
        for result in results:
            community = CommunityInfo(
                community_id=result["community_id"],
                size=result["community_size"],
                internal_edges=result["internal_edges"],
                external_edges=0,
                modularity_contribution=0.0,
                top_entities=result["top_entities"],
                dominant_types=result["entity_types"]
            )
            communities.append(community)
        
        return communities
    
    async def _compute_average_clustering(self, tenant_id: str) -> float:
        """Compute average clustering coefficient for the graph."""
        clustering_query = """
        MATCH (n:Entity)-[]-(neighbor1), (n)-[]-(neighbor2)
        WHERE neighbor1 <> neighbor2
        
        WITH n, neighbor1, neighbor2
        OPTIONAL MATCH (neighbor1)-[]-(neighbor2)
        
        WITH n, 
             count(DISTINCT [neighbor1, neighbor2]) as possible,
             count(CASE WHEN (neighbor1)-[]-(neighbor2) THEN 1 END) as actual
        
        WHERE possible > 0
        
        WITH toFloat(actual) / possible as clustering_coeff
        
        RETURN avg(clustering_coeff) as average_clustering
        """
        
        result = await self.graph_db.execute_query(tenant_id, clustering_query, {})
        return result[0]["average_clustering"] if result else 0.0
    
    async def _compute_diameter(self, tenant_id: str) -> Dict[str, Any]:
        """Compute graph diameter and average path length."""
        diameter_query = """
        MATCH (n:Entity), (m:Entity)
        WHERE n <> m
        
        WITH n, m
        MATCH path = shortestPath((n)-[*1..6]-(m))
        
        WITH length(path) as path_length
        
        RETURN max(path_length) as diameter,
               avg(toFloat(path_length)) as avg_path_length
        """
        
        result = await self.graph_db.execute_query(tenant_id, diameter_query, {})
        
        if result:
            return {
                "diameter": result[0]["diameter"] or 0,
                "avg_path_length": result[0]["avg_path_length"] or 0.0
            }
        
        return {"diameter": 0, "avg_path_length": 0.0}
    
    async def _count_connected_components(self, tenant_id: str) -> int:
        """Count connected components in the graph."""
        components_query = """
        MATCH (n:Entity)
        
        WITH n
        MATCH (n)-[*0..]-(component_node)
        
        WITH collect(DISTINCT component_node.id) as component
        
        RETURN count(DISTINCT component) as components
        """
        
        result = await self.graph_db.execute_query(tenant_id, components_query, {})
        return result[0]["components"] if result else 1
    
    async def _compute_modularity(self, 
                                tenant_id: str, 
                                communities: List[CommunityInfo]) -> float:
        """Compute modularity score for community structure."""
        if not communities:
            return 0.0
        
        # Simplified modularity computation
        total_edges_query = """
        MATCH ()-[r:RELATES_TO]-()
        RETURN count(r) as total_edges
        """
        
        result = await self.graph_db.execute_query(tenant_id, total_edges_query, {})
        total_edges = result[0]["total_edges"] if result else 1
        
        # Calculate modularity (simplified version)
        modularity = 0.0
        for community in communities:
            if total_edges > 0:
                expected_edges = (community.size * (community.size - 1)) / (2 * total_edges)
                modularity += (community.internal_edges / total_edges) - expected_edges**2
        
        return modularity
    
    async def _compute_local_analytics(self, 
                                     neighborhood: Dict[str, Any], 
                                     tenant_id: str) -> Dict[str, Any]:
        """Compute analytics for a neighborhood subgraph."""
        nodes = neighborhood.get("neighbors", []) + [neighborhood.get("center_node")]
        relationships = neighborhood.get("relationships", [])
        
        node_count = len([n for n in nodes if n])
        edge_count = len(relationships)
        
        # Local density
        max_edges = node_count * (node_count - 1) / 2 if node_count > 1 else 1
        density = edge_count / max_edges if max_edges > 0 else 0.0
        
        # Node type distribution
        type_dist = Counter()
        for node in nodes:
            if node:
                type_dist[node.get("type", "unknown")] += 1
        
        # Relationship type distribution
        rel_type_dist = Counter()
        for rel in relationships:
            rel_type_dist[rel.get("type", "unknown")] += 1
        
        return {
            "local_density": density,
            "node_count": node_count,
            "edge_count": edge_count,
            "node_type_distribution": dict(type_dist),
            "relationship_type_distribution": dict(rel_type_dist),
            "avg_degree": (2 * edge_count / node_count) if node_count > 0 else 0.0
        }

# Global analytics service instance
_analytics_service = None

async def get_graph_analytics_service() -> GraphAnalyticsService:
    """Get the global graph analytics service instance."""
    global _analytics_service
    if _analytics_service is None:
        _analytics_service = GraphAnalyticsService()
        await _analytics_service.initialize()
    return _analytics_service