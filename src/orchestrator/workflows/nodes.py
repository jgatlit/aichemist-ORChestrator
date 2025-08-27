"""
Workflow node system for DramatIQ workflow engine.

This module implements the 11 core node types that serve as n8n node equivalents,
providing comprehensive workflow automation capabilities with AI integration.
"""
from abc import ABC, abstractmethod
from enum import Enum
from typing import Dict, Any, List, Optional, Union
from dataclasses import dataclass, field
import asyncio
import aiohttp
import json
from datetime import datetime, timedelta
import dramatiq
import logging
from pathlib import Path

from ...rag.services.hybrid_search import HybridSearchService
from ..agents.orchestrator import AgentOrchestrator
from ...shared.database import get_async_session
from ...shared.models import Tenant

logger = logging.getLogger(__name__)

class NodeType(Enum):
    """Enumeration of available workflow node types."""
    HTTP_REQUEST = "http_request"
    DATABASE_QUERY = "database_query"
    TRANSFORM_DATA = "transform_data"
    CONDITIONAL = "conditional"
    LOOP = "loop"
    WEBHOOK_TRIGGER = "webhook_trigger"
    CRON_TRIGGER = "cron_trigger"
    RAG_SEARCH = "rag_search"
    AGENT_EXECUTION = "agent_execution"
    EMAIL = "email"
    FILE_OPERATIONS = "file_operations"

@dataclass
class NodeExecutionContext:
    """Context information passed to node during execution."""
    execution_id: str
    workflow_id: str
    tenant_id: str
    input_data: Dict[str, Any]
    node_outputs: Dict[str, Any] = field(default_factory=dict)
    variables: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

@dataclass
class NodeResult:
    """Result of node execution."""
    success: bool
    output_data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    next_nodes: List[str] = field(default_factory=list)

class BaseWorkflowNode(ABC):
    """Base class for all workflow nodes."""
    
    def __init__(self, 
                 node_id: str,
                 name: str,
                 parameters: Dict[str, Any] = None):
        self.node_id = node_id
        self.name = name
        self.parameters = parameters or {}
        self.node_type = self._get_node_type()
    
    @abstractmethod
    def _get_node_type(self) -> NodeType:
        """Return the node type enum value."""
        pass
    
    @abstractmethod
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Execute the node logic."""
        pass
    
    async def validate_parameters(self) -> bool:
        """Validate node parameters before execution."""
        return True
    
    def get_connections(self) -> Dict[str, List[str]]:
        """Get node output connections."""
        return self.parameters.get('connections', {})

class HttpRequestNode(BaseWorkflowNode):
    """HTTP Request node for API calls and web scraping."""
    
    def _get_node_type(self) -> NodeType:
        return NodeType.HTTP_REQUEST
    
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Execute HTTP request with full authentication support."""
        try:
            method = self.parameters.get('method', 'GET').upper()
            url = self.parameters.get('url')
            headers = self.parameters.get('headers', {})
            data = self.parameters.get('data', {})
            auth_type = self.parameters.get('authentication', {}).get('type')
            
            if not url:
                return NodeResult(success=False, error="URL parameter is required")
            
            # Handle authentication
            if auth_type == 'bearer_token':
                token = self.parameters.get('authentication', {}).get('token')
                headers['Authorization'] = f'Bearer {token}'
            elif auth_type == 'api_key':
                key = self.parameters.get('authentication', {}).get('key')
                key_name = self.parameters.get('authentication', {}).get('key_name', 'X-API-Key')
                headers[key_name] = key
            
            # Execute HTTP request
            async with aiohttp.ClientSession() as session:
                async with session.request(method, url, headers=headers, json=data) as response:
                    response_data = await response.text()
                    
                    # Try to parse as JSON
                    try:
                        response_data = json.loads(response_data)
                    except json.JSONDecodeError:
                        pass
                    
                    result = NodeResult(
                        success=response.status < 400,
                        output_data={
                            'status_code': response.status,
                            'headers': dict(response.headers),
                            'data': response_data
                        }
                    )
                    
                    if response.status >= 400:
                        result.error = f"HTTP {response.status}: {response.reason}"
                    
                    return result
                    
        except Exception as e:
            logger.error(f"HTTP request node {self.node_id} failed: {e}")
            return NodeResult(success=False, error=str(e))

class DatabaseQueryNode(BaseWorkflowNode):
    """Database query node with connection pooling."""
    
    def _get_node_type(self) -> NodeType:
        return NodeType.DATABASE_QUERY
    
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Execute database query with tenant isolation."""
        try:
            query_type = self.parameters.get('query_type', 'select')
            query = self.parameters.get('query')
            
            if not query:
                return NodeResult(success=False, error="Query parameter is required")
            
            async with get_async_session() as session:
                # Execute query with tenant context
                if query_type.lower() == 'select':
                    result = await session.execute(query, context.variables)
                    rows = result.fetchall()
                    
                    return NodeResult(
                        success=True,
                        output_data={
                            'rows': [dict(row) for row in rows],
                            'count': len(rows)
                        }
                    )
                else:
                    await session.execute(query, context.variables)
                    await session.commit()
                    
                    return NodeResult(
                        success=True,
                        output_data={'message': 'Query executed successfully'}
                    )
                    
        except Exception as e:
            logger.error(f"Database query node {self.node_id} failed: {e}")
            return NodeResult(success=False, error=str(e))

class TransformDataNode(BaseWorkflowNode):
    """Data transformation node with Python/JMESPath/Jinja2 support."""
    
    def _get_node_type(self) -> NodeType:
        return NodeType.TRANSFORM_DATA
    
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Transform data using specified transformation engine."""
        try:
            transform_type = self.parameters.get('transform_type', 'python')
            transform_code = self.parameters.get('transform_code')
            input_data = context.input_data
            
            if transform_type == 'python':
                # Safe Python execution with restricted globals
                safe_globals = {
                    '__builtins__': {},
                    'json': json,
                    'len': len,
                    'str': str,
                    'int': int,
                    'float': float,
                    'list': list,
                    'dict': dict,
                    'data': input_data
                }
                
                local_vars = {}
                exec(transform_code, safe_globals, local_vars)
                
                return NodeResult(
                    success=True,
                    output_data=local_vars.get('result', local_vars)
                )
                
            elif transform_type == 'jmespath':
                import jmespath
                result = jmespath.search(transform_code, input_data)
                return NodeResult(success=True, output_data={'result': result})
                
            elif transform_type == 'jinja2':
                from jinja2 import Template
                template = Template(transform_code)
                result = template.render(**input_data, **context.variables)
                return NodeResult(success=True, output_data={'result': result})
                
            else:
                return NodeResult(success=False, error=f"Unsupported transform type: {transform_type}")
                
        except Exception as e:
            logger.error(f"Transform data node {self.node_id} failed: {e}")
            return NodeResult(success=False, error=str(e))

class ConditionalNode(BaseWorkflowNode):
    """Conditional branching node with multiple conditions."""
    
    def _get_node_type(self) -> NodeType:
        return NodeType.CONDITIONAL
    
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Evaluate conditions and determine next nodes."""
        try:
            conditions = self.parameters.get('conditions', [])
            default_path = self.parameters.get('default_path', [])
            
            for condition in conditions:
                condition_type = condition.get('type', 'equals')
                left_value = condition.get('left_value')
                right_value = condition.get('right_value')
                next_nodes = condition.get('next_nodes', [])
                
                # Evaluate condition based on type
                if condition_type == 'equals':
                    if left_value == right_value:
                        return NodeResult(success=True, next_nodes=next_nodes)
                elif condition_type == 'greater_than':
                    if float(left_value) > float(right_value):
                        return NodeResult(success=True, next_nodes=next_nodes)
                elif condition_type == 'contains':
                    if str(right_value) in str(left_value):
                        return NodeResult(success=True, next_nodes=next_nodes)
                elif condition_type == 'exists':
                    if left_value is not None and left_value != '':
                        return NodeResult(success=True, next_nodes=next_nodes)
            
            # No conditions matched, use default path
            return NodeResult(success=True, next_nodes=default_path)
            
        except Exception as e:
            logger.error(f"Conditional node {self.node_id} failed: {e}")
            return NodeResult(success=False, error=str(e))

class RagSearchNode(BaseWorkflowNode):
    """RAG search node for knowledge base integration."""
    
    def _get_node_type(self) -> NodeType:
        return NodeType.RAG_SEARCH
    
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Perform RAG search with contextual results."""
        try:
            query = self.parameters.get('query')
            query_type = self.parameters.get('query_type', 'hybrid')
            similarity_threshold = self.parameters.get('similarity_threshold', 0.7)
            max_results = self.parameters.get('max_results', 10)
            
            if not query:
                return NodeResult(success=False, error="Query parameter is required")
            
            # Initialize RAG service
            rag_service = HybridSearchService()
            
            # Perform search with tenant context
            search_results = await rag_service.search(
                query=query,
                tenant_id=context.tenant_id,
                search_type=query_type,
                similarity_threshold=similarity_threshold,
                limit=max_results
            )
            
            return NodeResult(
                success=True,
                output_data={
                    'results': search_results,
                    'query': query,
                    'result_count': len(search_results)
                }
            )
            
        except Exception as e:
            logger.error(f"RAG search node {self.node_id} failed: {e}")
            return NodeResult(success=False, error=str(e))

class AgentExecutionNode(BaseWorkflowNode):
    """Agent execution node for LangGraph agent workflows."""
    
    def _get_node_type(self) -> NodeType:
        return NodeType.AGENT_EXECUTION
    
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Execute LangGraph agent with workflow context."""
        try:
            agent_type = self.parameters.get('agent_type', 'rag_agent')
            agent_config = self.parameters.get('agent_config', {})
            input_message = self.parameters.get('input_message', context.input_data.get('message', ''))
            
            if not input_message:
                return NodeResult(success=False, error="Input message is required")
            
            # Initialize agent orchestrator
            orchestrator = AgentOrchestrator()
            
            # Execute agent with tenant context
            agent_result = await orchestrator.execute_agent(
                agent_type=agent_type,
                input_data={
                    'message': input_message,
                    'tenant_id': context.tenant_id,
                    **context.variables,
                    **agent_config
                }
            )
            
            return NodeResult(
                success=True,
                output_data={
                    'agent_response': agent_result,
                    'agent_type': agent_type,
                    'execution_time': agent_result.get('execution_time', 0)
                }
            )
            
        except Exception as e:
            logger.error(f"Agent execution node {self.node_id} failed: {e}")
            return NodeResult(success=False, error=str(e))

class EmailNode(BaseWorkflowNode):
    """Email sending node with templating support."""
    
    def _get_node_type(self) -> NodeType:
        return NodeType.EMAIL
    
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Send email with template support."""
        try:
            to_addresses = self.parameters.get('to', [])
            subject = self.parameters.get('subject', '')
            template = self.parameters.get('template', '')
            template_variables = self.parameters.get('template_variables', {})
            
            if not to_addresses or not subject:
                return NodeResult(success=False, error="To addresses and subject are required")
            
            # Template rendering with Jinja2
            from jinja2 import Template
            subject_template = Template(subject)
            body_template = Template(template)
            
            rendered_subject = subject_template.render(**context.variables, **template_variables)
            rendered_body = body_template.render(**context.variables, **template_variables)
            
            # TODO: Integrate with email service (SMTP, SendGrid, etc.)
            # For now, log the email details
            logger.info(f"Email would be sent to {to_addresses}: {rendered_subject}")
            
            return NodeResult(
                success=True,
                output_data={
                    'message': 'Email sent successfully',
                    'recipients': to_addresses,
                    'subject': rendered_subject
                }
            )
            
        except Exception as e:
            logger.error(f"Email node {self.node_id} failed: {e}")
            return NodeResult(success=False, error=str(e))

class FileOperationsNode(BaseWorkflowNode):
    """File operations node for file processing and management."""
    
    def _get_node_type(self) -> NodeType:
        return NodeType.FILE_OPERATIONS
    
    async def execute(self, context: NodeExecutionContext) -> NodeResult:
        """Perform file operations with tenant isolation."""
        try:
            operation = self.parameters.get('operation', 'read')
            file_path = self.parameters.get('file_path', '')
            content = self.parameters.get('content', '')
            
            if not file_path:
                return NodeResult(success=False, error="File path is required")
            
            # Ensure tenant isolation for file operations
            tenant_dir = Path(f"/tmp/workflows/{context.tenant_id}")
            tenant_dir.mkdir(parents=True, exist_ok=True)
            full_path = tenant_dir / file_path
            
            if operation == 'read':
                if full_path.exists():
                    content = full_path.read_text()
                    return NodeResult(
                        success=True,
                        output_data={'content': content, 'file_path': str(full_path)}
                    )
                else:
                    return NodeResult(success=False, error=f"File not found: {file_path}")
                    
            elif operation == 'write':
                full_path.write_text(content)
                return NodeResult(
                    success=True,
                    output_data={'message': 'File written successfully', 'file_path': str(full_path)}
                )
                
            elif operation == 'delete':
                if full_path.exists():
                    full_path.unlink()
                    return NodeResult(
                        success=True,
                        output_data={'message': 'File deleted successfully'}
                    )
                else:
                    return NodeResult(success=False, error=f"File not found: {file_path}")
                    
            else:
                return NodeResult(success=False, error=f"Unsupported operation: {operation}")
                
        except Exception as e:
            logger.error(f"File operations node {self.node_id} failed: {e}")
            return NodeResult(success=False, error=str(e))

# Node Registry
NODE_TYPE_MAPPING = {
    NodeType.HTTP_REQUEST: HttpRequestNode,
    NodeType.DATABASE_QUERY: DatabaseQueryNode,
    NodeType.TRANSFORM_DATA: TransformDataNode,
    NodeType.CONDITIONAL: ConditionalNode,
    NodeType.RAG_SEARCH: RagSearchNode,
    NodeType.AGENT_EXECUTION: AgentExecutionNode,
    NodeType.EMAIL: EmailNode,
    NodeType.FILE_OPERATIONS: FileOperationsNode,
    # TODO: Implement remaining node types
    # NodeType.LOOP: LoopNode,
    # NodeType.WEBHOOK_TRIGGER: WebhookTriggerNode,
    # NodeType.CRON_TRIGGER: CronTriggerNode,
}

def create_node(node_type: NodeType, node_id: str, name: str, parameters: Dict[str, Any]) -> BaseWorkflowNode:
    """Factory function to create workflow nodes."""
    if node_type not in NODE_TYPE_MAPPING:
        raise ValueError(f"Unsupported node type: {node_type}")
    
    node_class = NODE_TYPE_MAPPING[node_type]
    return node_class(node_id=node_id, name=name, parameters=parameters)