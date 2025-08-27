"""
Analysis and data processing tools for agents.
"""
from typing import Dict, Any, List, Optional
import json
import re
from collections import Counter
from datetime import datetime
import statistics

from src.shared.logging import get_logger
from src.orchestrator.tools.base_tools import BaseTool, ToolType, ToolParameter, ToolResult

logger = get_logger(__name__)


class TextAnalysisTool(BaseTool):
    """
    Tool for analyzing text content and extracting insights.
    """
    
    def __init__(self):
        parameters = [
            ToolParameter(
                name="text",
                type="string",
                description="The text content to analyze"
            ),
            ToolParameter(
                name="analysis_type",
                type="string",
                description="Type of analysis to perform",
                required=False,
                default="comprehensive",
                enum=["basic", "comprehensive", "sentiment", "keywords", "structure"]
            ),
            ToolParameter(
                name="language",
                type="string", 
                description="Language of the text for analysis",
                required=False,
                default="en"
            )
        ]
        
        super().__init__(
            name="analyze_text",
            description="Analyze text content to extract insights, keywords, structure, and statistics",
            tool_type=ToolType.ANALYSIS,
            parameters=parameters
        )
    
    async def execute(self, **kwargs) -> ToolResult:
        """Execute text analysis."""
        try:
            text = kwargs["text"]
            analysis_type = kwargs.get("analysis_type", "comprehensive")
            language = kwargs.get("language", "en")
            
            logger.info(f"Analyzing text: {len(text)} chars, type: {analysis_type}")
            
            results = {}
            
            # Basic statistics
            if analysis_type in ["basic", "comprehensive"]:
                results["basic_stats"] = self._analyze_basic_stats(text)
            
            # Keyword extraction
            if analysis_type in ["keywords", "comprehensive"]:
                results["keywords"] = self._extract_keywords(text)
            
            # Structure analysis
            if analysis_type in ["structure", "comprehensive"]:
                results["structure"] = self._analyze_structure(text)
            
            # Sentiment indicators (simple heuristic)
            if analysis_type in ["sentiment", "comprehensive"]:
                results["sentiment_indicators"] = self._analyze_sentiment_indicators(text)
            
            # Readability metrics
            if analysis_type == "comprehensive":
                results["readability"] = self._analyze_readability(text)
            
            return ToolResult(
                success=True,
                result={
                    "analysis_type": analysis_type,
                    "text_length": len(text),
                    "language": language,
                    "results": results,
                    "analysis_timestamp": datetime.now().isoformat()
                },
                metadata={
                    "tool_type": "text_analysis",
                    "text_length": len(text)
                }
            )
            
        except Exception as e:
            logger.error(f"Text analysis failed: {e}")
            return ToolResult(
                success=False,
                result=None,
                error=str(e)
            )
    
    def _analyze_basic_stats(self, text: str) -> Dict[str, Any]:
        """Analyze basic text statistics."""
        words = text.split()
        sentences = [s.strip() for s in re.split(r'[.!?]+', text) if s.strip()]
        paragraphs = [p.strip() for p in text.split('\n\n') if p.strip()]
        
        return {
            "character_count": len(text),
            "word_count": len(words),
            "sentence_count": len(sentences),
            "paragraph_count": len(paragraphs),
            "avg_words_per_sentence": len(words) / max(len(sentences), 1),
            "avg_chars_per_word": len(text) / max(len(words), 1)
        }
    
    def _extract_keywords(self, text: str, top_k: int = 10) -> Dict[str, Any]:
        """Extract keywords from text."""
        # Simple keyword extraction (in production, use NLP libraries)
        words = re.findall(r'\b[a-zA-Z]{3,}\b', text.lower())
        
        # Filter common stop words
        stop_words = {
            'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with',
            'by', 'from', 'up', 'about', 'into', 'through', 'during', 'before',
            'after', 'above', 'below', 'between', 'among', 'this', 'that', 'these',
            'those', 'is', 'are', 'was', 'were', 'be', 'been', 'being', 'have',
            'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could', 'should'
        }
        
        filtered_words = [word for word in words if word not in stop_words]
        word_counts = Counter(filtered_words)
        
        return {
            "top_keywords": word_counts.most_common(top_k),
            "unique_words": len(set(words)),
            "vocabulary_richness": len(set(words)) / max(len(words), 1)
        }
    
    def _analyze_structure(self, text: str) -> Dict[str, Any]:
        """Analyze text structure."""
        # Detect headers
        headers = re.findall(r'^#{1,6}\s+(.+)$', text, re.MULTILINE)
        
        # Detect lists
        bullet_lists = re.findall(r'^\s*[•\-\*]\s+(.+)$', text, re.MULTILINE)
        numbered_lists = re.findall(r'^\s*\d+\.\s+(.+)$', text, re.MULTILINE)
        
        # Detect code blocks
        code_blocks = re.findall(r'```[\s\S]*?```', text)
        inline_code = re.findall(r'`[^`]+`', text)
        
        # Detect URLs
        urls = re.findall(r'https?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+', text)
        
        return {
            "headers": {
                "count": len(headers),
                "titles": headers[:5]  # First 5 headers
            },
            "lists": {
                "bullet_points": len(bullet_lists),
                "numbered_items": len(numbered_lists)
            },
            "code": {
                "code_blocks": len(code_blocks),
                "inline_code": len(inline_code)
            },
            "urls": {
                "count": len(urls),
                "domains": list(set([re.search(r'://([^/]+)', url).group(1) for url in urls if re.search(r'://([^/]+)', url)]))[:5]
            }
        }
    
    def _analyze_sentiment_indicators(self, text: str) -> Dict[str, Any]:
        """Analyze sentiment indicators (simple heuristic)."""
        positive_words = [
            'good', 'great', 'excellent', 'amazing', 'wonderful', 'fantastic',
            'positive', 'success', 'successful', 'achieve', 'improvement', 'better'
        ]
        
        negative_words = [
            'bad', 'terrible', 'awful', 'horrible', 'negative', 'fail', 'failure',
            'problem', 'issue', 'error', 'mistake', 'wrong', 'worse'
        ]
        
        question_words = [
            'what', 'how', 'why', 'when', 'where', 'who', 'which', 'can', 'should', 'would'
        ]
        
        text_lower = text.lower()
        
        positive_count = sum(1 for word in positive_words if word in text_lower)
        negative_count = sum(1 for word in negative_words if word in text_lower)
        question_count = len(re.findall(r'\?', text))
        exclamation_count = len(re.findall(r'!', text))
        
        return {
            "positive_indicators": positive_count,
            "negative_indicators": negative_count,
            "question_marks": question_count,
            "exclamations": exclamation_count,
            "sentiment_ratio": (positive_count - negative_count) / max(positive_count + negative_count, 1)
        }
    
    def _analyze_readability(self, text: str) -> Dict[str, Any]:
        """Analyze text readability."""
        words = text.split()
        sentences = [s.strip() for s in re.split(r'[.!?]+', text) if s.strip()]
        
        if not sentences:
            return {"error": "No sentences found"}
        
        # Simple readability metrics
        avg_sentence_length = len(words) / len(sentences)
        
        # Estimate syllables (very rough approximation)
        syllable_count = sum(self._estimate_syllables(word) for word in words)
        avg_syllables_per_word = syllable_count / max(len(words), 1)
        
        # Simple readability score (Flesch-like)
        readability_score = 206.835 - (1.015 * avg_sentence_length) - (84.6 * avg_syllables_per_word)
        
        return {
            "avg_sentence_length": avg_sentence_length,
            "avg_syllables_per_word": avg_syllables_per_word,
            "estimated_reading_level": self._get_reading_level(readability_score),
            "readability_score": max(0, min(100, readability_score))
        }
    
    def _estimate_syllables(self, word: str) -> int:
        """Rough syllable estimation."""
        word = word.lower()
        vowels = 'aeiouy'
        syllable_count = 0
        prev_was_vowel = False
        
        for char in word:
            is_vowel = char in vowels
            if is_vowel and not prev_was_vowel:
                syllable_count += 1
            prev_was_vowel = is_vowel
        
        # Adjust for silent e
        if word.endswith('e'):
            syllable_count -= 1
        
        return max(1, syllable_count)
    
    def _get_reading_level(self, score: float) -> str:
        """Convert readability score to reading level."""
        if score >= 90:
            return "Very Easy"
        elif score >= 80:
            return "Easy"
        elif score >= 70:
            return "Fairly Easy"
        elif score >= 60:
            return "Standard"
        elif score >= 50:
            return "Fairly Difficult"
        elif score >= 30:
            return "Difficult"
        else:
            return "Very Difficult"


class DataAggregationTool(BaseTool):
    """
    Tool for aggregating and summarizing data from multiple sources.
    """
    
    def __init__(self):
        parameters = [
            ToolParameter(
                name="data",
                type="array",
                description="Array of data objects to aggregate"
            ),
            ToolParameter(
                name="aggregation_type",
                type="string",
                description="Type of aggregation to perform",
                required=False,
                default="summary",
                enum=["summary", "statistical", "categorical", "temporal"]
            ),
            ToolParameter(
                name="group_by",
                type="string",
                description="Field to group data by for aggregation",
                required=False
            )
        ]
        
        super().__init__(
            name="aggregate_data",
            description="Aggregate and summarize data from multiple sources with statistical analysis",
            tool_type=ToolType.DATA_PROCESSING,
            parameters=parameters
        )
    
    async def execute(self, **kwargs) -> ToolResult:
        """Execute data aggregation."""
        try:
            data = kwargs["data"]
            aggregation_type = kwargs.get("aggregation_type", "summary")
            group_by = kwargs.get("group_by")
            
            logger.info(f"Aggregating data: {len(data)} items, type: {aggregation_type}")
            
            if not isinstance(data, list):
                return ToolResult(
                    success=False,
                    result=None,
                    error="Data must be an array of objects"
                )
            
            results = {}
            
            # Basic summary
            results["basic_info"] = {
                "total_items": len(data),
                "data_types": self._analyze_data_types(data),
                "aggregation_type": aggregation_type
            }
            
            # Perform specific aggregation
            if aggregation_type == "summary":
                results["summary"] = self._create_summary(data)
            elif aggregation_type == "statistical":
                results["statistics"] = self._calculate_statistics(data)
            elif aggregation_type == "categorical":
                results["categories"] = self._analyze_categories(data, group_by)
            elif aggregation_type == "temporal":
                results["temporal"] = self._analyze_temporal(data)
            
            return ToolResult(
                success=True,
                result=results,
                metadata={
                    "tool_type": "data_aggregation",
                    "items_processed": len(data)
                }
            )
            
        except Exception as e:
            logger.error(f"Data aggregation failed: {e}")
            return ToolResult(
                success=False,
                result=None,
                error=str(e)
            )
    
    def _analyze_data_types(self, data: List[Any]) -> Dict[str, int]:
        """Analyze data types in the dataset."""
        type_counts = Counter()
        
        for item in data:
            if isinstance(item, dict):
                type_counts["object"] += 1
            elif isinstance(item, list):
                type_counts["array"] += 1
            elif isinstance(item, str):
                type_counts["string"] += 1
            elif isinstance(item, (int, float)):
                type_counts["number"] += 1
            elif isinstance(item, bool):
                type_counts["boolean"] += 1
            else:
                type_counts["other"] += 1
        
        return dict(type_counts)
    
    def _create_summary(self, data: List[Any]) -> Dict[str, Any]:
        """Create a general summary of the data."""
        if not data:
            return {"message": "No data to summarize"}
        
        # If data contains objects, analyze common fields
        if isinstance(data[0], dict):
            all_keys = set()
            for item in data:
                if isinstance(item, dict):
                    all_keys.update(item.keys())
            
            field_coverage = {}
            for key in all_keys:
                count = sum(1 for item in data if isinstance(item, dict) and key in item)
                field_coverage[key] = {
                    "present_in": count,
                    "percentage": (count / len(data)) * 100
                }
            
            return {
                "total_fields": len(all_keys),
                "field_coverage": field_coverage,
                "sample_keys": list(all_keys)[:10]
            }
        else:
            return {
                "data_types": self._analyze_data_types(data),
                "sample_values": data[:5]
            }
    
    def _calculate_statistics(self, data: List[Any]) -> Dict[str, Any]:
        """Calculate statistical measures for numeric data."""
        numeric_values = []
        
        for item in data:
            if isinstance(item, (int, float)):
                numeric_values.append(item)
            elif isinstance(item, dict):
                # Extract numeric values from objects
                for value in item.values():
                    if isinstance(value, (int, float)):
                        numeric_values.append(value)
        
        if not numeric_values:
            return {"message": "No numeric data found for statistical analysis"}
        
        return {
            "count": len(numeric_values),
            "sum": sum(numeric_values),
            "mean": statistics.mean(numeric_values),
            "median": statistics.median(numeric_values),
            "min": min(numeric_values),
            "max": max(numeric_values),
            "std_dev": statistics.stdev(numeric_values) if len(numeric_values) > 1 else 0,
            "range": max(numeric_values) - min(numeric_values)
        }
    
    def _analyze_categories(self, data: List[Any], group_by: Optional[str]) -> Dict[str, Any]:
        """Analyze categorical data and groupings."""
        if not group_by:
            # General categorical analysis
            categories = Counter()
            for item in data:
                if isinstance(item, dict):
                    for key, value in item.items():
                        if isinstance(value, str):
                            categories[f"{key}:{value}"] += 1
            
            return {
                "top_categories": categories.most_common(10),
                "total_categories": len(categories)
            }
        else:
            # Group by specific field
            groups = {}
            for item in data:
                if isinstance(item, dict) and group_by in item:
                    group_value = str(item[group_by])
                    if group_value not in groups:
                        groups[group_value] = []
                    groups[group_value].append(item)
            
            group_stats = {}
            for group_name, group_data in groups.items():
                group_stats[group_name] = {
                    "count": len(group_data),
                    "percentage": (len(group_data) / len(data)) * 100
                }
            
            return {
                "groups": group_stats,
                "total_groups": len(groups),
                "group_by_field": group_by
            }
    
    def _analyze_temporal(self, data: List[Any]) -> Dict[str, Any]:
        """Analyze temporal patterns in data."""
        # Look for date/timestamp fields
        date_fields = []
        
        for item in data:
            if isinstance(item, dict):
                for key, value in item.items():
                    if isinstance(value, str) and self._looks_like_date(value):
                        date_fields.append(key)
                        break
        
        if not date_fields:
            return {"message": "No temporal data found"}
        
        return {
            "detected_date_fields": list(set(date_fields)),
            "temporal_coverage": f"Analysis would require parsing {len(date_fields)} date fields"
        }
    
    def _looks_like_date(self, value: str) -> bool:
        """Simple heuristic to detect date strings."""
        date_patterns = [
            r'\d{4}-\d{2}-\d{2}',  # ISO date
            r'\d{2}/\d{2}/\d{4}',  # US date
            r'\d{1,2}/\d{1,2}/\d{4}',  # Flexible date
        ]
        
        return any(re.search(pattern, value) for pattern in date_patterns)