"""
Base tools framework for agent tool calling.
"""
from typing import Dict, Any, List, Optional, Callable, Awaitable
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
import json
import asyncio
from datetime import datetime

from src.shared.logging import get_logger

logger = get_logger(__name__)


class ToolType(Enum):
    """Tool categories for organization."""
    SEARCH = "search"
    DATA_PROCESSING = "data_processing"
    EXTERNAL_API = "external_api"
    DOCUMENT = "document"
    COMMUNICATION = "communication"
    ANALYSIS = "analysis"
    WORKFLOW = "workflow"


@dataclass
class ToolParameter:
    """Tool parameter definition."""
    name: str
    type: str
    description: str
    required: bool = True
    default: Any = None
    enum: Optional[List[str]] = None
    
    def to_json_schema(self) -> Dict[str, Any]:
        """Convert to JSON schema format."""
        schema = {
            "type": self.type,
            "description": self.description
        }
        
        if self.enum:
            schema["enum"] = self.enum
            
        if self.default is not None:
            schema["default"] = self.default
            
        return schema


@dataclass
class ToolResult:
    """Result of tool execution."""
    success: bool
    result: Any
    error: Optional[str] = None
    execution_time: float = 0.0
    metadata: Dict[str, Any] = None
    
    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}


class BaseTool(ABC):
    """
    Base class for all agent tools.
    
    Tools are discrete functions that agents can call to interact
    with external systems, process data, or perform specific tasks.
    """
    
    def __init__(self, 
                 name: str,
                 description: str,
                 tool_type: ToolType,
                 parameters: List[ToolParameter],
                 config: Optional[Dict[str, Any]] = None):
        self.name = name
        self.description = description
        self.tool_type = tool_type
        self.parameters = parameters
        self.config = config or {}
        self._initialized = False
        
    async def initialize(self) -> None:
        """Initialize the tool (override if needed)."""
        self._initialized = True
        logger.info(f"Tool initialized: {self.name}")
    
    @abstractmethod
    async def execute(self, **kwargs) -> ToolResult:
        """Execute the tool with given parameters."""
        pass
    
    def get_schema(self) -> Dict[str, Any]:
        """Get OpenAI function calling schema."""
        required_params = [p.name for p in self.parameters if p.required]
        
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        param.name: param.to_json_schema() 
                        for param in self.parameters
                    },
                    "required": required_params
                }
            }
        }
    
    def validate_parameters(self, **kwargs) -> bool:
        """Validate provided parameters."""
        for param in self.parameters:
            if param.required and param.name not in kwargs:
                logger.error(f"Missing required parameter: {param.name}")
                return False
                
            if param.name in kwargs:
                value = kwargs[param.name]
                
                # Basic type checking
                if param.type == "string" and not isinstance(value, str):
                    logger.error(f"Parameter {param.name} must be string, got {type(value)}")
                    return False
                elif param.type == "integer" and not isinstance(value, int):
                    logger.error(f"Parameter {param.name} must be integer, got {type(value)}")
                    return False
                elif param.type == "boolean" and not isinstance(value, bool):
                    logger.error(f"Parameter {param.name} must be boolean, got {type(value)}")
                    return False
                    
                # Enum validation
                if param.enum and value not in param.enum:
                    logger.error(f"Parameter {param.name} must be one of {param.enum}, got {value}")
                    return False
        
        return True
    
    async def safe_execute(self, **kwargs) -> ToolResult:
        """Execute tool with validation and error handling."""
        start_time = asyncio.get_event_loop().time()
        
        try:
            # Validate parameters
            if not self.validate_parameters(**kwargs):
                return ToolResult(
                    success=False,
                    result=None,
                    error="Parameter validation failed",
                    execution_time=0.0
                )
            
            # Execute tool
            result = await self.execute(**kwargs)
            
            # Update execution time
            result.execution_time = asyncio.get_event_loop().time() - start_time
            
            logger.info(
                f"Tool executed successfully: {self.name}",
                execution_time=result.execution_time,
                success=result.success
            )
            
            return result
            
        except Exception as e:
            execution_time = asyncio.get_event_loop().time() - start_time
            
            logger.error(
                f"Tool execution failed: {self.name}",
                error=str(e),
                execution_time=execution_time,
                exc_info=e
            )
            
            return ToolResult(
                success=False,
                result=None,
                error=str(e),
                execution_time=execution_time
            )
    
    def get_info(self) -> Dict[str, Any]:
        """Get tool information."""
        return {
            "name": self.name,
            "description": self.description,
            "type": self.tool_type.value,
            "parameters": [
                {
                    "name": p.name,
                    "type": p.type,
                    "description": p.description,
                    "required": p.required
                } for p in self.parameters
            ],
            "initialized": self._initialized
        }


class ToolRegistry:
    """
    Registry for managing available tools.
    """
    
    def __init__(self):
        self.tools: Dict[str, BaseTool] = {}
        self.tools_by_type: Dict[ToolType, List[BaseTool]] = {
            tool_type: [] for tool_type in ToolType
        }
    
    def register_tool(self, tool: BaseTool) -> None:
        """Register a tool in the registry."""
        logger.info(f"Registering tool: {tool.name}")
        
        self.tools[tool.name] = tool
        self.tools_by_type[tool.tool_type].append(tool)
    
    def get_tool(self, name: str) -> Optional[BaseTool]:
        """Get a tool by name."""
        return self.tools.get(name)
    
    def get_tools_by_type(self, tool_type: ToolType) -> List[BaseTool]:
        """Get all tools of a specific type."""
        return self.tools_by_type.get(tool_type, [])
    
    def get_all_tools(self) -> Dict[str, BaseTool]:
        """Get all registered tools."""
        return self.tools.copy()
    
    def get_openai_schemas(self) -> List[Dict[str, Any]]:
        """Get OpenAI function calling schemas for all tools."""
        return [tool.get_schema() for tool in self.tools.values()]
    
    async def initialize_tools(self) -> None:
        """Initialize all registered tools."""
        logger.info(f"Initializing {len(self.tools)} tools")
        
        for name, tool in self.tools.items():
            try:
                await tool.initialize()
            except Exception as e:
                logger.error(f"Failed to initialize tool {name}: {e}")
    
    async def execute_tool(self, name: str, **kwargs) -> ToolResult:
        """Execute a tool by name."""
        tool = self.get_tool(name)
        if not tool:
            return ToolResult(
                success=False,
                result=None,
                error=f"Tool not found: {name}"
            )
        
        return await tool.safe_execute(**kwargs)
    
    def get_registry_stats(self) -> Dict[str, Any]:
        """Get registry statistics."""
        stats = {
            "total_tools": len(self.tools),
            "tools_by_type": {
                tool_type.value: len(tools) 
                for tool_type, tools in self.tools_by_type.items()
            },
            "initialized_tools": sum(1 for tool in self.tools.values() if tool._initialized),
            "tool_names": list(self.tools.keys())
        }
        
        return stats


# Global tool registry instance
global_tool_registry = ToolRegistry()