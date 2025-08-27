"""
Tools package for agent tool calling.
"""
from .base_tools import (
    BaseTool,
    ToolType,
    ToolParameter,
    ToolResult,
    ToolRegistry,
    global_tool_registry
)
from .rag_tools import (
    SearchKnowledgeBaseTool,
    IngestDocumentTool,
    GetDocumentChunksTool
)
from .analysis_tools import (
    TextAnalysisTool,
    DataAggregationTool
)
from .external_api_tools import (
    ApolloLeadGenerationTool,
    PlaywrightWebScrapingTool,
    MCPToolConnector,
    CircuitBreaker,
    CircuitBreakerConfig
)

# Auto-register core tools
async def initialize_core_tools():
    """Initialize and register core tools."""
    core_tools = [
        SearchKnowledgeBaseTool(),
        IngestDocumentTool(), 
        GetDocumentChunksTool(),
        TextAnalysisTool(),
        DataAggregationTool(),
        ApolloLeadGenerationTool(),
        PlaywrightWebScrapingTool(),
        MCPToolConnector()
    ]
    
    for tool in core_tools:
        global_tool_registry.register_tool(tool)
    
    await global_tool_registry.initialize_tools()

__all__ = [
    "BaseTool",
    "ToolType", 
    "ToolParameter",
    "ToolResult",
    "ToolRegistry",
    "global_tool_registry",
    "SearchKnowledgeBaseTool",
    "IngestDocumentTool",
    "GetDocumentChunksTool", 
    "TextAnalysisTool",
    "DataAggregationTool",
    "ApolloLeadGenerationTool",
    "PlaywrightWebScrapingTool", 
    "MCPToolConnector",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "initialize_core_tools"
]