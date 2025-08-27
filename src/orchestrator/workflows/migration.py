"""
n8n to DramatIQ Migration Service with AI Enhancement.

This module implements comprehensive migration capabilities from n8n workflows
to DramatIQ with AI enhancement suggestions as outlined in the DramatIQ Architecture.
"""
import json
import logging
from typing import Dict, Any, List, Optional, Union
from dataclasses import dataclass
from enum import Enum

from .nodes import NodeType
from .engine import WorkflowTemplate, WorkflowNode

logger = logging.getLogger(__name__)

class MigrationStatus(Enum):
    """Migration status enumeration."""
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"

class UnsupportedNodeType(Exception):
    """Exception raised for unsupported n8n node types."""
    pass

@dataclass
class MigrationResult:
    """Result of n8n workflow migration."""
    workflow_name: str
    status: MigrationStatus
    migrated_workflow: Optional[WorkflowTemplate] = None
    ai_enhancements: List[Dict[str, Any]] = None
    compatibility_score: float = 0.0
    nodes_migrated: List[str] = None
    warnings: List[str] = None
    requires_manual_review: List[Dict[str, str]] = None
    performance_improvements: Optional[Dict[str, Any]] = None

class N8nMigrationService:
    """
    Advanced n8n workflow migration with AI enhancement capabilities.
    
    Implements the migration patterns from DramatIQ Architecture document
    with intelligent enhancement suggestions for AI integration.
    """
    
    # n8n to DramatIQ node type mapping
    NODE_TYPE_MAPPING = {
        'n8n-nodes-base.httpRequest': NodeType.HTTP_REQUEST,
        'n8n-nodes-base.postgres': NodeType.DATABASE_QUERY,
        'n8n-nodes-base.mysql': NodeType.DATABASE_QUERY,
        'n8n-nodes-base.function': NodeType.TRANSFORM_DATA,
        'n8n-nodes-base.code': NodeType.TRANSFORM_DATA,
        'n8n-nodes-base.if': NodeType.CONDITIONAL,
        'n8n-nodes-base.switch': NodeType.CONDITIONAL,
        'n8n-nodes-base.splitInBatches': NodeType.LOOP,
        'n8n-nodes-base.webhook': NodeType.WEBHOOK_TRIGGER,
        'n8n-nodes-base.cron': NodeType.CRON_TRIGGER,
        'n8n-nodes-base.emailSend': NodeType.EMAIL,
        'n8n-nodes-base.readPdf': NodeType.FILE_OPERATIONS,
        'n8n-nodes-base.writeBinaryFile': NodeType.FILE_OPERATIONS,
    }
    
    def __init__(self):
        self.migration_stats = {
            'total_migrations': 0,
            'successful_migrations': 0,
            'ai_enhancements_suggested': 0
        }
    
    async def migrate_with_ai_enhancement(self, n8n_workflow: Union[str, Dict[str, Any]]) -> MigrationResult:
        """
        Migrate n8n workflow and enhance with AI capabilities.
        
        Args:
            n8n_workflow: n8n workflow JSON as string or dict
            
        Returns:
            MigrationResult with enhanced workflow and suggestions
        """
        try:
            # Parse n8n workflow
            if isinstance(n8n_workflow, str):
                workflow_data = json.loads(n8n_workflow)
            else:
                workflow_data = n8n_workflow
            
            # Initialize migration result
            result = MigrationResult(
                workflow_name=workflow_data.get('name', 'Unnamed Workflow'),
                status=MigrationStatus.FAILED,
                nodes_migrated=[],
                warnings=[],
                requires_manual_review=[]
            )
            
            # Migrate core workflow structure
            migration_result = await self._migrate_workflow(workflow_data)
            
            # Calculate compatibility score
            result.compatibility_score = self._calculate_compatibility_score(
                workflow_data, migration_result
            )
            
            # Generate AI enhancement suggestions
            if migration_result['migrated_workflow']:
                result.ai_enhancements = await self._suggest_ai_enhancements(
                    workflow_data, migration_result['migrated_workflow']
                )
                result.performance_improvements = self._calculate_performance_improvements(
                    workflow_data
                )
            
            # Update result with migration data
            result.status = migration_result['status']
            result.migrated_workflow = migration_result['migrated_workflow']
            result.nodes_migrated = migration_result['nodes_migrated']
            result.warnings = migration_result['warnings']
            result.requires_manual_review = migration_result['requires_manual_review']
            
            # Update statistics
            self.migration_stats['total_migrations'] += 1
            if result.status == MigrationStatus.SUCCESS:
                self.migration_stats['successful_migrations'] += 1
            if result.ai_enhancements:
                self.migration_stats['ai_enhancements_suggested'] += len(result.ai_enhancements)
            
            logger.info(f"Migration completed: {result.workflow_name} with score {result.compatibility_score}")
            
            return result
            
        except Exception as e:
            logger.error(f"Migration failed: {e}")
            return MigrationResult(
                workflow_name="Failed Migration",
                status=MigrationStatus.FAILED,
                warnings=[f"Migration error: {str(e)}"]
            )
    
    async def _migrate_workflow(self, n8n_workflow: Dict[str, Any]) -> Dict[str, Any]:
        """Migrate core n8n workflow structure to DramatIQ format."""
        
        migrated_nodes = []
        nodes_migrated = []
        warnings = []
        requires_manual_review = []
        
        # Convert each n8n node
        for n8n_node in n8n_workflow.get('nodes', []):
            try:
                converted_node = self._convert_n8n_node(n8n_node)
                migrated_nodes.append(converted_node)
                nodes_migrated.append(n8n_node.get('name', n8n_node.get('id', 'Unknown')))
                
            except UnsupportedNodeType as e:
                requires_manual_review.append({
                    'node_name': n8n_node.get('name', 'Unknown'),
                    'node_type': n8n_node.get('type', 'Unknown'),
                    'reason': str(e)
                })
                warnings.append(f"Unsupported node type: {n8n_node.get('type')}")
        
        # Convert connections
        connections_map = self._convert_n8n_connections(
            n8n_workflow.get('connections', {}), migrated_nodes
        )
        
        # Apply connections to nodes
        for node in migrated_nodes:
            if node.id in connections_map:
                node.connections = connections_map[node.id]
        
        # Create migrated workflow template
        if migrated_nodes:
            migrated_workflow = WorkflowTemplate(
                id=f"migrated_{n8n_workflow.get('id', 'workflow')}",
                name=f"Migrated: {n8n_workflow.get('name', 'Unnamed')}",
                description=f"Migrated from n8n: {n8n_workflow.get('description', '')}",
                nodes=migrated_nodes,
                trigger=self._extract_trigger_config(n8n_workflow),
                variables=n8n_workflow.get('staticData', {}),
                settings=self._extract_workflow_settings(n8n_workflow),
                tenant_id=""  # Will be set during execution
            )
            
            status = MigrationStatus.SUCCESS if not requires_manual_review else MigrationStatus.PARTIAL
        else:
            migrated_workflow = None
            status = MigrationStatus.FAILED
        
        return {
            'status': status,
            'migrated_workflow': migrated_workflow,
            'nodes_migrated': nodes_migrated,
            'warnings': warnings,
            'requires_manual_review': requires_manual_review
        }
    
    def _convert_n8n_node(self, n8n_node: Dict[str, Any]) -> WorkflowNode:
        """Convert individual n8n node to DramatIQ WorkflowNode."""
        
        node_type = n8n_node.get('type', '')
        
        # Check if node type is supported
        if node_type not in self.NODE_TYPE_MAPPING:
            raise UnsupportedNodeType(f"Node type {node_type} not supported")
        
        dramatiq_type = self.NODE_TYPE_MAPPING[node_type]
        
        # Convert parameters based on node type
        parameters = self._convert_node_parameters(n8n_node, dramatiq_type)
        
        # Extract retry policy
        retry_policy = None
        if n8n_node.get('retryOnFail', False):
            retry_policy = {
                'max_retries': n8n_node.get('maxTries', 3),
                'delay': 5.0  # Default delay
            }
        
        # Extract error handling
        error_handler = 'continue' if n8n_node.get('continueOnFail', False) else None
        
        # Extract position for UI representation
        position = None
        if 'position' in n8n_node:
            position = n8n_node['position']
        
        return WorkflowNode(
            id=n8n_node.get('id', n8n_node.get('name', f"node_{len(n8n_node)}")),
            type=dramatiq_type.value,
            name=n8n_node.get('name', f"Migrated {dramatiq_type.value}"),
            parameters=parameters,
            connections={},  # Will be filled by connection mapping
            retry_policy=retry_policy,
            error_handler=error_handler,
            position=position
        )
    
    def _convert_node_parameters(self, n8n_node: Dict[str, Any], dramatiq_type: NodeType) -> Dict[str, Any]:
        """Convert n8n node parameters to DramatIQ format."""
        
        n8n_params = n8n_node.get('parameters', {})
        
        if dramatiq_type == NodeType.HTTP_REQUEST:
            return {
                'method': n8n_params.get('method', 'GET'),
                'url': n8n_params.get('url', ''),
                'headers': n8n_params.get('headers', {}),
                'data': n8n_params.get('body', {}),
                'authentication': self._convert_auth_config(n8n_params.get('authentication', {}))
            }
        
        elif dramatiq_type == NodeType.DATABASE_QUERY:
            return {
                'query_type': n8n_params.get('operation', 'select').lower(),
                'query': n8n_params.get('query', ''),
                'connection_string': n8n_params.get('host', '') + '/' + n8n_params.get('database', '')
            }
        
        elif dramatiq_type == NodeType.TRANSFORM_DATA:
            if 'jsCode' in n8n_params:
                return {
                    'transform_type': 'python',
                    'transform_code': self._convert_js_to_python(n8n_params['jsCode'])
                }
            else:
                return {
                    'transform_type': 'jmespath',
                    'transform_code': n8n_params.get('expression', '.')
                }
        
        elif dramatiq_type == NodeType.CONDITIONAL:
            return {
                'conditions': self._convert_conditions(n8n_params.get('conditions', {}))
            }
        
        elif dramatiq_type == NodeType.EMAIL:
            return {
                'to': n8n_params.get('toEmail', '').split(','),
                'subject': n8n_params.get('subject', ''),
                'template': n8n_params.get('text', '') or n8n_params.get('html', ''),
                'template_variables': {}
            }
        
        else:
            # Return original parameters with warning
            return n8n_params
    
    def _convert_n8n_connections(self, n8n_connections: Dict, nodes: List[WorkflowNode]) -> Dict[str, Dict[str, List[str]]]:
        """Convert n8n connections to DramatIQ format."""
        
        connections_map = {}
        
        for source_node_name, outputs in n8n_connections.items():
            for output_name, connections in outputs.items():
                for connection in connections:
                    target_node_name = connection.get('node', '')
                    
                    # Find source and target nodes
                    source_node = next((n for n in nodes if n.name == source_node_name), None)
                    
                    if source_node:
                        if source_node.id not in connections_map:
                            connections_map[source_node.id] = {}
                        
                        if output_name not in connections_map[source_node.id]:
                            connections_map[source_node.id][output_name] = []
                        
                        connections_map[source_node.id][output_name].append(target_node_name)
        
        return connections_map
    
    async def _suggest_ai_enhancements(self, n8n_workflow: Dict[str, Any], migrated_workflow: WorkflowTemplate) -> List[Dict[str, Any]]:
        """Suggest AI enhancements for migrated workflow."""
        
        suggestions = []
        
        # Analyze workflow for AI enhancement opportunities
        if self._has_data_processing(n8n_workflow):
            suggestions.append({
                'type': 'rag_integration',
                'title': 'RAG-Enhanced Data Processing',
                'description': 'Replace data processing with AI-powered analysis using your existing RAG system',
                'benefit': 'Intelligent content understanding and contextual processing',
                'implementation': {
                    'new_node_type': 'rag_search',
                    'parameters': {
                        'query_type': 'contextual',
                        'similarity_threshold': 0.8
                    }
                }
            })
        
        # Detect conditional logic that could benefit from AI decision making
        if self._has_complex_conditions(n8n_workflow):
            suggestions.append({
                'type': 'agent_decision_making',
                'title': 'AI Agent Decision Making',
                'description': 'Replace rule-based logic with AI agent reasoning using LangGraph',
                'benefit': 'Adaptive decision making based on context and learning',
                'implementation': {
                    'new_node_type': 'agent_execution',
                    'parameters': {
                        'agent_type': 'decision_agent',
                        'context_sources': ['workflow_history', 'external_data']
                    }
                }
            })
        
        # Identify workflow patterns that could benefit from knowledge graph integration
        if self._has_entity_relationships(n8n_workflow):
            suggestions.append({
                'type': 'knowledge_graph_enhancement',
                'title': 'Knowledge Graph Integration',
                'description': 'Enhance workflow with entity relationship understanding',
                'benefit': 'Cross-document connections and intelligent entity linking',
                'implementation': {
                    'enhancement': 'Add knowledge graph traversal to existing nodes',
                    'additional_context': 'Entity-based context expansion'
                }
            })
        
        # Suggest performance optimizations
        if len(n8n_workflow.get('nodes', [])) > 10:
            suggestions.append({
                'type': 'performance_optimization',
                'title': 'Parallel Execution Optimization',
                'description': 'Leverage DramatIQ\'s parallel execution capabilities',
                'benefit': '10x+ performance improvement over sequential n8n execution',
                'implementation': {
                    'optimization': 'Automatic parallel node execution',
                    'worker_pools': 'Utilize specialized worker pools for different node types'
                }
            })
        
        return suggestions
    
    def _calculate_compatibility_score(self, n8n_workflow: Dict[str, Any], migration_result: Dict[str, Any]) -> float:
        """Calculate migration compatibility score (0.0 to 1.0)."""
        
        total_nodes = len(n8n_workflow.get('nodes', []))
        if total_nodes == 0:
            return 0.0
        
        migrated_nodes = len(migration_result.get('nodes_migrated', []))
        manual_review_nodes = len(migration_result.get('requires_manual_review', []))
        
        # Base score from successfully migrated nodes
        base_score = migrated_nodes / total_nodes
        
        # Penalty for nodes requiring manual review
        manual_penalty = (manual_review_nodes / total_nodes) * 0.3
        
        # Bonus for AI enhancement opportunities
        if migration_result.get('migrated_workflow'):
            ai_bonus = 0.1  # 10% bonus for AI enhancement potential
        else:
            ai_bonus = 0.0
        
        final_score = min(1.0, base_score - manual_penalty + ai_bonus)
        return round(final_score, 2)
    
    def _calculate_performance_improvements(self, n8n_workflow: Dict[str, Any]) -> Dict[str, Any]:
        """Calculate expected performance improvements."""
        
        node_count = len(n8n_workflow.get('nodes', []))
        
        # Estimate n8n performance
        n8n_estimated_time = node_count * 0.2  # 200ms per node average
        n8n_throughput = 300  # workflows per minute
        
        # Estimate DramatIQ performance
        dramatiq_estimated_time = node_count * 0.01 + 0.1  # 10ms per node + 100ms setup
        dramatiq_throughput = 8000  # workflows per minute
        
        return {
            'execution_time_improvement': {
                'n8n_estimated_seconds': n8n_estimated_time,
                'dramatiq_estimated_seconds': dramatiq_estimated_time,
                'improvement_factor': round(n8n_estimated_time / dramatiq_estimated_time, 1)
            },
            'throughput_improvement': {
                'n8n_workflows_per_minute': n8n_throughput,
                'dramatiq_workflows_per_minute': dramatiq_throughput,
                'improvement_factor': round(dramatiq_throughput / n8n_throughput, 1)
            },
            'resource_efficiency': {
                'n8n_memory_per_instance': '500MB-2GB',
                'dramatiq_memory_per_worker': '50-200MB',
                'efficiency_improvement': '75-90% reduction'
            },
            'scalability': {
                'n8n_scaling': 'Vertical only',
                'dramatiq_scaling': 'Linear horizontal',
                'concurrent_executions': 'From 10-50 to 1000+'
            }
        }
    
    def _has_data_processing(self, workflow: Dict[str, Any]) -> bool:
        """Check if workflow has data processing nodes that could benefit from RAG."""
        data_processing_types = [
            'n8n-nodes-base.function',
            'n8n-nodes-base.code',
            'n8n-nodes-base.set',
            'n8n-nodes-base.merge'
        ]
        
        for node in workflow.get('nodes', []):
            if node.get('type') in data_processing_types:
                return True
        return False
    
    def _has_complex_conditions(self, workflow: Dict[str, Any]) -> bool:
        """Check if workflow has complex conditional logic."""
        conditional_types = [
            'n8n-nodes-base.if',
            'n8n-nodes-base.switch'
        ]
        
        complex_conditions = 0
        for node in workflow.get('nodes', []):
            if node.get('type') in conditional_types:
                conditions = node.get('parameters', {}).get('conditions', {})
                if len(conditions) > 2:  # Complex if multiple conditions
                    complex_conditions += 1
        
        return complex_conditions > 1
    
    def _has_entity_relationships(self, workflow: Dict[str, Any]) -> bool:
        """Check if workflow processes entities that could benefit from knowledge graph."""
        # Simple heuristic: if workflow has database nodes or API calls, likely processing entities
        entity_types = [
            'n8n-nodes-base.postgres',
            'n8n-nodes-base.mysql',
            'n8n-nodes-base.httpRequest'
        ]
        
        entity_nodes = sum(1 for node in workflow.get('nodes', []) if node.get('type') in entity_types)
        return entity_nodes >= 2  # Multiple data sources suggest entity relationships
    
    def _extract_trigger_config(self, n8n_workflow: Dict[str, Any]) -> Dict[str, Any]:
        """Extract trigger configuration from n8n workflow."""
        # Find trigger nodes (webhooks, cron, etc.)
        for node in n8n_workflow.get('nodes', []):
            node_type = node.get('type', '')
            if 'webhook' in node_type.lower():
                return {
                    'type': 'webhook',
                    'path': node.get('parameters', {}).get('path', '/webhook'),
                    'method': node.get('parameters', {}).get('httpMethod', 'POST')
                }
            elif 'cron' in node_type.lower() or 'schedule' in node_type.lower():
                return {
                    'type': 'cron',
                    'expression': node.get('parameters', {}).get('rule', '0 0 * * *')
                }
        
        return {'type': 'manual'}
    
    def _extract_workflow_settings(self, n8n_workflow: Dict[str, Any]) -> Dict[str, Any]:
        """Extract workflow settings from n8n format."""
        return {
            'timeout': n8n_workflow.get('settings', {}).get('executionTimeout', 300),
            'error_workflow': n8n_workflow.get('settings', {}).get('errorWorkflow'),
            'timezone': n8n_workflow.get('timezone', 'UTC')
        }
    
    def _convert_auth_config(self, n8n_auth: Dict[str, Any]) -> Dict[str, Any]:
        """Convert n8n authentication config to DramatIQ format."""
        if not n8n_auth:
            return {}
        
        auth_type = n8n_auth.get('type', 'none')
        
        if auth_type == 'bearer':
            return {
                'type': 'bearer_token',
                'token': n8n_auth.get('token', '')
            }
        elif auth_type == 'headerAuth':
            return {
                'type': 'api_key',
                'key': n8n_auth.get('value', ''),
                'key_name': n8n_auth.get('name', 'X-API-Key')
            }
        
        return n8n_auth
    
    def _convert_conditions(self, n8n_conditions: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Convert n8n conditions to DramatIQ format."""
        conditions = []
        
        for condition in n8n_conditions.get('conditions', []):
            conditions.append({
                'left_value': condition.get('leftValue', ''),
                'operator': condition.get('operation', 'equals'),
                'right_value': condition.get('rightValue', ''),
                'next_nodes': []  # Will be filled by connection mapping
            })
        
        return conditions
    
    def _convert_js_to_python(self, js_code: str) -> str:
        """Basic JavaScript to Python conversion for function nodes."""
        # This is a simplified conversion - real implementation would need proper JS-to-Python transpilation
        python_code = js_code
        
        # Basic replacements
        replacements = [
            ('items[0].json', 'input_data'),
            ('return ', 'output = '),
            ('console.log', 'print'),
            ('let ', ''),
            ('const ', ''),
            ('var ', ''),
            (';', ''),
        ]
        
        for js_pattern, py_replacement in replacements:
            python_code = python_code.replace(js_pattern, py_replacement)
        
        return python_code

# Global migration service instance
_migration_service = None

def get_migration_service() -> N8nMigrationService:
    """Get the global migration service instance."""
    global _migration_service
    if _migration_service is None:
        _migration_service = N8nMigrationService()
    return _migration_service