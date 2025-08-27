"""
Graph construction pipeline for building knowledge graphs from extracted entities.

This module implements the hierarchical document structure and graph construction
patterns from the research documentation for optimal GraphRAG performance.
"""
import asyncio
import logging
from typing import Dict, Any, List, Optional, Set, Tuple
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json

from .database import get_graph_database
from .extraction import ExtractionResult, ExtractedEntity, ExtractedRelationship, EntityType, RelationType
from ..shared.exceptions import PlatformException

logger = logging.getLogger(__name__)

class GraphConstructionException(PlatformException):
    """Exception raised for graph construction operations."""
    pass

@dataclass
class DocumentMetadata:
    """Metadata for document being processed into the graph."""
    document_id: str
    title: str
    source_url: Optional[str]
    content_type: str
    language: str
    word_count: int
    created_at: datetime
    tenant_id: str
    project_id: Optional[str] = None
    tags: List[str] = None

@dataclass
class ChunkMetadata:
    """Metadata for document chunk being processed."""
    chunk_id: str
    document_id: str
    content: str
    chunk_index: int
    chunk_size: int
    semantic_density: str
    structural_context: Dict[str, Any]

@dataclass 
class GraphConstructionResult:
    """Result of graph construction operation."""
    nodes_created: int
    relationships_created: int
    entities_processed: int
    processing_time_ms: float
    tenant_id: str
    success: bool
    errors: List[str]

class GraphConstructor:
    """
    Constructs knowledge graphs from extracted entities and relationships.
    
    Implements the hierarchical structure: Documents -> Sections -> Chunks -> Entities
    as specified in the research for optimal GraphRAG performance.
    """
    
    def __init__(self):
        self.graph_db = None
        
    async def initialize(self):
        """Initialize graph database connection."""
        self.graph_db = await get_graph_database()
    
    async def construct_document_graph(self, 
                                     document_metadata: DocumentMetadata,
                                     chunks: List[ChunkMetadata],
                                     extractions: List[ExtractionResult]) -> GraphConstructionResult:
        """
        Construct complete knowledge graph for a document.
        
        Args:
            document_metadata: Document-level metadata
            chunks: List of chunk metadata
            extractions: List of entity/relationship extractions
            
        Returns:
            GraphConstructionResult with construction statistics
        """
        if not self.graph_db:
            await self.initialize()
        
        start_time = asyncio.get_event_loop().time()
        errors = []
        
        try:
            # Step 1: Create document node
            await self._create_document_node(document_metadata)
            
            # Step 2: Create chunk nodes and link to document
            chunk_nodes_created = await self._create_chunk_nodes(
                document_metadata.document_id, 
                chunks,
                document_metadata.tenant_id
            )
            
            # Step 3: Process all extractions to create entity and relationship nodes
            entity_stats = await self._process_extractions(
                extractions, 
                document_metadata.tenant_id
            )
            
            # Step 4: Link entities to chunks (MENTIONS relationship)
            await self._link_entities_to_chunks(extractions, document_metadata.tenant_id)
            
            # Step 5: Create entity co-occurrence relationships within chunks
            cooccurrence_count = await self._create_cooccurrence_relationships(
                extractions, 
                document_metadata.tenant_id
            )
            
            # Step 6: Update tenant statistics
            await self._update_tenant_statistics(
                document_metadata.tenant_id,
                document_count=1,
                entity_count=entity_stats['entities_created'],
                relationship_count=entity_stats['relationships_created'] + cooccurrence_count
            )
            
            processing_time_ms = (asyncio.get_event_loop().time() - start_time) * 1000
            
            result = GraphConstructionResult(
                nodes_created=1 + chunk_nodes_created + entity_stats['entities_created'],
                relationships_created=entity_stats['relationships_created'] + cooccurrence_count,
                entities_processed=sum(len(ext.entities) for ext in extractions),
                processing_time_ms=processing_time_ms,
                tenant_id=document_metadata.tenant_id,
                success=True,
                errors=errors
            )
            
            logger.info(f"Constructed graph for document {document_metadata.document_id}: "
                       f"{result.nodes_created} nodes, {result.relationships_created} relationships")
            
            return result
            
        except Exception as e:
            logger.error(f"Graph construction failed for document {document_metadata.document_id}: {e}")
            errors.append(str(e))
            
            return GraphConstructionResult(
                nodes_created=0,
                relationships_created=0,
                entities_processed=0,
                processing_time_ms=(asyncio.get_event_loop().time() - start_time) * 1000,
                tenant_id=document_metadata.tenant_id,
                success=False,
                errors=errors
            )
    
    async def _create_document_node(self, doc_metadata: DocumentMetadata):
        """Create document node in the knowledge graph."""
        query = """
        MATCH (tenant:Tenant {id: $tenant_id})
        MERGE (doc:Document {id: $document_id})
        ON CREATE SET 
            doc.title = $title,
            doc.source_url = $source_url,
            doc.content_type = $content_type,
            doc.language = $language,
            doc.word_count = $word_count,
            doc.created_at = $created_at,
            doc.project_id = $project_id,
            doc.tags = $tags
        ON MATCH SET
            doc.updated_at = datetime(),
            doc.word_count = $word_count
        MERGE (tenant)-[:OWNS]->(doc)
        RETURN doc
        """
        
        parameters = {
            "tenant_id": doc_metadata.tenant_id,
            "document_id": doc_metadata.document_id,
            "title": doc_metadata.title,
            "source_url": doc_metadata.source_url,
            "content_type": doc_metadata.content_type,
            "language": doc_metadata.language,
            "word_count": doc_metadata.word_count,
            "created_at": doc_metadata.created_at.isoformat(),
            "project_id": doc_metadata.project_id,
            "tags": doc_metadata.tags or []
        }
        
        await self.graph_db.execute_write_query(
            doc_metadata.tenant_id, 
            query, 
            parameters
        )
    
    async def _create_chunk_nodes(self, 
                                 document_id: str, 
                                 chunks: List[ChunkMetadata],
                                 tenant_id: str) -> int:
        """Create chunk nodes and link them to the document."""
        if not chunks:
            return 0
        
        # Batch create chunk nodes for efficiency
        chunk_creation_query = """
        MATCH (doc:Document {id: $document_id})
        UNWIND $chunks as chunk_data
        MERGE (chunk:Chunk {id: chunk_data.chunk_id})
        ON CREATE SET
            chunk.content = chunk_data.content,
            chunk.chunk_index = chunk_data.chunk_index,
            chunk.chunk_size = chunk_data.chunk_size,
            chunk.semantic_density = chunk_data.semantic_density,
            chunk.structural_context = chunk_data.structural_context,
            chunk.content_hash = chunk_data.content_hash,
            chunk.created_at = datetime()
        MERGE (doc)-[:CONTAINS]->(chunk)
        RETURN count(chunk) as chunks_created
        """
        
        chunk_params = []
        for chunk in chunks:
            content_hash = hashlib.md5(chunk.content.encode()).hexdigest()
            chunk_params.append({
                "chunk_id": chunk.chunk_id,
                "content": chunk.content,
                "chunk_index": chunk.chunk_index,
                "chunk_size": chunk.chunk_size,
                "semantic_density": chunk.semantic_density,
                "structural_context": json.dumps(chunk.structural_context),
                "content_hash": content_hash
            })
        
        results = await self.graph_db.execute_query(
            tenant_id,
            chunk_creation_query,
            {"document_id": document_id, "chunks": chunk_params}
        )
        
        return results[0]["chunks_created"] if results else 0
    
    async def _process_extractions(self, 
                                  extractions: List[ExtractionResult],
                                  tenant_id: str) -> Dict[str, int]:
        """Process entity and relationship extractions to create graph nodes."""
        
        # Collect all unique entities across extractions
        all_entities = []
        all_relationships = []
        
        for extraction in extractions:
            all_entities.extend(extraction.entities)
            all_relationships.extend(extraction.relationships)
        
        # Create entity nodes
        entities_created = await self._create_entity_nodes(all_entities, tenant_id)
        
        # Create relationship edges
        relationships_created = await self._create_relationship_edges(all_relationships, tenant_id)
        
        return {
            "entities_created": entities_created,
            "relationships_created": relationships_created
        }
    
    async def _create_entity_nodes(self, entities: List[ExtractedEntity], tenant_id: str) -> int:
        """Create entity nodes with deduplication."""
        if not entities:
            return 0
        
        # Prepare entity data for batch creation
        entity_params = []
        seen_entities = set()
        
        for entity in entities:
            entity_key = (entity.name.lower(), entity.entity_type.value)
            if entity_key not in seen_entities:
                seen_entities.add(entity_key)
                entity_params.append({
                    "id": entity.generate_id(),
                    "name": entity.name,
                    "type": entity.entity_type.value,
                    "confidence": entity.confidence,
                    "description": entity.description or "",
                    "aliases": entity.aliases,
                    "attributes": json.dumps(entity.attributes)
                })
        
        if not entity_params:
            return 0
        
        # Batch create entity nodes
        entity_creation_query = """
        UNWIND $entities as entity_data
        MERGE (entity:Entity {id: entity_data.id})
        ON CREATE SET
            entity.name = entity_data.name,
            entity.type = entity_data.type,
            entity.confidence = entity_data.confidence,
            entity.description = entity_data.description,
            entity.aliases = entity_data.aliases,
            entity.attributes = entity_data.attributes,
            entity.created_at = datetime(),
            entity.mention_count = 1
        ON MATCH SET
            entity.mention_count = entity.mention_count + 1,
            entity.last_mentioned = datetime(),
            entity.confidence = CASE 
                WHEN entity_data.confidence > entity.confidence 
                THEN entity_data.confidence 
                ELSE entity.confidence 
            END
        
        // Add type-specific label
        WITH entity, entity_data
        CALL apoc.create.addLabels(entity, [entity_data.type]) YIELD node
        RETURN count(node) as entities_created
        """
        
        results = await self.graph_db.execute_query(
            tenant_id,
            entity_creation_query,
            {"entities": entity_params}
        )
        
        return results[0]["entities_created"] if results else 0
    
    async def _create_relationship_edges(self, relationships: List[ExtractedRelationship], tenant_id: str) -> int:
        """Create relationship edges between entities."""
        if not relationships:
            return 0
        
        relationships_created = 0
        
        # Group relationships by type for more efficient batch processing
        relationships_by_type = {}
        for rel in relationships:
            rel_type = rel.relationship_type.value
            if rel_type not in relationships_by_type:
                relationships_by_type[rel_type] = []
            relationships_by_type[rel_type].append(rel)
        
        # Process each relationship type separately
        for rel_type, rel_list in relationships_by_type.items():
            rel_params = []
            seen_relationships = set()
            
            for rel in rel_list:
                # Create deterministic key for deduplication
                rel_key = (
                    rel.source_entity.lower(),
                    rel_type, 
                    rel.target_entity.lower()
                )
                
                if rel_key not in seen_relationships:
                    seen_relationships.add(rel_key)
                    rel_params.append({
                        "source_name": rel.source_entity,
                        "target_name": rel.target_entity,
                        "confidence": rel.confidence,
                        "description": rel.description or "",
                        "attributes": json.dumps(rel.attributes),
                        "source_chunk_id": rel.source_chunk_id
                    })
            
            if not rel_params:
                continue
            
            # Create relationships of this type
            relationship_query = f"""
            UNWIND $relationships as rel_data
            MATCH (source:Entity) WHERE toLower(source.name) = toLower(rel_data.source_name)
            MATCH (target:Entity) WHERE toLower(target.name) = toLower(rel_data.target_name)
            MERGE (source)-[r:{rel_type}]->(target)
            ON CREATE SET
                r.confidence = rel_data.confidence,
                r.description = rel_data.description,
                r.attributes = rel_data.attributes,
                r.source_chunk_id = rel_data.source_chunk_id,
                r.created_at = datetime(),
                r.strength = 1
            ON MATCH SET
                r.strength = r.strength + 1,
                r.last_updated = datetime(),
                r.confidence = CASE 
                    WHEN rel_data.confidence > r.confidence 
                    THEN rel_data.confidence 
                    ELSE r.confidence 
                END
            RETURN count(r) as relationships_created
            """
            
            results = await self.graph_db.execute_query(
                tenant_id,
                relationship_query,
                {"relationships": rel_params}
            )
            
            if results:
                relationships_created += results[0]["relationships_created"]
        
        return relationships_created
    
    async def _link_entities_to_chunks(self, extractions: List[ExtractionResult], tenant_id: str):
        """Create MENTIONS relationships between chunks and entities."""
        if not extractions:
            return
        
        mention_params = []
        for extraction in extractions:
            for entity in extraction.entities:
                mention_params.append({
                    "chunk_id": extraction.chunk_id,
                    "entity_name": entity.name,
                    "confidence": entity.confidence,
                    "start_char": entity.start_char,
                    "end_char": entity.end_char
                })
        
        if not mention_params:
            return
        
        mention_query = """
        UNWIND $mentions as mention
        MATCH (chunk:Chunk {id: mention.chunk_id})
        MATCH (entity:Entity) WHERE toLower(entity.name) = toLower(mention.entity_name)
        MERGE (chunk)-[m:MENTIONS]->(entity)
        ON CREATE SET
            m.confidence = mention.confidence,
            m.start_char = mention.start_char,
            m.end_char = mention.end_char,
            m.created_at = datetime()
        RETURN count(m) as mentions_created
        """
        
        await self.graph_db.execute_query(
            tenant_id,
            mention_query,
            {"mentions": mention_params}
        )
    
    async def _create_cooccurrence_relationships(self, 
                                               extractions: List[ExtractionResult], 
                                               tenant_id: str) -> int:
        """Create CO_OCCURS relationships between entities mentioned in the same chunk."""
        if not extractions:
            return 0
        
        cooccurrence_count = 0
        
        for extraction in extractions:
            entities = extraction.entities
            if len(entities) < 2:
                continue
            
            # Create co-occurrence relationships for all entity pairs in this chunk
            cooccurrence_params = []
            for i, entity1 in enumerate(entities):
                for entity2 in entities[i+1:]:
                    cooccurrence_params.append({
                        "entity1_name": entity1.name,
                        "entity2_name": entity2.name,
                        "chunk_id": extraction.chunk_id,
                        "confidence": min(entity1.confidence, entity2.confidence)
                    })
            
            if cooccurrence_params:
                cooccurrence_query = """
                UNWIND $cooccurrences as cooc
                MATCH (e1:Entity) WHERE toLower(e1.name) = toLower(cooc.entity1_name)
                MATCH (e2:Entity) WHERE toLower(e2.name) = toLower(cooc.entity2_name)
                MERGE (e1)-[r:CO_OCCURS]-(e2)
                ON CREATE SET
                    r.frequency = 1,
                    r.confidence = cooc.confidence,
                    r.chunks = [cooc.chunk_id],
                    r.created_at = datetime()
                ON MATCH SET
                    r.frequency = r.frequency + 1,
                    r.chunks = CASE 
                        WHEN cooc.chunk_id IN r.chunks 
                        THEN r.chunks 
                        ELSE r.chunks + [cooc.chunk_id] 
                    END,
                    r.confidence = CASE 
                        WHEN cooc.confidence > r.confidence 
                        THEN cooc.confidence 
                        ELSE r.confidence 
                    END
                RETURN count(r) as cooccurrences_created
                """
                
                results = await self.graph_db.execute_query(
                    tenant_id,
                    cooccurrence_query,
                    {"cooccurrences": cooccurrence_params}
                )
                
                if results:
                    cooccurrence_count += results[0]["cooccurrences_created"]
        
        return cooccurrence_count
    
    async def _update_tenant_statistics(self, 
                                       tenant_id: str,
                                       document_count: int = 0,
                                       entity_count: int = 0,
                                       relationship_count: int = 0):
        """Update tenant statistics with new counts."""
        stats_query = """
        MATCH (tenant:Tenant {id: $tenant_id})
        SET 
            tenant.document_count = tenant.document_count + $document_count,
            tenant.entity_count = tenant.entity_count + $entity_count,
            tenant.relationship_count = tenant.relationship_count + $relationship_count,
            tenant.last_updated = datetime()
        RETURN tenant
        """
        
        await self.graph_db.execute_write_query(
            tenant_id,
            stats_query,
            {
                "tenant_id": tenant_id,
                "document_count": document_count,
                "entity_count": entity_count,
                "relationship_count": relationship_count
            }
        )
    
    async def delete_document_graph(self, document_id: str, tenant_id: str) -> bool:
        """
        Delete document and all associated nodes from the knowledge graph.
        
        Args:
            document_id: Document identifier to delete
            tenant_id: Tenant identifier for isolation
            
        Returns:
            True if deletion was successful
        """
        try:
            # Delete document and cascading relationships
            deletion_query = """
            MATCH (doc:Document {id: $document_id})
            OPTIONAL MATCH (doc)-[:CONTAINS]->(chunk:Chunk)
            OPTIONAL MATCH (chunk)-[:MENTIONS]->(entity:Entity)
            
            // Delete chunk mentions
            DETACH DELETE chunk
            
            // Clean up orphaned entities (entities only mentioned by this document)
            WITH doc, collect(entity) as mentioned_entities
            UNWIND mentioned_entities as entity
            OPTIONAL MATCH (entity)<-[:MENTIONS]-(other_chunk:Chunk)
            WHERE NOT (doc)-[:CONTAINS]->(other_chunk)
            WITH entity, count(other_chunk) as other_mentions
            WHERE other_mentions = 0
            DETACH DELETE entity
            
            // Delete the document
            WITH doc
            DETACH DELETE doc
            
            RETURN true as deleted
            """
            
            results = await self.graph_db.execute_query(
                tenant_id,
                deletion_query,
                {"document_id": document_id}
            )
            
            logger.info(f"Deleted document {document_id} from knowledge graph")
            return True
            
        except Exception as e:
            logger.error(f"Failed to delete document {document_id} from graph: {e}")
            return False

# Global graph constructor instance
_graph_constructor = None

async def get_graph_constructor() -> GraphConstructor:
    """Get the global graph constructor instance."""
    global _graph_constructor
    if _graph_constructor is None:
        _graph_constructor = GraphConstructor()
        await _graph_constructor.initialize()
    return _graph_constructor