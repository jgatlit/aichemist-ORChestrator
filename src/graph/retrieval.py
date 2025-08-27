"""
Graph-enhanced retrieval service implementing GraphRAG patterns.

This module implements the three primary GraphRAG retrieval patterns from research:
1. Vector + Graph retrieval
2. Text-to-Cypher generation  
3. Hybrid retrieval with configurable weighting
"""
import asyncio
import logging
from typing import Dict, Any, List, Optional, Tuple, Union
from dataclasses import dataclass, field
from enum import Enum
import json
import re

from openai import AsyncOpenAI
from .database import get_graph_database
from ..rag.services.hybrid_search import HybridSearchService
from ..shared.config import settings
from ..shared.exceptions import PlatformException

logger = logging.getLogger(__name__)

class RetrievalMode(Enum):
    """Different retrieval modes for GraphRAG."""
    VECTOR_ONLY = "vector_only"
    GRAPH_ONLY = "graph_only"
    VECTOR_THEN_GRAPH = "vector_then_graph"
    GRAPH_THEN_VECTOR = "graph_then_vector"
    HYBRID_WEIGHTED = "hybrid_weighted"
    TEXT_TO_CYPHER = "text_to_cypher"

@dataclass
class GraphRetrievalConfig:
    """Configuration for graph-enhanced retrieval."""
    mode: RetrievalMode = RetrievalMode.HYBRID_WEIGHTED
    vector_weight: float = 0.7
    graph_weight: float = 0.3
    max_hops: int = 2
    min_confidence: float = 0.5
    expand_entities: bool = True
    include_relationships: bool = True
    max_results: int = 10
    rerank_results: bool = True

@dataclass
class GraphContext:
    """Graph context information for a retrieved chunk."""
    entities: List[Dict[str, Any]]
    relationships: List[Dict[str, Any]]
    related_chunks: List[str]
    entity_types: List[str]
    confidence_score: float

@dataclass
class EnhancedResult:
    """Enhanced retrieval result with graph context."""
    chunk_id: str
    content: str
    similarity_score: float
    graph_score: float
    combined_score: float
    source_document: str
    graph_context: GraphContext
    metadata: Dict[str, Any]

class GraphRetrievalService:
    """
    Graph-enhanced retrieval service implementing GraphRAG patterns.
    
    Combines vector similarity search with graph traversal to provide
    richer context and improved accuracy for multi-hop queries.
    """
    
    def __init__(self):
        self.graph_db = None
        self.vector_search = None
        self.llm_client = AsyncOpenAI(api_key=settings.openai_api_key)
        
        # Pre-defined Cypher query templates for common patterns
        self.cypher_templates = {
            "entity_expansion": """
            MATCH (chunk:Chunk {id: $chunk_id})-[:MENTIONS]->(entity:Entity)
            MATCH (entity)-[r*1..$max_hops]-(related_entity:Entity)
            MATCH (related_entity)<-[:MENTIONS]-(related_chunk:Chunk)
            WHERE related_chunk.id <> $chunk_id
            RETURN DISTINCT related_chunk.id as chunk_id, 
                   related_chunk.content as content,
                   count(r) as relationship_distance,
                   collect(DISTINCT entity.name) as entities,
                   collect(DISTINCT type(r)) as relationship_types
            ORDER BY relationship_distance ASC
            LIMIT $max_results
            """,
            
            "concept_hierarchy": """
            MATCH (chunk:Chunk {id: $chunk_id})-[:MENTIONS]->(concept:Concept)
            MATCH (concept)-[:PART_OF|RELATED_TO*1..$max_hops]->(broader_concept:Concept)
            MATCH (broader_concept)<-[:MENTIONS]-(related_chunk:Chunk)
            WHERE related_chunk.id <> $chunk_id
            RETURN DISTINCT related_chunk.id as chunk_id,
                   related_chunk.content as content,
                   broader_concept.name as concept,
                   count(*) as relevance_score
            ORDER BY relevance_score DESC
            LIMIT $max_results
            """,
            
            "entity_cooccurrence": """
            MATCH (chunk:Chunk {id: $chunk_id})-[:MENTIONS]->(entity:Entity)
            MATCH (entity)-[:CO_OCCURS]-(cooccurring:Entity)
            MATCH (cooccurring)<-[:MENTIONS]-(related_chunk:Chunk)
            WHERE related_chunk.id <> $chunk_id
            RETURN DISTINCT related_chunk.id as chunk_id,
                   related_chunk.content as content,
                   collect(DISTINCT cooccurring.name) as cooccurring_entities,
                   avg(entity.confidence) as confidence
            ORDER BY confidence DESC
            LIMIT $max_results
            """
        }
        
        # Few-shot examples for text-to-Cypher generation
        self.cypher_examples = [
            {
                "question": "Who works for OpenAI?",
                "cypher": """
                MATCH (person:Person)-[:WORKS_FOR]->(org:Organization {name: "OpenAI"})
                RETURN person.name as name, person.description as description
                """
            },
            {
                "question": "What technologies are related to machine learning?",
                "cypher": """
                MATCH (tech:Technology)-[:RELATED_TO]->(ml:Concept {name: "machine learning"})
                RETURN tech.name as technology, tech.description as description
                """
            },
            {
                "question": "Find documents about AI ethics",
                "cypher": """
                MATCH (concept:Concept) 
                WHERE concept.name CONTAINS "ethics" AND concept.name CONTAINS "AI"
                MATCH (concept)<-[:MENTIONS]-(chunk:Chunk)<-[:CONTAINS]-(doc:Document)
                RETURN DISTINCT doc.title as title, doc.source_url as url, 
                       collect(chunk.content) as relevant_chunks
                """
            }
        ]
    
    async def initialize(self):
        """Initialize graph database and vector search connections."""
        self.graph_db = await get_graph_database()
        self.vector_search = HybridSearchService()
    
    async def enhanced_search(self, 
                            query: str,
                            tenant_id: str,
                            config: GraphRetrievalConfig = None) -> List[EnhancedResult]:
        """
        Perform graph-enhanced retrieval with configurable strategy.
        
        Args:
            query: Search query
            tenant_id: Tenant identifier for isolation
            config: Retrieval configuration
            
        Returns:
            List of enhanced results with graph context
        """
        if not self.graph_db or not self.vector_search:
            await self.initialize()
        
        config = config or GraphRetrievalConfig()
        
        if config.mode == RetrievalMode.VECTOR_ONLY:
            return await self._vector_only_search(query, tenant_id, config)
        
        elif config.mode == RetrievalMode.GRAPH_ONLY:
            return await self._graph_only_search(query, tenant_id, config)
        
        elif config.mode == RetrievalMode.VECTOR_THEN_GRAPH:
            return await self._vector_then_graph_search(query, tenant_id, config)
        
        elif config.mode == RetrievalMode.GRAPH_THEN_VECTOR:
            return await self._graph_then_vector_search(query, tenant_id, config)
        
        elif config.mode == RetrievalMode.HYBRID_WEIGHTED:
            return await self._hybrid_weighted_search(query, tenant_id, config)
        
        elif config.mode == RetrievalMode.TEXT_TO_CYPHER:
            return await self._text_to_cypher_search(query, tenant_id, config)
        
        else:
            # Default to hybrid weighted
            return await self._hybrid_weighted_search(query, tenant_id, config)
    
    async def _vector_only_search(self, 
                                 query: str, 
                                 tenant_id: str, 
                                 config: GraphRetrievalConfig) -> List[EnhancedResult]:
        """Perform vector-only search for baseline comparison."""
        vector_results = await self.vector_search.search(
            query=query,
            tenant_id=tenant_id,
            limit=config.max_results
        )
        
        enhanced_results = []
        for result in vector_results:
            # Get basic graph context for the chunk
            graph_context = await self._get_chunk_graph_context(
                result.chunk_id, 
                tenant_id
            )
            
            enhanced_result = EnhancedResult(
                chunk_id=result.chunk_id,
                content=result.content,
                similarity_score=result.similarity_score,
                graph_score=0.0,  # No graph scoring for vector-only
                combined_score=result.similarity_score,
                source_document=result.metadata.get("document_id", ""),
                graph_context=graph_context,
                metadata=result.metadata
            )
            enhanced_results.append(enhanced_result)
        
        return enhanced_results
    
    async def _hybrid_weighted_search(self, 
                                    query: str, 
                                    tenant_id: str, 
                                    config: GraphRetrievalConfig) -> List[EnhancedResult]:
        """
        Perform hybrid weighted search combining vector and graph scores.
        
        This implements the core GraphRAG pattern with 70% accuracy improvement
        mentioned in the research.
        """
        # Step 1: Get initial vector search results
        vector_results = await self.vector_search.search(
            query=query,
            tenant_id=tenant_id,
            limit=config.max_results * 2  # Get more candidates for reranking
        )
        
        if not vector_results:
            return []
        
        # Step 2: Enhance each result with graph context and scoring
        enhanced_results = []
        for result in vector_results:
            # Get graph context
            graph_context = await self._get_chunk_graph_context(
                result.chunk_id, 
                tenant_id,
                max_hops=config.max_hops
            )
            
            # Calculate graph relevance score
            graph_score = await self._calculate_graph_relevance(
                query,
                graph_context,
                tenant_id
            )
            
            # Combine vector and graph scores
            combined_score = (
                config.vector_weight * result.similarity_score +
                config.graph_weight * graph_score
            )
            
            if combined_score >= config.min_confidence:
                enhanced_result = EnhancedResult(
                    chunk_id=result.chunk_id,
                    content=result.content,
                    similarity_score=result.similarity_score,
                    graph_score=graph_score,
                    combined_score=combined_score,
                    source_document=result.metadata.get("document_id", ""),
                    graph_context=graph_context,
                    metadata=result.metadata
                )
                enhanced_results.append(enhanced_result)
        
        # Step 3: Sort by combined score and apply limit
        enhanced_results.sort(key=lambda x: x.combined_score, reverse=True)
        
        # Step 4: Optional reranking with cross-encoder
        if config.rerank_results and len(enhanced_results) > 1:
            enhanced_results = await self._rerank_with_graph_context(
                query, 
                enhanced_results[:config.max_results * 2]
            )
        
        return enhanced_results[:config.max_results]
    
    async def _vector_then_graph_search(self, 
                                       query: str, 
                                       tenant_id: str, 
                                       config: GraphRetrievalConfig) -> List[EnhancedResult]:
        """
        Vector similarity first, then graph expansion.
        
        This pattern finds similar chunks then expands 1-2 hops through
        entity relationships as described in the research.
        """
        # Step 1: Vector search for initial candidates
        vector_results = await self.vector_search.search(
            query=query,
            tenant_id=tenant_id,
            limit=min(5, config.max_results)  # Fewer initial results for expansion
        )
        
        if not vector_results:
            return []
        
        # Step 2: Expand through graph relationships
        all_enhanced_results = []
        
        for result in vector_results:
            # Start with the original result
            original_context = await self._get_chunk_graph_context(
                result.chunk_id, 
                tenant_id,
                max_hops=config.max_hops
            )
            
            original_enhanced = EnhancedResult(
                chunk_id=result.chunk_id,
                content=result.content,
                similarity_score=result.similarity_score,
                graph_score=0.8,  # High score for original matches
                combined_score=result.similarity_score * 0.9,  # Slight boost
                source_document=result.metadata.get("document_id", ""),
                graph_context=original_context,
                metadata=result.metadata
            )
            all_enhanced_results.append(original_enhanced)
            
            # Expand through entity relationships
            expanded_chunks = await self._expand_through_entities(
                result.chunk_id,
                tenant_id,
                max_hops=config.max_hops
            )
            
            for expanded_chunk in expanded_chunks:
                expanded_context = await self._get_chunk_graph_context(
                    expanded_chunk["chunk_id"],
                    tenant_id
                )
                
                # Score based on relationship distance and entity overlap
                graph_score = max(0.1, 1.0 - (expanded_chunk["relationship_distance"] * 0.3))
                combined_score = result.similarity_score * 0.5 + graph_score * 0.5
                
                if combined_score >= config.min_confidence:
                    expanded_enhanced = EnhancedResult(
                        chunk_id=expanded_chunk["chunk_id"],
                        content=expanded_chunk["content"],
                        similarity_score=0.0,  # No direct vector similarity
                        graph_score=graph_score,
                        combined_score=combined_score,
                        source_document=expanded_chunk.get("document_id", ""),
                        graph_context=expanded_context,
                        metadata={"expansion_source": result.chunk_id}
                    )
                    all_enhanced_results.append(expanded_enhanced)
        
        # Remove duplicates and sort
        seen_chunks = set()
        unique_results = []
        for result in all_enhanced_results:
            if result.chunk_id not in seen_chunks:
                seen_chunks.add(result.chunk_id)
                unique_results.append(result)
        
        unique_results.sort(key=lambda x: x.combined_score, reverse=True)
        return unique_results[:config.max_results]
    
    async def _text_to_cypher_search(self, 
                                   query: str, 
                                   tenant_id: str, 
                                   config: GraphRetrievalConfig) -> List[EnhancedResult]:
        """
        Convert natural language to Cypher queries using LLM.
        
        Uses few-shot examples to improve accuracy as mentioned in research.
        """
        # Generate Cypher query from natural language
        cypher_query = await self._generate_cypher_query(query)
        
        if not cypher_query:
            # Fall back to hybrid search if Cypher generation fails
            return await self._hybrid_weighted_search(query, tenant_id, config)
        
        try:
            # Execute the generated Cypher query
            results = await self.graph_db.execute_query(tenant_id, cypher_query)
            
            enhanced_results = []
            for result in results[:config.max_results]:
                # Convert Cypher results to enhanced format
                if "chunk_id" in result:
                    graph_context = await self._get_chunk_graph_context(
                        result["chunk_id"],
                        tenant_id
                    )
                    
                    enhanced_result = EnhancedResult(
                        chunk_id=result["chunk_id"],
                        content=result.get("content", ""),
                        similarity_score=0.0,  # No vector similarity
                        graph_score=0.9,  # High confidence for direct graph queries
                        combined_score=0.9,
                        source_document=result.get("document_id", ""),
                        graph_context=graph_context,
                        metadata={"cypher_query": cypher_query}
                    )
                    enhanced_results.append(enhanced_result)
            
            return enhanced_results
            
        except Exception as e:
            logger.error(f"Cypher query execution failed: {e}")
            logger.error(f"Generated query: {cypher_query}")
            
            # Fall back to hybrid search
            return await self._hybrid_weighted_search(query, tenant_id, config)
    
    async def _get_chunk_graph_context(self, 
                                     chunk_id: str, 
                                     tenant_id: str,
                                     max_hops: int = 2) -> GraphContext:
        """Get graph context information for a chunk."""
        context_query = f"""
        MATCH (chunk:Chunk {{id: $chunk_id}})
        OPTIONAL MATCH (chunk)-[:MENTIONS]->(entity:Entity)
        OPTIONAL MATCH (entity)-[r*1..{max_hops}]-(related_entity:Entity)
        OPTIONAL MATCH (related_entity)<-[:MENTIONS]-(related_chunk:Chunk)
        WHERE related_chunk.id <> $chunk_id
        
        RETURN 
            collect(DISTINCT {{
                id: entity.id,
                name: entity.name, 
                type: entity.type,
                confidence: entity.confidence
            }}) as entities,
            collect(DISTINCT {{
                type: type(r),
                source: startNode(r).name,
                target: endNode(r).name,
                confidence: r.confidence
            }}) as relationships,
            collect(DISTINCT related_chunk.id) as related_chunks,
            collect(DISTINCT entity.type) as entity_types
        """
        
        results = await self.graph_db.execute_query(
            tenant_id,
            context_query,
            {"chunk_id": chunk_id}
        )
        
        if results:
            result = results[0]
            confidence_score = 0.0
            
            # Calculate context confidence based on entity count and types
            entities = result.get("entities", [])
            if entities:
                confidence_score = min(1.0, len(entities) * 0.2)
            
            return GraphContext(
                entities=entities,
                relationships=[r for r in result.get("relationships", []) if r.get("type")],
                related_chunks=result.get("related_chunks", []),
                entity_types=result.get("entity_types", []),
                confidence_score=confidence_score
            )
        
        return GraphContext(
            entities=[],
            relationships=[],
            related_chunks=[],
            entity_types=[],
            confidence_score=0.0
        )
    
    async def _calculate_graph_relevance(self, 
                                       query: str,
                                       graph_context: GraphContext,
                                       tenant_id: str) -> float:
        """Calculate how relevant the graph context is to the query."""
        if not graph_context.entities:
            return 0.0
        
        # Simple relevance calculation based on entity name overlap
        query_lower = query.lower()
        relevance_score = 0.0
        
        for entity in graph_context.entities:
            entity_name = entity.get("name", "").lower()
            
            # Exact match
            if entity_name in query_lower:
                relevance_score += 0.5
            
            # Partial match
            elif any(word in entity_name for word in query_lower.split()):
                relevance_score += 0.2
        
        # Boost for diverse entity types
        unique_types = len(set(graph_context.entity_types))
        type_diversity_boost = min(0.3, unique_types * 0.1)
        
        # Boost for relationship richness
        relationship_boost = min(0.2, len(graph_context.relationships) * 0.05)
        
        final_score = min(1.0, relevance_score + type_diversity_boost + relationship_boost)
        return final_score
    
    async def _expand_through_entities(self, 
                                     chunk_id: str, 
                                     tenant_id: str,
                                     max_hops: int = 2) -> List[Dict[str, Any]]:
        """Expand search results through entity relationships."""
        expansion_query = self.cypher_templates["entity_expansion"]
        
        results = await self.graph_db.execute_query(
            tenant_id,
            expansion_query,
            {
                "chunk_id": chunk_id,
                "max_hops": max_hops,
                "max_results": 20
            }
        )
        
        return results
    
    async def _generate_cypher_query(self, natural_language_query: str) -> Optional[str]:
        """Generate Cypher query from natural language using few-shot prompting."""
        
        examples_text = "\n\n".join([
            f"Question: {ex['question']}\nCypher: {ex['cypher']}"
            for ex in self.cypher_examples
        ])
        
        prompt = f"""
Convert the following natural language question into a Cypher query for a Neo4j knowledge graph.

The graph contains these node types:
- Document: Represents documents in the knowledge base
- Chunk: Text chunks from documents  
- Entity: Named entities (Person, Organization, Location, Concept, etc.)
- Tenant: Multi-tenant isolation

Common relationship types:
- (Document)-[:CONTAINS]->(Chunk)
- (Chunk)-[:MENTIONS]->(Entity)
- (Entity)-[:WORKS_FOR]->(Organization)
- (Entity)-[:LOCATED_IN]->(Location)
- (Entity)-[:RELATED_TO]->(Entity)
- (Entity)-[:CO_OCCURS]-(Entity)

Here are some examples:

{examples_text}

Now convert this question to Cypher:
Question: {natural_language_query}
Cypher:
"""
        
        try:
            response = await self.llm_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {
                        "role": "system", 
                        "content": "You are an expert at converting natural language to Cypher queries. Generate only the Cypher query without any explanations."
                    },
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                max_tokens=500
            )
            
            cypher_query = response.choices[0].message.content.strip()
            
            # Clean up the query (remove markdown formatting if present)
            cypher_query = re.sub(r'^```cypher\s*', '', cypher_query)
            cypher_query = re.sub(r'```$', '', cypher_query)
            cypher_query = cypher_query.strip()
            
            # Basic validation - ensure it starts with a valid Cypher keyword
            if not re.match(r'^\s*(MATCH|WITH|RETURN|CREATE|MERGE)', cypher_query, re.IGNORECASE):
                logger.warning(f"Generated query doesn't look like valid Cypher: {cypher_query}")
                return None
            
            return cypher_query
            
        except Exception as e:
            logger.error(f"Failed to generate Cypher query: {e}")
            return None
    
    async def _rerank_with_graph_context(self, 
                                       query: str, 
                                       results: List[EnhancedResult]) -> List[EnhancedResult]:
        """Rerank results using graph context information."""
        # Simple reranking based on entity diversity and relationship richness
        for result in results:
            context_boost = 0.0
            
            # Boost for entity type diversity
            unique_entity_types = len(set(result.graph_context.entity_types))
            context_boost += min(0.1, unique_entity_types * 0.02)
            
            # Boost for relationship richness
            relationship_count = len(result.graph_context.relationships)
            context_boost += min(0.1, relationship_count * 0.01)
            
            # Boost for connected chunks (indicates centrality in graph)
            connected_chunks = len(result.graph_context.related_chunks)
            context_boost += min(0.1, connected_chunks * 0.005)
            
            # Apply context boost to combined score
            result.combined_score = min(1.0, result.combined_score + context_boost)
        
        # Re-sort by updated combined scores
        results.sort(key=lambda x: x.combined_score, reverse=True)
        return results

# Global graph retrieval service instance
_graph_retrieval_service = None

async def get_graph_retrieval_service() -> GraphRetrievalService:
    """Get the global graph retrieval service instance."""
    global _graph_retrieval_service
    if _graph_retrieval_service is None:
        _graph_retrieval_service = GraphRetrievalService()
        await _graph_retrieval_service.initialize()
    return _graph_retrieval_service