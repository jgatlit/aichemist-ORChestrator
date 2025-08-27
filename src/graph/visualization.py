"""
Graph visualization service providing data structures and endpoints
for interactive knowledge graph visualization.

This module generates visualization-ready data structures optimized
for D3.js, vis.js, and other graph visualization libraries.
"""
import asyncio
import logging
from typing import Dict, Any, List, Optional, Set, Tuple, Union
from dataclasses import dataclass, field
from datetime import datetime, timezone
from collections import defaultdict, Counter
import json
import math

from .database import get_graph_database
from .analytics import get_graph_analytics_service, NodeAnalytics
from ..shared.exceptions import PlatformException

logger = logging.getLogger(__name__)

class GraphVisualizationException(PlatformException):
    """Exception raised for graph visualization operations."""
    pass

@dataclass 
class VisualizationNode:
    """Node data structure optimized for visualization."""
    id: str
    name: str
    label: str
    node_type: str
    size: float = 10.0
    color: str = "#1f77b4"
    group: str = "default"
    properties: Dict[str, Any] = field(default_factory=dict)
    analytics: Optional[Dict[str, float]] = None
    x: Optional[float] = None
    y: Optional[float] = None
    fixed: bool = False

@dataclass
class VisualizationEdge:
    """Edge data structure optimized for visualization."""
    id: str
    source: str
    target: str
    label: str
    edge_type: str
    weight: float = 1.0
    color: str = "#999999"
    width: float = 1.0
    properties: Dict[str, Any] = field(default_factory=dict)
    directed: bool = True

@dataclass
class VisualizationGraph:
    """Complete graph visualization data structure."""
    nodes: List[VisualizationNode]
    edges: List[VisualizationEdge]
    metadata: Dict[str, Any] = field(default_factory=dict)
    layout_config: Dict[str, Any] = field(default_factory=dict)
    
    def to_d3_format(self) -> Dict[str, Any]:
        """Convert to D3.js compatible format."""
        return {
            "nodes": [
                {
                    "id": node.id,
                    "name": node.name,
                    "label": node.label,
                    "type": node.node_type,
                    "size": node.size,
                    "color": node.color,
                    "group": node.group,
                    "properties": node.properties,
                    "analytics": node.analytics or {},
                    "x": node.x,
                    "y": node.y,
                    "fx": node.x if node.fixed else None,
                    "fy": node.y if node.fixed else None
                } for node in self.nodes
            ],
            "links": [
                {
                    "id": edge.id,
                    "source": edge.source,
                    "target": edge.target,
                    "label": edge.label,
                    "type": edge.edge_type,
                    "value": edge.weight,
                    "color": edge.color,
                    "width": edge.width,
                    "properties": edge.properties
                } for edge in self.edges
            ],
            "metadata": self.metadata,
            "layout": self.layout_config
        }
    
    def to_vis_format(self) -> Dict[str, Any]:
        """Convert to vis.js compatible format."""
        return {
            "nodes": [
                {
                    "id": node.id,
                    "label": node.name,
                    "title": f"{node.node_type}: {node.name}",
                    "size": node.size,
                    "color": node.color,
                    "group": node.group,
                    "physics": not node.fixed,
                    "x": node.x,
                    "y": node.y,
                    "properties": node.properties
                } for node in self.nodes
            ],
            "edges": [
                {
                    "id": edge.id,
                    "from": edge.source,
                    "to": edge.target,
                    "label": edge.label,
                    "width": edge.width,
                    "color": edge.color,
                    "arrows": "to" if edge.directed else "",
                    "properties": edge.properties
                } for edge in self.edges
            ]
        }

class GraphVisualizationService:
    """
    Graph visualization service providing data structures and utilities
    for interactive knowledge graph visualization and exploration.
    """
    
    # Color schemes for different node types
    NODE_TYPE_COLORS = {
        "Entity": "#1f77b4",      # Blue
        "Document": "#ff7f0e",     # Orange  
        "Chunk": "#2ca02c",        # Green
        "Person": "#d62728",       # Red
        "Organization": "#9467bd",  # Purple
        "Location": "#8c564b",     # Brown
        "Event": "#e377c2",        # Pink
        "Concept": "#7f7f7f",      # Gray
        "Product": "#bcbd22",      # Olive
        "Technology": "#17becf",   # Cyan
        "default": "#1f77b4"
    }
    
    # Edge type styling
    EDGE_TYPE_STYLES = {
        "RELATES_TO": {"color": "#999999", "width": 1.0},
        "MENTIONS": {"color": "#66c2a5", "width": 1.5},
        "CONTAINS": {"color": "#fc8d62", "width": 2.0},
        "PART_OF": {"color": "#8da0cb", "width": 1.5},
        "SIMILAR_TO": {"color": "#e78ac3", "width": 1.0},
        "REFERENCES": {"color": "#a6d854", "width": 1.0},
        "INFLUENCED_BY": {"color": "#ffd92f", "width": 1.0},
        "LOCATED_IN": {"color": "#e5c494", "width": 1.0},
        "WORKS_AT": {"color": "#b3b3b3", "width": 1.0},
        "COLLABORATED_WITH": {"color": "#80b1d3", "width": 1.0},
        "default": {"color": "#999999", "width": 1.0}
    }
    
    def __init__(self):
        self.graph_db = None
        self.analytics_service = None
    
    async def initialize(self):
        """Initialize the graph visualization service."""
        logger.info("Initializing Graph Visualization service...")
        self.graph_db = await get_graph_database()
        self.analytics_service = await get_graph_analytics_service()
        logger.info("Graph Visualization service initialized successfully")
    
    async def get_full_graph_visualization(self, 
                                         tenant_id: str,
                                         max_nodes: int = 500,
                                         include_analytics: bool = True,
                                         layout_algorithm: str = "force") -> VisualizationGraph:
        """
        Generate visualization data for the complete knowledge graph.
        
        Args:
            tenant_id: Tenant identifier for database isolation
            max_nodes: Maximum number of nodes to include
            include_analytics: Whether to include node analytics data
            layout_algorithm: Layout algorithm hint ("force", "circular", "hierarchical")
            
        Returns:
            Complete visualization graph data
        """
        if not self.graph_db:
            await self.initialize()
        
        # Get nodes and edges from the database
        graph_query = f"""
        MATCH (n)
        WHERE n:Entity OR n:Document OR n:Chunk
        
        WITH n
        ORDER BY 
            CASE 
                WHEN n:Document THEN 1
                WHEN n:Entity THEN 2  
                WHEN n:Chunk THEN 3
                ELSE 4
            END,
            coalesce(n.name, n.id)
        LIMIT {max_nodes}
        
        WITH collect(n) as nodes
        
        UNWIND nodes as node
        OPTIONAL MATCH (node)-[rel]-(connected)
        WHERE connected IN nodes
        
        WITH nodes, 
             collect(DISTINCT {{
                 id: id(rel),
                 type: type(rel),
                 source_id: startNode(rel).id,
                 target_id: endNode(rel).id,
                 properties: properties(rel)
             }}) as edges
        
        RETURN [
            node IN nodes | {{
                id: node.id,
                name: coalesce(node.name, node.title, node.id),
                type: head(labels(node)),
                properties: properties(node)
            }}
        ] as graph_nodes,
        edges as graph_edges
        """
        
        result = await self.graph_db.execute_query(tenant_id, graph_query, {})
        
        if not result:
            return VisualizationGraph(nodes=[], edges=[])
        
        graph_data = result[0]
        nodes_data = graph_data["graph_nodes"]
        edges_data = graph_data["graph_edges"]
        
        # Get analytics data if requested
        analytics_data = {}
        if include_analytics:
            try:
                node_analytics = await self.analytics_service.compute_centrality_measures(
                    tenant_id, limit=max_nodes
                )
                analytics_data = {na.node_id: {
                    "degree": na.degree,
                    "betweenness_centrality": na.betweenness_centrality,
                    "pagerank": na.pagerank,
                    "clustering_coefficient": na.clustering_coefficient
                } for na in node_analytics}
            except Exception as e:
                logger.warning(f"Failed to compute analytics: {e}")
        
        # Convert to visualization nodes
        viz_nodes = []
        for node_data in nodes_data:
            node_id = node_data["id"]
            node_type = node_data["type"]
            
            analytics = analytics_data.get(node_id, {})
            
            # Determine node size based on analytics (PageRank or degree)
            base_size = 10.0
            if analytics:
                # Size based on PageRank (scaled)
                pagerank = analytics.get("pagerank", 0.0)
                degree = analytics.get("degree", 1)
                size = base_size + (pagerank * 50) + (math.log(degree + 1) * 5)
            else:
                size = base_size
            
            viz_node = VisualizationNode(
                id=node_id,
                name=node_data["name"],
                label=node_data["name"],
                node_type=node_type,
                size=min(size, 50.0),  # Cap maximum size
                color=self.NODE_TYPE_COLORS.get(node_type, self.NODE_TYPE_COLORS["default"]),
                group=node_type,
                properties=node_data["properties"],
                analytics=analytics
            )
            
            viz_nodes.append(viz_node)
        
        # Convert to visualization edges
        viz_edges = []
        for edge_data in edges_data:
            edge_type = edge_data["type"]
            style = self.EDGE_TYPE_STYLES.get(edge_type, self.EDGE_TYPE_STYLES["default"])
            
            viz_edge = VisualizationEdge(
                id=str(edge_data["id"]),
                source=edge_data["source_id"],
                target=edge_data["target_id"],
                label=edge_type.replace("_", " ").title(),
                edge_type=edge_type,
                weight=1.0,
                color=style["color"],
                width=style["width"],
                properties=edge_data["properties"]
            )
            
            viz_edges.append(viz_edge)
        
        # Generate layout configuration
        layout_config = self._generate_layout_config(layout_algorithm, len(viz_nodes))
        
        # Create metadata
        metadata = {
            "total_nodes": len(viz_nodes),
            "total_edges": len(viz_edges),
            "node_types": list(set(node.node_type for node in viz_nodes)),
            "edge_types": list(set(edge.edge_type for edge in viz_edges)),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "tenant_id": tenant_id,
            "layout_algorithm": layout_algorithm,
            "includes_analytics": include_analytics
        }
        
        visualization = VisualizationGraph(
            nodes=viz_nodes,
            edges=viz_edges,
            metadata=metadata,
            layout_config=layout_config
        )
        
        logger.info(f"Generated visualization with {len(viz_nodes)} nodes and {len(viz_edges)} edges")
        
        return visualization
    
    async def get_subgraph_visualization(self,
                                       center_node_id: str,
                                       tenant_id: str,
                                       max_depth: int = 2,
                                       max_nodes: int = 100,
                                       include_analytics: bool = True) -> VisualizationGraph:
        """
        Generate visualization data for a subgraph centered on a specific node.
        
        Args:
            center_node_id: ID of the central node
            tenant_id: Tenant identifier for database isolation
            max_depth: Maximum traversal depth
            max_nodes: Maximum number of nodes to include
            include_analytics: Whether to include node analytics
            
        Returns:
            Subgraph visualization data
        """
        if not self.graph_db:
            await self.initialize()
        
        # Get neighborhood from analytics service
        neighborhood = await self.analytics_service.get_node_neighborhood(
            center_node_id, tenant_id, max_depth, max_nodes
        )
        
        if not neighborhood["center_node"]:
            return VisualizationGraph(nodes=[], edges=[])
        
        # Convert neighborhood to visualization format
        viz_nodes = []
        
        # Add center node (highlighted)
        center = neighborhood["center_node"]
        center_viz = VisualizationNode(
            id=center["id"],
            name=center["name"],
            label=center["name"],
            node_type=center["type"],
            size=25.0,  # Larger size for center node
            color="#ff0000",  # Red for center
            group="center",
            properties=center["properties"],
            fixed=True,
            x=0.0,
            y=0.0
        )
        viz_nodes.append(center_viz)
        
        # Add neighbor nodes in circular layout
        neighbors = neighborhood["neighbors"]
        if neighbors:
            angle_step = 2 * math.pi / len(neighbors)
            radius = 150.0
            
            for i, neighbor in enumerate(neighbors):
                angle = i * angle_step
                x = radius * math.cos(angle)
                y = radius * math.sin(angle)
                
                neighbor_viz = VisualizationNode(
                    id=neighbor["id"],
                    name=neighbor["name"],
                    label=neighbor["name"],
                    node_type=neighbor["type"],
                    size=15.0,
                    color=self.NODE_TYPE_COLORS.get(neighbor["type"], self.NODE_TYPE_COLORS["default"]),
                    group=neighbor["type"],
                    properties=neighbor["properties"],
                    x=x,
                    y=y
                )
                viz_nodes.append(neighbor_viz)
        
        # Convert relationships to visualization edges
        viz_edges = []
        for rel in neighborhood["relationships"]:
            edge_type = rel["type"]
            style = self.EDGE_TYPE_STYLES.get(edge_type, self.EDGE_TYPE_STYLES["default"])
            
            viz_edge = VisualizationEdge(
                id=f"{rel['source']}_{rel['target']}_{edge_type}",
                source=rel["source"],
                target=rel["target"],
                label=edge_type.replace("_", " ").title(),
                edge_type=edge_type,
                weight=1.0,
                color=style["color"],
                width=style["width"],
                properties=rel["properties"]
            )
            viz_edges.append(viz_edge)
        
        # Generate metadata
        metadata = {
            "center_node": center_node_id,
            "max_depth": max_depth,
            "total_nodes": len(viz_nodes),
            "total_edges": len(viz_edges),
            "local_analytics": neighborhood.get("analytics", {}),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "tenant_id": tenant_id
        }
        
        # Layout config for radial layout
        layout_config = {
            "algorithm": "radial",
            "center_fixed": True,
            "radius": radius if neighbors else 0,
            "physics_enabled": False
        }
        
        visualization = VisualizationGraph(
            nodes=viz_nodes,
            edges=viz_edges,
            metadata=metadata,
            layout_config=layout_config
        )
        
        logger.info(f"Generated subgraph visualization with {len(viz_nodes)} nodes, "
                   f"centered on {center_node_id}")
        
        return visualization
    
    async def get_path_visualization(self,
                                   source_id: str,
                                   target_id: str,
                                   tenant_id: str,
                                   max_paths: int = 5) -> VisualizationGraph:
        """
        Generate visualization for shortest paths between two nodes.
        
        Args:
            source_id: Source node ID
            target_id: Target node ID
            tenant_id: Tenant identifier for database isolation
            max_paths: Maximum number of paths to visualize
            
        Returns:
            Path visualization data
        """
        if not self.graph_db:
            await self.initialize()
        
        # Get shortest paths from analytics service
        paths = await self.analytics_service.find_shortest_paths(
            source_id, target_id, tenant_id
        )
        
        if not paths:
            return VisualizationGraph(nodes=[], edges=[])
        
        # Collect all unique nodes and edges from paths
        all_nodes = {}
        all_edges = set()
        
        for i, path in enumerate(paths[:max_paths]):
            path_nodes = path["path_nodes"]
            path_rels = path["path_relationships"]
            
            # Add nodes with path information
            for j, node in enumerate(path_nodes):
                node_id = node["id"]
                if node_id not in all_nodes:
                    all_nodes[node_id] = {
                        "id": node_id,
                        "name": node["name"],
                        "type": node["type"],
                        "paths": [],
                        "is_source": node_id == source_id,
                        "is_target": node_id == target_id
                    }
                
                all_nodes[node_id]["paths"].append({
                    "path_id": i,
                    "position": j,
                    "path_length": len(path_nodes) - 1
                })
            
            # Add edges
            for rel in path_rels:
                edge_key = (rel["source"], rel["target"], rel["type"])
                all_edges.add(edge_key)
        
        # Convert to visualization nodes
        viz_nodes = []
        for node_id, node_data in all_nodes.items():
            # Determine node appearance based on role
            if node_data["is_source"]:
                color = "#00ff00"  # Green for source
                size = 25.0
                group = "source"
            elif node_data["is_target"]:
                color = "#ff0000"  # Red for target
                size = 25.0
                group = "target"
            else:
                color = self.NODE_TYPE_COLORS.get(node_data["type"], self.NODE_TYPE_COLORS["default"])
                size = 15.0
                group = node_data["type"]
            
            viz_node = VisualizationNode(
                id=node_id,
                name=node_data["name"],
                label=node_data["name"],
                node_type=node_data["type"],
                size=size,
                color=color,
                group=group,
                properties={"paths": node_data["paths"]}
            )
            viz_nodes.append(viz_node)
        
        # Convert to visualization edges
        viz_edges = []
        for i, (source, target, edge_type) in enumerate(all_edges):
            style = self.EDGE_TYPE_STYLES.get(edge_type, self.EDGE_TYPE_STYLES["default"])
            
            viz_edge = VisualizationEdge(
                id=f"path_{i}_{source}_{target}",
                source=source,
                target=target,
                label=edge_type.replace("_", " ").title(),
                edge_type=edge_type,
                weight=2.0,  # Thicker for path edges
                color="#ff6600",  # Orange for path edges
                width=style["width"] * 1.5,
                properties={}
            )
            viz_edges.append(viz_edge)
        
        # Generate metadata
        metadata = {
            "source_node": source_id,
            "target_node": target_id,
            "paths_found": len(paths),
            "shortest_path_length": paths[0]["path_length"] if paths else 0,
            "total_nodes": len(viz_nodes),
            "total_edges": len(viz_edges),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "tenant_id": tenant_id
        }
        
        # Layout config for hierarchical path layout
        layout_config = {
            "algorithm": "hierarchical",
            "direction": "LR",  # Left to right
            "sort_method": "directed",
            "physics_enabled": True
        }
        
        visualization = VisualizationGraph(
            nodes=viz_nodes,
            edges=viz_edges,
            metadata=metadata,
            layout_config=layout_config
        )
        
        logger.info(f"Generated path visualization with {len(paths)} paths between "
                   f"{source_id} and {target_id}")
        
        return visualization
    
    async def get_community_visualization(self,
                                        tenant_id: str,
                                        algorithm: str = "louvain",
                                        min_community_size: int = 3) -> VisualizationGraph:
        """
        Generate visualization highlighting community structure.
        
        Args:
            tenant_id: Tenant identifier for database isolation
            algorithm: Community detection algorithm
            min_community_size: Minimum size for communities to include
            
        Returns:
            Community-based visualization
        """
        if not self.graph_db:
            await self.initialize()
        
        # Detect communities using analytics service
        communities = await self.analytics_service.detect_communities(tenant_id, algorithm)
        
        # Filter by minimum size
        large_communities = [c for c in communities if c.size >= min_community_size]
        
        if not large_communities:
            return VisualizationGraph(nodes=[], edges=[])
        
        # Generate distinct colors for communities
        community_colors = self._generate_community_colors(len(large_communities))
        community_color_map = {
            comm.community_id: community_colors[i] 
            for i, comm in enumerate(large_communities)
        }
        
        # Get nodes for visualization with community assignments
        community_query = """
        MATCH (n:Entity) 
        WHERE n.community_id IN $community_ids
        
        OPTIONAL MATCH (n)-[r:RELATES_TO]-(m:Entity)
        WHERE m.community_id IN $community_ids
        
        WITH n, collect(DISTINCT {
            id: id(r),
            type: type(r),
            source: startNode(r).id,
            target: endNode(r).id
        }) as relationships
        
        RETURN {
            id: n.id,
            name: n.name,
            type: n.type,
            community_id: n.community_id,
            properties: properties(n)
        } as node,
        relationships
        """
        
        community_ids = [c.community_id for c in large_communities]
        results = await self.graph_db.execute_query(
            tenant_id, community_query, {"community_ids": community_ids}
        )
        
        # Convert to visualization nodes
        viz_nodes = []
        all_edges = []
        
        for result in results:
            node_data = result["node"]
            community_id = node_data["community_id"]
            
            viz_node = VisualizationNode(
                id=node_data["id"],
                name=node_data["name"],
                label=node_data["name"],
                node_type=node_data["type"],
                size=15.0,
                color=community_color_map.get(community_id, "#cccccc"),
                group=f"community_{community_id}",
                properties=node_data["properties"]
            )
            viz_nodes.append(viz_node)
            
            # Collect edges
            for rel in result["relationships"]:
                if rel["id"]:  # Skip None relationships
                    all_edges.append(rel)
        
        # Convert to visualization edges (deduplicated)
        viz_edges = []
        seen_edges = set()
        
        for edge_data in all_edges:
            edge_key = (edge_data["source"], edge_data["target"], edge_data["type"])
            if edge_key not in seen_edges:
                seen_edges.add(edge_key)
                
                viz_edge = VisualizationEdge(
                    id=str(edge_data["id"]),
                    source=edge_data["source"],
                    target=edge_data["target"],
                    label=edge_data["type"].replace("_", " ").title(),
                    edge_type=edge_data["type"],
                    weight=1.0,
                    color="#666666",
                    width=1.0,
                    properties={}
                )
                viz_edges.append(viz_edge)
        
        # Generate metadata with community information
        metadata = {
            "algorithm": algorithm,
            "communities_detected": len(large_communities),
            "min_community_size": min_community_size,
            "total_nodes": len(viz_nodes),
            "total_edges": len(viz_edges),
            "community_details": [
                {
                    "id": comm.community_id,
                    "size": comm.size,
                    "color": community_color_map.get(comm.community_id),
                    "top_entities": comm.top_entities,
                    "dominant_types": comm.dominant_types
                } for comm in large_communities
            ],
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "tenant_id": tenant_id
        }
        
        # Layout config optimized for community structure
        layout_config = {
            "algorithm": "force",
            "clustering": True,
            "community_strength": 2.0,
            "physics_enabled": True,
            "stabilization_iterations": 100
        }
        
        visualization = VisualizationGraph(
            nodes=viz_nodes,
            edges=viz_edges,
            metadata=metadata,
            layout_config=layout_config
        )
        
        logger.info(f"Generated community visualization with {len(large_communities)} communities")
        
        return visualization
    
    def _generate_layout_config(self, 
                              algorithm: str, 
                              node_count: int) -> Dict[str, Any]:
        """Generate layout configuration based on algorithm and graph size."""
        base_config = {
            "algorithm": algorithm,
            "physics_enabled": True,
            "stabilization_iterations": min(100, max(10, node_count // 5))
        }
        
        if algorithm == "force":
            base_config.update({
                "node_distance": 150,
                "central_gravity": 0.01,
                "spring_length": 100,
                "spring_constant": 0.04,
                "damping": 0.09,
                "avoid_overlap": True
            })
        elif algorithm == "circular":
            base_config.update({
                "radius": max(150, node_count * 10),
                "physics_enabled": False
            })
        elif algorithm == "hierarchical":
            base_config.update({
                "direction": "UD",  # Up-Down
                "sort_method": "directed",
                "level_separation": 150,
                "node_spacing": 100
            })
        
        return base_config
    
    def _generate_community_colors(self, count: int) -> List[str]:
        """Generate distinct colors for communities."""
        if count <= 10:
            # Use predefined distinct colors
            colors = [
                "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
                "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"
            ]
            return colors[:count]
        else:
            # Generate colors using HSV space
            colors = []
            for i in range(count):
                hue = (i * 360 / count) % 360
                colors.append(f"hsl({hue}, 70%, 50%)")
            return colors

# Global visualization service instance
_visualization_service = None

async def get_graph_visualization_service() -> GraphVisualizationService:
    """Get the global graph visualization service instance."""
    global _visualization_service
    if _visualization_service is None:
        _visualization_service = GraphVisualizationService()
        await _visualization_service.initialize()
    return _visualization_service