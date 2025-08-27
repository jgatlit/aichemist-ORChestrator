# Extended Implementation: PGvector RAG & Neo4j Knowledge Graph for Client Applications

## Executive Summary

This extension provides comprehensive implementation patterns for PGvector-based RAG systems and Neo4j knowledge graphs optimized for multi-tenant client applications. The architecture supports diverse content types (websites, PDFs, transcripts, social posts) with intelligent chunking strategies, optimized embeddings storage, and graph-based knowledge representation for enhanced retrieval and reasoning capabilities.

## Part 1: PGvector Advanced RAG Implementation

### 1.1 Multi-Modal Content Processing Pipeline

Implement a sophisticated content ingestion system that handles various document types with appropriate processing strategies:

```python
from enum import Enum
from typing import List, Dict, Any, Optional
import hashlib
from datetime import datetime
from dataclasses import dataclass

class ContentType(Enum):
    WEBSITE = "website"
    PDF = "pdf"
    TRANSCRIPT = "transcript"
    SOCIAL_POST = "social"
    LONG_DOCUMENT = "long_doc"
    STRUCTURED_DATA = "structured"

@dataclass
class ContentMetadata:
    source_url: Optional[str]
    content_type: ContentType
    language: str
    word_count: int
    extraction_date: datetime
    client_id: str
    project_id: str
    tags: List[str]
    processing_config: Dict[str, Any]

class AdaptiveContentProcessor:
    """
    Processes different content types with optimal strategies
    for embedding and storage in PGvector.
    """
    
    def __init__(self, connection_string: str):
        self.connection_string = connection_string
        self.chunk_strategies = {
            ContentType.WEBSITE: self._chunk_website,
            ContentType.PDF: self._chunk_pdf,
            ContentType.TRANSCRIPT: self._chunk_transcript,
            ContentType.SOCIAL_POST: self._chunk_social,
            ContentType.LONG_DOCUMENT: self._chunk_long_doc,
            ContentType.STRUCTURED_DATA: self._chunk_structured
        }
    
    async def process_content(self, 
                             content: str, 
                             metadata: ContentMetadata) -> List[Dict]:
        """
        Main entry point for content processing with adaptive chunking.
        """
        # Select chunking strategy based on content type
        chunking_fn = self.chunk_strategies[metadata.content_type]
        chunks = await chunking_fn(content, metadata)
        
        # Add metadata and generate unique IDs
        processed_chunks = []
        for idx, chunk in enumerate(chunks):
            chunk_id = self._generate_chunk_id(
                metadata.client_id,
                metadata.project_id,
                content,
                idx
            )
            
            processed_chunks.append({
                "id": chunk_id,
                "content": chunk["text"],
                "metadata": {
                    **metadata.__dict__,
                    "chunk_index": idx,
                    "chunk_size": len(chunk["text"]),
                    "overlap_info": chunk.get("overlap_info"),
                    "semantic_density": chunk.get("semantic_density"),
                    "structural_context": chunk.get("structural_context")
                }
            })
        
        return processed_chunks
    
    async def _chunk_website(self, content: str, metadata: ContentMetadata) -> List[Dict]:
        """
        Website-specific chunking that preserves HTML structure and semantic sections.
        """
        from bs4 import BeautifulSoup
        from langchain_text_splitters import HTMLHeaderTextSplitter, RecursiveCharacterTextSplitter
        
        # Parse HTML and extract semantic sections
        soup = BeautifulSoup(content, 'html.parser')
        
        # Define headers to split on
        headers_to_split_on = [
            ("h1", "header_1"),
            ("h2", "header_2"),
            ("h3", "header_3"),
            ("article", "article"),
            ("section", "section")
        ]
        
        html_splitter = HTMLHeaderTextSplitter(headers_to_split_on)
        html_header_splits = html_splitter.split_text(content)
        
        # Further split large sections
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,
            chunk_overlap=200,
            separators=["\n\n", "\n", ". ", " ", ""]
        )
        
        chunks = []
        for doc in html_header_splits:
            if len(doc.page_content) > 1000:
                sub_chunks = text_splitter.split_text(doc.page_content)
                for sub_chunk in sub_chunks:
                    chunks.append({
                        "text": sub_chunk,
                        "structural_context": doc.metadata,
                        "semantic_density": self._calculate_semantic_density(sub_chunk)
                    })
            else:
                chunks.append({
                    "text": doc.page_content,
                    "structural_context": doc.metadata,
                    "semantic_density": self._calculate_semantic_density(doc.page_content)
                })
        
        return chunks
    
    async def _chunk_pdf(self, content: str, metadata: ContentMetadata) -> List[Dict]:
        """
        PDF-specific chunking with layout awareness and semantic sectioning.
        """
        from langchain_community.document_loaders import PyMuPDFLoader
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        import fitz  # PyMuPDF
        
        # Extract text with layout preservation
        if metadata.source_url:
            loader = PyMuPDFLoader(
                metadata.source_url,
                extract_images=True,  # Extract images for multimodal RAG
                extraction_mode="elements"  # Preserve document structure
            )
            documents = loader.load()
        else:
            # Process from content string
            documents = [{"page_content": content, "metadata": {}}]
        
        # Semantic chunking based on document structure
        chunks = []
        for doc in documents:
            # Detect section boundaries using heuristics
            sections = self._detect_pdf_sections(doc["page_content"])
            
            for section in sections:
                # Apply different chunk sizes based on section type
                if section["type"] == "table":
                    # Keep tables intact
                    chunks.append({
                        "text": section["content"],
                        "structural_context": {"type": "table", "page": doc.get("page", 0)},
                        "semantic_density": "high"
                    })
                elif section["type"] == "heading":
                    # Smaller chunks for headings
                    chunks.append({
                        "text": section["content"],
                        "structural_context": {"type": "heading", "level": section.get("level", 1)},
                        "semantic_density": "low"
                    })
                else:
                    # Regular text with standard chunking
                    text_splitter = RecursiveCharacterTextSplitter(
                        chunk_size=1500,
                        chunk_overlap=300,
                        separators=["\n\n", "\n", ". ", " "]
                    )
                    sub_chunks = text_splitter.split_text(section["content"])
                    for sub_chunk in sub_chunks:
                        chunks.append({
                            "text": sub_chunk,
                            "structural_context": {"type": "paragraph", "page": doc.get("page", 0)},
                            "semantic_density": self._calculate_semantic_density(sub_chunk)
                        })
        
        return chunks
    
    async def _chunk_transcript(self, content: str, metadata: ContentMetadata) -> List[Dict]:
        """
        Transcript-specific chunking that preserves speaker context and temporal flow.
        """
        import re
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        
        # Detect speaker patterns
        speaker_pattern = r'^([A-Z][A-Za-z\s]+):\s*(.+)$'
        lines = content.split('\n')
        
        # Group by speaker turns
        speaker_segments = []
        current_speaker = None
        current_text = []
        
        for line in lines:
            match = re.match(speaker_pattern, line)
            if match:
                if current_speaker and current_text:
                    speaker_segments.append({
                        "speaker": current_speaker,
                        "text": " ".join(current_text)
                    })
                current_speaker = match.group(1)
                current_text = [match.group(2)]
            else:
                current_text.append(line)
        
        # Add last segment
        if current_speaker and current_text:
            speaker_segments.append({
                "speaker": current_speaker,
                "text": " ".join(current_text)
            })
        
        # Chunk with temporal awareness
        chunks = []
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=2000,  # Larger chunks for conversation context
            chunk_overlap=400,
            separators=["\n\n", "\n", ". ", " "]
        )
        
        for idx, segment in enumerate(speaker_segments):
            if len(segment["text"]) > 2000:
                sub_chunks = text_splitter.split_text(segment["text"])
                for sub_idx, sub_chunk in enumerate(sub_chunks):
                    chunks.append({
                        "text": f"{segment['speaker']}: {sub_chunk}",
                        "structural_context": {
                            "speaker": segment["speaker"],
                            "turn_index": idx,
                            "sub_index": sub_idx
                        },
                        "semantic_density": "medium"
                    })
            else:
                chunks.append({
                    "text": f"{segment['speaker']}: {segment['text']}",
                    "structural_context": {
                        "speaker": segment["speaker"],
                        "turn_index": idx
                    },
                    "semantic_density": "medium"
                })
        
        return chunks
    
    async def _chunk_social(self, content: str, metadata: ContentMetadata) -> List[Dict]:
        """
        Social post chunking - typically keeps posts intact due to brevity.
        """
        import re
        
        # Social posts are usually short, so minimal chunking
        # But we extract entities and hashtags for better retrieval
        hashtags = re.findall(r'#\w+', content)
        mentions = re.findall(r'@\w+', content)
        urls = re.findall(r'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+', content)
        
        # Usually keep social posts as single chunks
        return [{
            "text": content,
            "structural_context": {
                "hashtags": hashtags,
                "mentions": mentions,
                "urls": urls,
                "platform": metadata.tags[0] if metadata.tags else "unknown"
            },
            "semantic_density": "high"  # Social posts are typically dense with meaning
        }]
    
    def _calculate_semantic_density(self, text: str) -> str:
        """
        Calculate semantic density based on entity count, technical terms, etc.
        """
        # Simple heuristic - can be enhanced with NER
        word_count = len(text.split())
        sentence_count = len(text.split('.'))
        
        if word_count == 0:
            return "low"
        
        avg_sentence_length = word_count / max(sentence_count, 1)
        
        if avg_sentence_length > 25:
            return "high"
        elif avg_sentence_length > 15:
            return "medium"
        else:
            return "low"
    
    def _generate_chunk_id(self, client_id: str, project_id: str, 
                           content: str, index: int) -> str:
        """
        Generate deterministic chunk IDs for deduplication