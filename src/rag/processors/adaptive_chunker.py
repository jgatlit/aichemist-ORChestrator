"""
Adaptive Content Processor for multi-modal RAG implementation.
"""
from enum import Enum
from typing import List, Dict, Any, Optional
import hashlib
import re
from datetime import datetime
from dataclasses import dataclass

from src.shared.logging import get_logger
from src.shared.utils import generate_chunk_id

logger = get_logger(__name__)


class ContentType(Enum):
    """Supported content types for processing."""
    WEBSITE = "website"
    PDF = "pdf"
    TRANSCRIPT = "transcript"
    SOCIAL_POST = "social"
    LONG_DOCUMENT = "long_doc"
    STRUCTURED_DATA = "structured"


@dataclass
class ContentMetadata:
    """Metadata for content processing."""
    source_url: Optional[str]
    content_type: ContentType
    language: str
    word_count: int
    extraction_date: datetime
    tenant_id: str
    project_id: str
    tags: List[str]
    processing_config: Dict[str, Any]


@dataclass
class ProcessedChunk:
    """A processed content chunk."""
    id: str
    content: str
    chunk_index: int
    metadata: Dict[str, Any]
    semantic_density: str
    structural_context: Dict[str, Any]
    overlap_info: Optional[Dict[str, Any]] = None


class AdaptiveContentProcessor:
    """
    Processes different content types with optimal strategies
    for embedding and storage in PGVector.
    """
    
    def __init__(self):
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
                             metadata: ContentMetadata) -> List[ProcessedChunk]:
        """
        Main entry point for content processing with adaptive chunking.
        """
        try:
            logger.info(
                "Processing content",
                content_type=metadata.content_type.value,
                word_count=metadata.word_count,
                tenant_id=metadata.tenant_id
            )
            
            # Select chunking strategy based on content type
            chunking_fn = self.chunk_strategies[metadata.content_type]
            raw_chunks = await chunking_fn(content, metadata)
            
            # Add metadata and generate unique IDs
            processed_chunks = []
            for idx, chunk in enumerate(raw_chunks):
                chunk_id = generate_chunk_id(
                    metadata.tenant_id,
                    metadata.project_id,
                    content,
                    idx
                )
                
                processed_chunk = ProcessedChunk(
                    id=chunk_id,
                    content=chunk["text"],
                    chunk_index=idx,
                    metadata={
                        **metadata.__dict__,
                        "chunk_size": len(chunk["text"]),
                        "total_chunks": len(raw_chunks)
                    },
                    semantic_density=chunk.get("semantic_density", "medium"),
                    structural_context=chunk.get("structural_context", {}),
                    overlap_info=chunk.get("overlap_info")
                )
                
                processed_chunks.append(processed_chunk)
            
            logger.info(
                "Content processing completed",
                chunks_created=len(processed_chunks),
                content_type=metadata.content_type.value
            )
            
            return processed_chunks
            
        except Exception as e:
            logger.error(
                "Content processing failed",
                content_type=metadata.content_type.value,
                error=str(e),
                exc_info=e
            )
            raise
    
    async def _chunk_website(self, content: str, metadata: ContentMetadata) -> List[Dict[str, Any]]:
        """
        Website-specific chunking that preserves HTML structure and semantic sections.
        """
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            logger.warning("BeautifulSoup not available, using simple text chunking")
            return await self._chunk_simple_text(content, metadata, chunk_size=1000)
        
        # Parse HTML and extract semantic sections
        soup = BeautifulSoup(content, 'html.parser')
        
        # Remove script and style elements
        for script in soup(["script", "style"]):
            script.decompose()
        
        # Extract text with structure preservation
        chunks = []
        
        # Process headers and sections
        for header in soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6']):
            if header.get_text(strip=True):
                chunks.append({
                    "text": header.get_text(strip=True),
                    "structural_context": {
                        "type": "heading",
                        "level": int(header.name[1]),
                        "tag": header.name
                    },
                    "semantic_density": "low"
                })
        
        # Process paragraphs and articles
        for element in soup.find_all(['p', 'article', 'section', 'div']):
            text = element.get_text(strip=True)
            if text and len(text) > 50:  # Skip very short texts
                if len(text) > 1000:
                    # Split long paragraphs
                    sub_chunks = self._split_long_text(text, 1000, 200)
                    for sub_chunk in sub_chunks:
                        chunks.append({
                            "text": sub_chunk,
                            "structural_context": {
                                "type": "paragraph",
                                "tag": element.name,
                                "class": element.get('class', [])
                            },
                            "semantic_density": self._calculate_semantic_density(sub_chunk)
                        })
                else:
                    chunks.append({
                        "text": text,
                        "structural_context": {
                            "type": "paragraph",
                            "tag": element.name,
                            "class": element.get('class', [])
                        },
                        "semantic_density": self._calculate_semantic_density(text)
                    })
        
        # Process lists
        for list_elem in soup.find_all(['ul', 'ol']):
            list_items = [li.get_text(strip=True) for li in list_elem.find_all('li')]
            if list_items:
                list_text = "\n".join([f"• {item}" for item in list_items])
                chunks.append({
                    "text": list_text,
                    "structural_context": {
                        "type": "list",
                        "list_type": list_elem.name,
                        "item_count": len(list_items)
                    },
                    "semantic_density": "medium"
                })
        
        return chunks
    
    async def _chunk_pdf(self, content: str, metadata: ContentMetadata) -> List[Dict[str, Any]]:
        """
        PDF-specific chunking with layout awareness.
        """
        # For now, treat as structured document
        # In a full implementation, this would use PyMuPDF or similar
        return await self._chunk_structured_text(content, metadata, chunk_size=1500)
    
    async def _chunk_transcript(self, content: str, metadata: ContentMetadata) -> List[Dict[str, Any]]:
        """
        Transcript-specific chunking that preserves speaker context and temporal flow.
        """
        # Detect speaker patterns
        speaker_pattern = r'^([A-Z][A-Za-z\s]+):\s*(.+)$'
        lines = content.split('\n')
        
        # Group by speaker turns
        speaker_segments = []
        current_speaker = None
        current_text = []
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
                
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
                if current_speaker:
                    current_text.append(line)
        
        # Add last segment
        if current_speaker and current_text:
            speaker_segments.append({
                "speaker": current_speaker,
                "text": " ".join(current_text)
            })
        
        # Create chunks with temporal awareness
        chunks = []
        for idx, segment in enumerate(speaker_segments):
            chunk_size = 2000  # Larger chunks for conversation context
            
            if len(segment["text"]) > chunk_size:
                sub_chunks = self._split_long_text(segment["text"], chunk_size, 400)
                for sub_idx, sub_chunk in enumerate(sub_chunks):
                    chunks.append({
                        "text": f"{segment['speaker']}: {sub_chunk}",
                        "structural_context": {
                            "type": "transcript",
                            "speaker": segment["speaker"],
                            "turn_index": idx,
                            "sub_index": sub_idx,
                            "total_turns": len(speaker_segments)
                        },
                        "semantic_density": "medium"
                    })
            else:
                chunks.append({
                    "text": f"{segment['speaker']}: {segment['text']}",
                    "structural_context": {
                        "type": "transcript",
                        "speaker": segment["speaker"],
                        "turn_index": idx,
                        "total_turns": len(speaker_segments)
                    },
                    "semantic_density": "medium"
                })
        
        return chunks
    
    async def _chunk_social(self, content: str, metadata: ContentMetadata) -> List[Dict[str, Any]]:
        """
        Social post chunking - typically keeps posts intact due to brevity.
        """
        # Extract entities and hashtags for better retrieval
        hashtags = re.findall(r'#\w+', content)
        mentions = re.findall(r'@\w+', content)
        urls = re.findall(r'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+', content)
        
        # Usually keep social posts as single chunks
        return [{
            "text": content,
            "structural_context": {
                "type": "social_post",
                "hashtags": hashtags,
                "mentions": mentions,
                "urls": urls,
                "platform": metadata.tags[0] if metadata.tags else "unknown"
            },
            "semantic_density": "high"  # Social posts are typically dense with meaning
        }]
    
    async def _chunk_long_doc(self, content: str, metadata: ContentMetadata) -> List[Dict[str, Any]]:
        """
        Long document chunking with section awareness.
        """
        return await self._chunk_structured_text(content, metadata, chunk_size=1200)
    
    async def _chunk_structured(self, content: str, metadata: ContentMetadata) -> List[Dict[str, Any]]:
        """
        Structured data chunking (JSON, XML, etc.).
        """
        # For structured data, preserve logical units
        return [{
            "text": content,
            "structural_context": {
                "type": "structured_data",
                "format": metadata.processing_config.get("format", "unknown")
            },
            "semantic_density": "high"
        }]
    
    async def _chunk_simple_text(self, content: str, metadata: ContentMetadata, chunk_size: int = 1000) -> List[Dict[str, Any]]:
        """
        Simple text chunking fallback.
        """
        chunks = self._split_long_text(content, chunk_size, chunk_size // 5)
        
        return [{
            "text": chunk,
            "structural_context": {"type": "text"},
            "semantic_density": self._calculate_semantic_density(chunk)
        } for chunk in chunks]
    
    async def _chunk_structured_text(self, content: str, metadata: ContentMetadata, chunk_size: int = 1200) -> List[Dict[str, Any]]:
        """
        Structured text chunking with paragraph awareness.
        """
        paragraphs = content.split('\n\n')
        chunks = []
        current_chunk = []
        current_size = 0
        
        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
                
            para_size = len(para)
            
            if current_size + para_size > chunk_size and current_chunk:
                # Finalize current chunk
                chunk_text = '\n\n'.join(current_chunk)
                chunks.append({
                    "text": chunk_text,
                    "structural_context": {
                        "type": "structured_text",
                        "paragraph_count": len(current_chunk)
                    },
                    "semantic_density": self._calculate_semantic_density(chunk_text)
                })
                current_chunk = [para]
                current_size = para_size
            else:
                current_chunk.append(para)
                current_size += para_size
        
        # Add final chunk
        if current_chunk:
            chunk_text = '\n\n'.join(current_chunk)
            chunks.append({
                "text": chunk_text,
                "structural_context": {
                    "type": "structured_text",
                    "paragraph_count": len(current_chunk)
                },
                "semantic_density": self._calculate_semantic_density(chunk_text)
            })
        
        return chunks
    
    def _split_long_text(self, text: str, chunk_size: int, overlap: int) -> List[str]:
        """
        Split long text with intelligent boundaries.
        """
        if len(text) <= chunk_size:
            return [text]
        
        chunks = []
        start = 0
        
        while start < len(text):
            end = start + chunk_size
            
            if end >= len(text):
                chunks.append(text[start:])
                break
            
            # Try to split at sentence boundary
            split_point = end
            for i in range(end, max(start + chunk_size // 2, 0), -1):
                if text[i] in '.!?':
                    split_point = i + 1
                    break
            
            # Fallback to word boundary
            if split_point == end:
                for i in range(end, max(start + chunk_size // 2, 0), -1):
                    if text[i] in ' \t\n':
                        split_point = i
                        break
            
            chunks.append(text[start:split_point].strip())
            start = split_point - overlap
            
            if start < 0:
                start = split_point
        
        return chunks
    
    def _calculate_semantic_density(self, text: str) -> str:
        """
        Calculate semantic density based on text characteristics.
        """
        if not text:
            return "low"
        
        word_count = len(text.split())
        sentence_count = len([s for s in text.split('.') if s.strip()])
        
        if word_count == 0:
            return "low"
        
        avg_sentence_length = word_count / max(sentence_count, 1)
        
        # Check for technical terms, numbers, proper nouns
        technical_indicators = len(re.findall(r'[A-Z][a-z]+(?:[A-Z][a-z]*)*', text))
        number_indicators = len(re.findall(r'\b\d+(?:\.\d+)?\b', text))
        
        complexity_score = (
            (avg_sentence_length / 20.0) +
            (technical_indicators / word_count * 10) +
            (number_indicators / word_count * 5)
        )
        
        if complexity_score > 1.5:
            return "high"
        elif complexity_score > 0.8:
            return "medium"
        else:
            return "low"