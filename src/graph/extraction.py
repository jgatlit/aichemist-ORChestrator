"""
Entity and relationship extraction service using LLM-based NER.

This module implements sophisticated entity extraction and relationship mining
following the patterns from the research documentation for GraphRAG systems.
"""
import asyncio
import logging
import json
import hashlib
from typing import Dict, Any, List, Optional, Tuple, Set
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime, timezone
import re

from openai import AsyncOpenAI
from ..shared.config import settings
from ..shared.exceptions import PlatformException

logger = logging.getLogger(__name__)

class EntityType(Enum):
    """Entity types for knowledge graph classification."""
    PERSON = "Person"
    ORGANIZATION = "Organization"
    LOCATION = "Location"
    CONCEPT = "Concept"
    PRODUCT = "Product"
    EVENT = "Event"
    DATE = "Date"
    TECHNOLOGY = "Technology"
    TOPIC = "Topic"
    DOCUMENT = "Document"

class RelationType(Enum):
    """Relationship types between entities."""
    WORKS_FOR = "WORKS_FOR"
    LOCATED_IN = "LOCATED_IN"
    PART_OF = "PART_OF"
    RELATED_TO = "RELATED_TO"
    MENTIONS = "MENTIONS"
    CREATED_BY = "CREATED_BY"
    OCCURS_IN = "OCCURS_IN"
    USES = "USES"
    SIMILAR_TO = "SIMILAR_TO"
    COLLABORATES_WITH = "COLLABORATES_WITH"

@dataclass
class ExtractedEntity:
    """Represents an extracted entity with metadata."""
    name: str
    entity_type: EntityType
    confidence: float
    description: Optional[str] = None
    aliases: List[str] = field(default_factory=list)
    attributes: Dict[str, Any] = field(default_factory=dict)
    source_chunk_id: Optional[str] = None
    start_char: Optional[int] = None
    end_char: Optional[int] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert entity to dictionary for storage."""
        return {
            "name": self.name,
            "type": self.entity_type.value,
            "confidence": self.confidence,
            "description": self.description,
            "aliases": self.aliases,
            "attributes": self.attributes,
            "source_chunk_id": self.source_chunk_id,
            "start_char": self.start_char,
            "end_char": self.end_char,
            "id": self.generate_id()
        }
    
    def generate_id(self) -> str:
        """Generate deterministic ID for entity."""
        content = f"{self.name.lower()}:{self.entity_type.value}"
        return hashlib.md5(content.encode()).hexdigest()

@dataclass 
class ExtractedRelationship:
    """Represents an extracted relationship between entities."""
    source_entity: str
    target_entity: str
    relationship_type: RelationType
    confidence: float
    description: Optional[str] = None
    attributes: Dict[str, Any] = field(default_factory=dict)
    source_chunk_id: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert relationship to dictionary for storage."""
        return {
            "source_entity": self.source_entity,
            "target_entity": self.target_entity,
            "type": self.relationship_type.value,
            "confidence": self.confidence,
            "description": self.description,
            "attributes": self.attributes,
            "source_chunk_id": self.source_chunk_id,
            "id": self.generate_id()
        }
    
    def generate_id(self) -> str:
        """Generate deterministic ID for relationship."""
        content = f"{self.source_entity.lower()}:{self.relationship_type.value}:{self.target_entity.lower()}"
        return hashlib.md5(content.encode()).hexdigest()

@dataclass
class ExtractionResult:
    """Complete extraction result for a text chunk."""
    entities: List[ExtractedEntity]
    relationships: List[ExtractedRelationship]
    confidence_score: float
    processing_time_ms: float
    chunk_id: str
    tenant_id: str

class EntityExtractor:
    """
    LLM-based entity extraction service with confidence scoring.
    
    Implements structured prompting for entity and relationship extraction
    as recommended in the research documentation.
    """
    
    def __init__(self):
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)
        self.model = "gpt-4o-mini"  # Optimized for structured extraction
        
        # Entity extraction prompts optimized for different content types
        self.entity_prompt_template = """
Extract entities and relationships from the following text. Focus on identifying:

ENTITIES:
- People (names, roles, titles)
- Organizations (companies, institutions, groups)
- Locations (cities, countries, addresses, venues)
- Concepts (ideas, theories, methodologies)
- Products (tools, software, services)
- Events (meetings, conferences, incidents)
- Technologies (programming languages, frameworks, platforms)
- Topics (subjects, themes, domains)

RELATIONSHIPS:
- Professional relationships (works_for, collaborates_with)
- Organizational relationships (part_of, owned_by)
- Geographical relationships (located_in, based_in)
- Conceptual relationships (related_to, similar_to, uses)

TEXT TO ANALYZE:
{text}

Return your analysis in the following JSON format:
```json
{{
  "entities": [
    {{
      "name": "entity name",
      "type": "Person|Organization|Location|Concept|Product|Event|Technology|Topic",
      "confidence": 0.0-1.0,
      "description": "brief description",
      "aliases": ["alternative names"],
      "start_char": start_position,
      "end_char": end_position
    }}
  ],
  "relationships": [
    {{
      "source_entity": "source entity name",
      "target_entity": "target entity name", 
      "type": "WORKS_FOR|LOCATED_IN|PART_OF|RELATED_TO|MENTIONS|CREATED_BY|OCCURS_IN|USES|SIMILAR_TO|COLLABORATES_WITH",
      "confidence": 0.0-1.0,
      "description": "relationship description"
    }}
  ]
}}
```

Guidelines:
- Only extract entities that are clearly mentioned in the text
- Assign confidence scores based on clarity and context
- Use exact names as they appear in the text
- Create relationships only when explicitly stated or strongly implied
- Avoid duplicating entities with slight variations
"""

        self.domain_specific_prompts = {
            "technical": """
Focus on technical entities: programming languages, frameworks, APIs, databases, 
cloud services, development tools, architectural patterns, and technical concepts.
Pay special attention to version numbers, configurations, and technical relationships.
""",
            "business": """
Focus on business entities: companies, executives, financial metrics, market segments,
business strategies, partnerships, and competitive relationships.
Pay attention to roles, hierarchies, and business operations.
""",
            "academic": """
Focus on academic entities: researchers, institutions, publications, theories,
methodologies, and academic relationships. Pay attention to citations,
affiliations, and scholarly connections.
""",
            "legal": """
Focus on legal entities: laws, regulations, legal cases, courts, legal concepts,
and compliance requirements. Pay attention to jurisdictions and legal relationships.
"""
        }
    
    async def extract_entities_and_relationships(self, 
                                               text: str, 
                                               chunk_id: str,
                                               tenant_id: str,
                                               domain_hint: Optional[str] = None) -> ExtractionResult:
        """
        Extract entities and relationships from text using LLM.
        
        Args:
            text: Text to analyze
            chunk_id: Identifier for the source chunk
            tenant_id: Tenant identifier for isolation
            domain_hint: Optional domain hint for specialized extraction
            
        Returns:
            ExtractionResult with entities and relationships
        """
        start_time = asyncio.get_event_loop().time()
        
        try:
            # Prepare prompt with domain-specific guidance
            prompt = self.entity_prompt_template.format(text=text)
            if domain_hint and domain_hint in self.domain_specific_prompts:
                prompt += "\n\nDOMAIN-SPECIFIC GUIDANCE:\n" + self.domain_specific_prompts[domain_hint]
            
            # Call LLM for extraction
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system", 
                        "content": "You are an expert entity extraction system. Extract entities and relationships with high precision."
                    },
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,  # Low temperature for consistent extraction
                max_tokens=2000,
                response_format={"type": "json_object"}
            )
            
            # Parse response
            response_content = response.choices[0].message.content
            extraction_data = json.loads(response_content)
            
            # Process entities
            entities = []
            for entity_data in extraction_data.get("entities", []):
                try:
                    entity_type = EntityType(entity_data["type"])
                    entity = ExtractedEntity(
                        name=entity_data["name"],
                        entity_type=entity_type,
                        confidence=float(entity_data.get("confidence", 0.8)),
                        description=entity_data.get("description"),
                        aliases=entity_data.get("aliases", []),
                        source_chunk_id=chunk_id,
                        start_char=entity_data.get("start_char"),
                        end_char=entity_data.get("end_char")
                    )
                    entities.append(entity)
                except (ValueError, KeyError) as e:
                    logger.warning(f"Failed to parse entity {entity_data}: {e}")
            
            # Process relationships
            relationships = []
            entity_names = {entity.name for entity in entities}
            
            for rel_data in extraction_data.get("relationships", []):
                try:
                    # Validate that both entities exist
                    source = rel_data["source_entity"]
                    target = rel_data["target_entity"]
                    
                    if source in entity_names and target in entity_names:
                        rel_type = RelationType(rel_data["type"])
                        relationship = ExtractedRelationship(
                            source_entity=source,
                            target_entity=target,
                            relationship_type=rel_type,
                            confidence=float(rel_data.get("confidence", 0.7)),
                            description=rel_data.get("description"),
                            source_chunk_id=chunk_id
                        )
                        relationships.append(relationship)
                except (ValueError, KeyError) as e:
                    logger.warning(f"Failed to parse relationship {rel_data}: {e}")
            
            # Calculate processing time
            end_time = asyncio.get_event_loop().time()
            processing_time_ms = (end_time - start_time) * 1000
            
            # Calculate overall confidence score
            if entities:
                confidence_score = sum(e.confidence for e in entities) / len(entities)
                if relationships:
                    rel_confidence = sum(r.confidence for r in relationships) / len(relationships)
                    confidence_score = (confidence_score + rel_confidence) / 2
            else:
                confidence_score = 0.0
            
            result = ExtractionResult(
                entities=entities,
                relationships=relationships,
                confidence_score=confidence_score,
                processing_time_ms=processing_time_ms,
                chunk_id=chunk_id,
                tenant_id=tenant_id
            )
            
            logger.info(f"Extracted {len(entities)} entities and {len(relationships)} relationships from chunk {chunk_id}")
            return result
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM response as JSON: {e}")
            logger.error(f"Raw response: {response_content}")
            
            return ExtractionResult(
                entities=[],
                relationships=[],
                confidence_score=0.0,
                processing_time_ms=(asyncio.get_event_loop().time() - start_time) * 1000,
                chunk_id=chunk_id,
                tenant_id=tenant_id
            )
            
        except Exception as e:
            logger.error(f"Entity extraction failed for chunk {chunk_id}: {e}")
            
            return ExtractionResult(
                entities=[],
                relationships=[],
                confidence_score=0.0,
                processing_time_ms=(asyncio.get_event_loop().time() - start_time) * 1000,
                chunk_id=chunk_id,
                tenant_id=tenant_id
            )
    
    async def extract_batch(self, 
                           chunks: List[Dict[str, Any]], 
                           tenant_id: str,
                           domain_hint: Optional[str] = None,
                           max_concurrent: int = 5) -> List[ExtractionResult]:
        """
        Extract entities and relationships from multiple chunks concurrently.
        
        Args:
            chunks: List of chunk dictionaries with 'id' and 'content' keys
            tenant_id: Tenant identifier for isolation
            domain_hint: Optional domain hint for specialized extraction
            max_concurrent: Maximum concurrent extraction tasks
            
        Returns:
            List of ExtractionResult objects
        """
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def extract_single(chunk: Dict[str, Any]) -> ExtractionResult:
            async with semaphore:
                return await self.extract_entities_and_relationships(
                    text=chunk["content"],
                    chunk_id=chunk["id"],
                    tenant_id=tenant_id,
                    domain_hint=domain_hint
                )
        
        # Process chunks concurrently
        tasks = [extract_single(chunk) for chunk in chunks]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Filter out exceptions and log errors
        valid_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"Extraction failed for chunk {chunks[i]['id']}: {result}")
            else:
                valid_results.append(result)
        
        logger.info(f"Completed batch extraction: {len(valid_results)}/{len(chunks)} successful")
        return valid_results
    
    def deduplicate_entities(self, entities: List[ExtractedEntity]) -> List[ExtractedEntity]:
        """
        Deduplicate entities using fuzzy matching and confidence scoring.
        
        Args:
            entities: List of extracted entities
            
        Returns:
            Deduplicated list of entities
        """
        if not entities:
            return entities
        
        # Group entities by type for more efficient comparison
        entities_by_type = {}
        for entity in entities:
            if entity.entity_type not in entities_by_type:
                entities_by_type[entity.entity_type] = []
            entities_by_type[entity.entity_type].append(entity)
        
        deduplicated = []
        
        for entity_type, entity_list in entities_by_type.items():
            # Sort by confidence (highest first)
            entity_list.sort(key=lambda x: x.confidence, reverse=True)
            
            kept_entities = []
            for entity in entity_list:
                # Check if this entity is similar to any kept entity
                is_duplicate = False
                for kept in kept_entities:
                    if self._entities_similar(entity, kept):
                        # Merge attributes and aliases
                        kept.aliases.extend(entity.aliases)
                        kept.aliases = list(set(kept.aliases))  # Remove duplicates
                        kept.attributes.update(entity.attributes)
                        is_duplicate = True
                        break
                
                if not is_duplicate:
                    kept_entities.append(entity)
            
            deduplicated.extend(kept_entities)
        
        logger.info(f"Deduplicated {len(entities)} entities to {len(deduplicated)}")
        return deduplicated
    
    def _entities_similar(self, entity1: ExtractedEntity, entity2: ExtractedEntity) -> bool:
        """Check if two entities are similar enough to be considered duplicates."""
        # Exact name match
        if entity1.name.lower() == entity2.name.lower():
            return True
        
        # Check if one name is an alias of the other
        if entity1.name.lower() in [alias.lower() for alias in entity2.aliases]:
            return True
        if entity2.name.lower() in [alias.lower() for alias in entity1.aliases]:
            return True
        
        # Simple fuzzy matching for names (can be enhanced with edit distance)
        name1_clean = re.sub(r'[^\w\s]', '', entity1.name.lower())
        name2_clean = re.sub(r'[^\w\s]', '', entity2.name.lower())
        
        # Check for substring matches (for cases like "OpenAI" vs "OpenAI Inc.")
        if name1_clean in name2_clean or name2_clean in name1_clean:
            if abs(len(name1_clean) - len(name2_clean)) <= 10:  # Reasonable length difference
                return True
        
        return False

# Global entity extractor instance
_entity_extractor = None

def get_entity_extractor() -> EntityExtractor:
    """Get the global entity extractor instance."""
    global _entity_extractor
    if _entity_extractor is None:
        _entity_extractor = EntityExtractor()
    return _entity_extractor