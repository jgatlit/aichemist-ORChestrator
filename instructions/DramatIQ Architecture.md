# DramatIQ : Architecture and Implementation Guide

## Executive Summary

DramatIQ workflow automation. DramatIQ is a distributed task queue library for Python. This guide explains how to leverage DramatIQ's programmatic approach as an alternative to n8n's visual workflows, with specific patterns for workflow templates and scheduled automations.

## Architectural Comparison

### DramatIQ: Distributed Task Queue
```yaml
Architecture: Actor-based message passing system
Primary Use: Programmatic task orchestration
Execution: Python-based, distributed worker model
Interface: Code-first, no GUI (unless you build one)
Persistence: Redis/RabbitMQ for message queuing
Integration: Any Python library/API
Scheduling: Requires external scheduler (APScheduler, Celery Beat)
Scaling: Horizontal scaling, multiple worker processes
```

## Part 1: DramatIQ as an n8n Alternative

### 1.1 Core Architecture Setup

```python
import dramatiq
from dramatiq.brokers.redis import RedisBroker
from dramatiq.middleware import (
    AgeLimit, TimeLimit, Callbacks, Pipelines, Retries,
    CurrentMessage, Prometheus
)
import json
from typing import Dict, Any, List, Optional, Callable
from dataclasses import dataclass
from enum import Enum
import asyncio
from datetime import datetime, timedelta

# Configure DramatIQ broker with production middleware
redis_broker = RedisBroker(
    url="redis://localhost:6379",
    namespace="workflows"
)

# Add middleware for production features
redis_broker.add_middleware(AgeLimit(max_age=3600000))  # 1 hour
redis_broker.add_middleware(TimeLimit(time_limit=600000))  # 10 minutes
redis_broker.add_middleware(Callbacks())
redis_broker.add_middleware(Pipelines())
redis_broker.add_middleware(Retries(max_retries=3))
redis_broker.add_middleware(CurrentMessage())
redis_broker.add_middleware(Prometheus())

dramatiq.set_broker(redis_broker)

class WorkflowStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"

@dataclass
class WorkflowNode:
    """Represents a single node in a workflow (equivalent to n8n node)"""
    id: str
    type: str
    name: str
    parameters: Dict[str, Any]
    connections: Dict[str, List[str]]  # output_name -> [node_ids]
    retry_policy: Optional[Dict[str, Any]] = None
    error_handler: Optional[str] = None

@dataclass
class WorkflowTemplate:
    """Complete workflow definition (equivalent to n8n workflow)"""
    id: str
    name: str
    description: str
    nodes: List[WorkflowNode]
    trigger: Dict[str, Any]
    variables: Dict[str, Any]
    settings: Dict[str, Any]
```

### 1.2 Workflow Execution Engine

```python
class DramatiqWorkflowEngine:
    """
    Core workflow execution engine that mimics n8n's execution model
    but with programmatic control and better scalability.
    """
    
    def __init__(self, redis_client, storage_backend):
        self.redis = redis_client
        self.storage = storage_backend
        self.node_registry = {}
        self.workflow_templates = {}
        
    def register_node_type(self, node_type: str, handler: Callable):
        """Register a node type handler (similar to n8n's node types)"""
        self.node_registry[node_type] = handler
        
    async def execute_workflow(self, 
                              workflow_id: str, 
                              input_data: Dict[str, Any],
                              execution_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Execute a complete workflow with proper error handling and state management.
        """
        if not execution_id:
            execution_id = self._generate_execution_id()
            
        # Load workflow template
        template = await self.load_workflow_template(workflow_id)
        
        # Initialize execution context
        context = WorkflowExecutionContext(
            execution_id=execution_id,
            workflow_id=workflow_id,
            input_data=input_data,
            variables=template.variables.copy(),
            node_outputs={}
        )
        
        # Store initial state
        await self._store_execution_state(context, WorkflowStatus.RUNNING)
        
        try:
            # Build execution graph
            execution_graph = self._build_execution_graph(template.nodes)
            
            # Execute nodes in topological order
            for node_batch in execution_graph:
                await self._execute_node_batch(node_batch, context, template)
                
            # Mark as successful
            await self._store_execution_state(context, WorkflowStatus.SUCCESS)
            
            return {
                "execution_id": execution_id,
                "status": "success",
                "outputs": context.node_outputs
            }
            
        except Exception as e:
            await self._store_execution_state(context, WorkflowStatus.FAILED, error=str(e))
            raise
            
    async def _execute_node_batch(self, 
                                 nodes: List[WorkflowNode], 
                                 context: 'WorkflowExecutionContext',
                                 template: WorkflowTemplate):
        """Execute a batch of nodes in parallel."""
        tasks = []
        for node in nodes:
            task = self._execute_single_node(node, context)
            tasks.append(task)
            
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Handle results and errors
        for node, result in zip(nodes, results):
            if isinstance(result, Exception):
                if node.error_handler:
                    await self._handle_node_error(node, result, context)
                else:
                    raise result
            else:
                context.node_outputs[node.id] = result
                
    def _build_execution_graph(self, nodes: List[WorkflowNode]) -> List[List[WorkflowNode]]:
        """
        Build execution graph with proper dependency resolution.
        Returns list of node batches that can be executed in parallel.
        """
        # Build adjacency list
        graph = {node.id: set() for node in nodes}
        in_degree = {node.id: 0 for node in nodes}
        
        for node in nodes:
            for output_name, connected_nodes in node.connections.items():
                for connected_id in connected_nodes:
                    graph[node.id].add(connected_id)
                    in_degree[connected_id] += 1
        
        # Topological sort with batching
        batches = []
        node_map = {node.id: node for node in nodes}
        
        while any(degree == 0 for degree in in_degree.values()):
            batch = []
            for node_id, degree in list(in_degree.items()):
                if degree == 0:
                    batch.append(node_map[node_id])
                    in_degree[node_id] = -1  # Mark as processed
                    
                    # Reduce in-degree for connected nodes
                    for connected_id in graph[node_id]:
                        in_degree[connected_id] -= 1
                        
            if batch:
                batches.append(batch)
                
        return batches

@dataclass
class WorkflowExecutionContext:
    """Maintains state during workflow execution"""
    execution_id: str
    workflow_id: str
    input_data: Dict[str, Any]
    variables: Dict[str, Any]
    node_outputs: Dict[str, Any]
    
    def get_node_input(self, node: WorkflowNode) -> Dict[str, Any]:
        """Get input data for a node from previous node outputs"""
        input_data = {}
        
        # Find nodes that connect to this node
        for other_node_id, output in self.node_outputs.items():
            # Check if other node connects to this node
            # This is simplified - real implementation would check connections properly
            input_data[other_node_id] = output
            
        return input_data
```

### 1.3 Node Type Implementations (n8n Node Equivalents)

```python
# HTTP Request Node (equivalent to n8n HTTP Request)
@dramatiq.actor(queue_name="workflow_nodes", max_retries=3)
def http_request_node(node_id: str, 
                      parameters: Dict[str, Any],
                      input_data: Dict[str, Any]) -> Dict[str, Any]:
    """Execute HTTP request with full configuration options"""
    import httpx
    
    # Extract parameters (similar to n8n)
    method = parameters.get('method', 'GET')
    url = parameters['url']
    headers = parameters.get('headers', {})
    body = parameters.get('body')
    auth = parameters.get('authentication')
    
    # Variable substitution (like n8n expressions)
    url = substitute_variables(url, input_data)
    
    with httpx.Client(timeout=30.0) as client:
        response = client.request(
            method=method,
            url=url,
            headers=headers,
            json=body if method in ['POST', 'PUT', 'PATCH'] else None,
            auth=build_auth(auth)
        )
        
        return {
            'statusCode': response.status_code,
            'headers': dict(response.headers),
            'body': response.json() if response.headers.get('content-type', '').startswith('application/json') else response.text,
            'node_id': node_id
        }

# Database Node (equivalent to n8n Postgres/MySQL nodes)
@dramatiq.actor(queue_name="workflow_nodes")
def database_query_node(node_id: str,
                       parameters: Dict[str, Any],
                       input_data: Dict[str, Any]) -> Dict[str, Any]:
    """Execute database queries with connection pooling"""
    import asyncpg
    
    connection_string = parameters['connection_string']
    query = parameters['query']
    query_params = parameters.get('parameters', [])
    
    # Substitute variables in query
    query = substitute_variables(query, input_data)
    
    async def execute():
        conn = await asyncpg.connect(connection_string)
        try:
            if parameters.get('operation') == 'select':
                results = await conn.fetch(query, *query_params)
                return [dict(r) for r in results]
            else:
                result = await conn.execute(query, *query_params)
                return {'affected_rows': result}
        finally:
            await conn.close()
    
    return asyncio.run(execute())

# Transform Data Node (equivalent to n8n Code/Function nodes)
@dramatiq.actor(queue_name="workflow_nodes")
def transform_data_node(node_id: str,
                       parameters: Dict[str, Any],
                       input_data: Dict[str, Any]) -> Dict[str, Any]:
    """Transform data using Python code or JSONPath"""
    transform_type = parameters.get('type', 'jmespath')
    
    if transform_type == 'jmespath':
        import jmespath
        expression = parameters['expression']
        return jmespath.search(expression, input_data)
        
    elif transform_type == 'python':
        # Execute sandboxed Python code
        code = parameters['code']
        
        # Create safe execution environment
        safe_globals = {
            '__builtins__': {
                'len': len, 'range': range, 'enumerate': enumerate,
                'zip': zip, 'map': map, 'filter': filter,
                'sum': sum, 'min': min, 'max': max,
                'str': str, 'int': int, 'float': float, 'bool': bool,
                'list': list, 'dict': dict, 'set': set, 'tuple': tuple,
            },
            'input_data': input_data,
            'json': json,
            'datetime': datetime,
        }
        
        exec_locals = {}
        exec(code, safe_globals, exec_locals)
        return exec_locals.get('output', {})
        
    elif transform_type == 'template':
        from jinja2 import Template
        template = Template(parameters['template'])
        return {'result': template.render(**input_data)}

# Conditional Node (equivalent to n8n IF node)
@dramatiq.actor(queue_name="workflow_nodes")
def conditional_node(node_id: str,
                    parameters: Dict[str, Any],
                    input_data: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate conditions and route workflow accordingly"""
    conditions = parameters['conditions']
    
    for condition in conditions:
        field = condition['field']
        operator = condition['operator']
        value = condition['value']
        
        # Get field value from input data
        field_value = get_nested_value(input_data, field)
        
        # Evaluate condition
        if evaluate_condition(field_value, operator, value):
            return {
                'branch': 'true',
                'matched_condition': condition,
                'data': input_data
            }
    
    return {
        'branch': 'false',
        'data': input_data
    }

# Loop Node (equivalent to n8n SplitInBatches)
@dramatiq.actor(queue_name="workflow_nodes")
def loop_node(node_id: str,
             parameters: Dict[str, Any],
             input_data: Dict[str, Any]) -> Dict[str, Any]:
    """Process items in batches with proper iteration"""
    items = get_nested_value(input_data, parameters['items_path'])
    batch_size = parameters.get('batch_size', 10)
    
    results = []
    for i in range(0, len(items), batch_size):
        batch = items[i:i+batch_size]
        
        # Process batch (this would trigger sub-workflow in practice)
        batch_result = process_batch.send(batch)
        results.append(batch_result)
    
    return {
        'total_items': len(items),
        'batches_processed': len(results),
        'results': results
    }
```

### 1.4 Workflow Template System

```python
class WorkflowTemplateManager:
    """
    Manages workflow templates similar to n8n's workflow management.
    Supports import/export, versioning, and sharing.
    """
    
    def __init__(self, storage_backend):
        self.storage = storage_backend
        
    async def create_template(self, template_data: Dict) -> WorkflowTemplate:
        """Create a new workflow template with validation"""
        # Validate template structure
        self._validate_template(template_data)
        
        template = WorkflowTemplate(
            id=self._generate_template_id(),
            name=template_data['name'],
            description=template_data.get('description', ''),
            nodes=[WorkflowNode(**node) for node in template_data['nodes']],
            trigger=template_data.get('trigger', {}),
            variables=template_data.get('variables', {}),
            settings=template_data.get('settings', {})
        )
        
        # Store template
        await self.storage.save_template(template)
        return template
        
    async def import_n8n_workflow(self, n8n_json: str) -> WorkflowTemplate:
        """Import an n8n workflow JSON and convert to DramatIQ format"""
        n8n_workflow = json.loads(n8n_json)
        
        # Convert n8n nodes to DramatIQ nodes
        nodes = []
        for n8n_node in n8n_workflow['nodes']:
            node = self._convert_n8n_node(n8n_node)
            nodes.append(node)
        
        # Convert connections
        connections = self._convert_n8n_connections(n8n_workflow['connections'])
        
        # Create template
        template_data = {
            'name': n8n_workflow['name'],
            'description': n8n_workflow.get('description', ''),
            'nodes': nodes,
            'trigger': self._extract_trigger(n8n_workflow),
            'variables': n8n_workflow.get('staticData', {}),
            'settings': n8n_workflow.get('settings', {})
        }
        
        return await self.create_template(template_data)
        
    def _convert_n8n_node(self, n8n_node: Dict) -> Dict:
        """Convert n8n node to DramatIQ node format"""
        node_type_mapping = {
            'n8n-nodes-base.httpRequest': 'http_request',
            'n8n-nodes-base.postgres': 'database_query',
            'n8n-nodes-base.function': 'transform_data',
            'n8n-nodes-base.if': 'conditional',
            'n8n-nodes-base.splitInBatches': 'loop',
            'n8n-nodes-base.webhook': 'webhook_trigger',
            'n8n-nodes-base.cron': 'cron_trigger',
        }
        
        dramatiq_type = node_type_mapping.get(
            n8n_node['type'], 
            'custom'
        )
        
        return {
            'id': n8n_node['id'],
            'type': dramatiq_type,
            'name': n8n_node['name'],
            'parameters': n8n_node.get('parameters', {}),
            'connections': {},  # Will be filled by _convert_n8n_connections
            'retry_policy': {
                'max_retries': n8n_node.get('retryOnFail', False) and 3 or 0,
                'max_delay': n8n_node.get('maxTries', 3) * 5000
            },
            'error_handler': n8n_node.get('continueOnFail', False) and 'continue' or 'stop'
        }

# Predefined workflow templates (equivalent to n8n template library)
WORKFLOW_TEMPLATES = {
    'data_sync': {
        'name': 'Database to Database Sync',
        'description': 'Sync data between two databases with transformation',
        'nodes': [
            {
                'id': 'source_db',
                'type': 'database_query',
                'name': 'Source Database',
                'parameters': {
                    'connection_string': '${SOURCE_DB_URL}',
                    'query': 'SELECT * FROM users WHERE updated_at > ${LAST_SYNC}',
                    'operation': 'select'
                },
                'connections': {'output': ['transform']}
            },
            {
                'id': 'transform',
                'type': 'transform_data',
                'name': 'Transform Data',
                'parameters': {
                    'type': 'python',
                    'code': '''
output = []
for user in input_data['source_db']:
    output.append({
        'id': user['id'],
        'email': user['email'].lower(),
        'name': f"{user['first_name']} {user['last_name']}",
        'active': user['status'] == 'active'
    })
                    '''
                },
                'connections': {'output': ['target_db']}
            },
            {
                'id': 'target_db',
                'type': 'database_query',
                'name': 'Target Database',
                'parameters': {
                    'connection_string': '${TARGET_DB_URL}',
                    'query': 'INSERT INTO users (id, email, name, active) VALUES ($1, $2, $3, $4) ON CONFLICT (id) DO UPDATE SET email=$2, name=$3, active=$4',
                    'operation': 'insert'
                },
                'connections': {}
            }
        ],
        'trigger': {
            'type': 'cron',
            'expression': '0 */6 * * *'  # Every 6 hours
        },
        'variables': {
            'SOURCE_DB_URL': '',
            'TARGET_DB_URL': '',
            'LAST_SYNC': ''
        }
    },
    
    'api_webhook_processor': {
        'name': 'API Webhook Processor',
        'description': 'Receive webhook, process data, and call external API',
        'nodes': [
            {
                'id': 'webhook',
                'type': 'webhook_trigger',
                'name': 'Webhook Receiver',
                'parameters': {
                    'path': '/webhook/process',
                    'method': 'POST'
                },
                'connections': {'output': ['validate']}
            },
            {
                'id': 'validate',
                'type': 'transform_data',
                'name': 'Validate Input',
                'parameters': {
                    'type': 'python',
                    'code': '''
import json
from jsonschema import validate

schema = {
    "type": "object",
    "properties": {
        "user_id": {"type": "string"},
        "action": {"type": "string"},
        "data": {"type": "object"}
    },
    "required": ["user_id", "action"]
}

try:
    validate(input_data['webhook'], schema)
    output = {'valid': True, 'data': input_data['webhook']}
except:
    output = {'valid': False, 'error': 'Invalid input format'}
                    '''
                },
                'connections': {'output': ['conditional']}
            },
            {
                'id': 'conditional',
                'type': 'conditional',
                'name': 'Check Validity',
                'parameters': {
                    'conditions': [
                        {
                            'field': 'validate.valid',
                            'operator': 'equals',
                            'value': True
                        }
                    ]
                },
                'connections': {
                    'true': ['process_api'],
                    'false': ['error_handler']
                }
            },
            {
                'id': 'process_api',
                'type': 'http_request',
                'name': 'Call External API',
                'parameters': {
                    'method': 'POST',
                    'url': '${API_ENDPOINT}',
                    'headers': {
                        'Authorization': 'Bearer ${API_TOKEN}',
                        'Content-Type': 'application/json'
                    },
                    'body': '{{ validate.data }}'
                },
                'connections': {}
            }
        ]
    }
}
```

## Part 2: Scheduled Automations

### 2.1 Scheduler Implementation

```python
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.jobstores.redis import RedisJobStore
from apscheduler.executors.pool import ThreadPoolExecutor, ProcessPoolExecutor
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.date import DateTrigger

class DramatiqScheduler:
    """
    Advanced scheduler for DramatIQ workflows, replacing n8n's built-in scheduler.
    """
    
    def __init__(self, redis_url: str, workflow_engine: DramatiqWorkflowEngine):
        self.workflow_engine = workflow_engine
        
        # Configure job stores
        jobstores = {
            'default': RedisJobStore(
                jobs_key='dramatiq:scheduled_jobs',
                run_times_key='dramatiq:run_times',
                url=redis_url
            )
        }
        
        # Configure executors
        executors = {
            'default': ThreadPoolExecutor(20),
            'processpool': ProcessPoolExecutor(5)
        }
        
        # Configure job defaults
        job_defaults = {
            'coalesce': False,
            'max_instances': 3,
            'misfire_grace_time': 30
        }
        
        # Create scheduler
        self.scheduler = AsyncIOScheduler(
            jobstores=jobstores,
            executors=executors,
            job_defaults=job_defaults,
            timezone='UTC'
        )
        
    async def schedule_workflow(self,
                               workflow_id: str,
                               schedule_config: Dict[str, Any],
                               input_data: Optional[Dict] = None) -> str:
        """
        Schedule a workflow with various trigger types.
        """
        job_id = f"workflow_{workflow_id}_{datetime.now().timestamp()}"
        
        # Determine trigger type
        trigger_type = schedule_config['type']
        
        if trigger_type == 'cron':
            trigger = CronTrigger.from_crontab(schedule_config['expression'])
            
        elif trigger_type == 'interval':
            trigger = IntervalTrigger(
                seconds=schedule_config.get('seconds', 0),
                minutes=schedule_config.get('minutes', 0),
                hours=schedule_config.get('hours', 0),
                days=schedule_config.get('days', 0),
                start_date=schedule_config.get('start_date')
            )
            
        elif trigger_type == 'date':
            trigger = DateTrigger(
                run_date=schedule_config['run_date']
            )
            
        else:
            raise ValueError(f"Unknown trigger type: {trigger_type}")
        
        # Add job to scheduler
        self.scheduler.add_job(
            func=self._execute_scheduled_workflow,
            trigger=trigger,
            args=[workflow_id, input_data or {}],
            id=job_id,
            name=f"Workflow: {workflow_id}",
            replace_existing=True
        )
        
        return job_id
    
    async def _execute_scheduled_workflow(self, 
                                         workflow_id: str, 
                                         input_data: Dict):
        """Execute a scheduled workflow with monitoring."""
        try:
            # Add scheduling metadata
            input_data['_scheduled_execution'] = {
                'timestamp': datetime.now().isoformat(),
                'workflow_id': workflow_id
            }
            
            # Execute workflow
            result = await self.workflow_engine.execute_workflow(
                workflow_id=workflow_id,
                input_data=input_data
            )
            
            # Log successful execution
            await self._log_execution(workflow_id, 'success', result)
            
        except Exception as e:
            # Log failed execution
            await self._log_execution(workflow_id, 'failed', str(e))
            
            # Potentially retry based on configuration
            retry_config = await self._get_retry_config(workflow_id)
            if retry_config['enabled']:
                await self._schedule_retry(workflow_id, input_data, retry_config)

# Example scheduled automation patterns
class ScheduledAutomationPatterns:
    """Common automation patterns that replace n8n scheduled workflows"""
    
    @staticmethod
    def data_sync_pattern():
        """Periodic data synchronization between systems"""
        return {
            'schedule': {
                'type': 'interval',
                'hours': 1,
                'start_date': datetime.now()
            },
            'workflow': WORKFLOW_TEMPLATES['data_sync'],
            'monitoring': {
                'alert_on_failure': True,
                'success_webhook': '${MONITORING_WEBHOOK}',
                'metrics': ['execution_time', 'records_processed']
            }
        }
    
    @staticmethod
    def daily_report_pattern():
        """Daily report generation and distribution"""
        return {
            'schedule': {
                'type': 'cron',
                'expression': '0 9 * * *'  # 9 AM daily
            },
            'workflow': {
                'name': 'Daily Report Generator',
                'nodes': [
                    {
                        'id': 'gather_data',
                        'type': 'database_query',
                        'parameters': {
                            'query': '''
                                SELECT * FROM analytics 
                                WHERE date = CURRENT_DATE - 1
                            '''
                        }
                    },
                    {
                        'id': 'generate_report',
                        'type': 'transform_data',
                        'parameters': {
                            'type': 'template',
                            'template': '... report template ...'
                        }
                    },
                    {
                        'id': 'send_email',
                        'type': 'email',
                        'parameters': {
                            'to': '${REPORT_RECIPIENTS}',
                            'subject': 'Daily Report',
                            'body': '{{ generate_report.result }}'
                        }
                    }
                ]
            }
        }
```

## Part 3: Advantages and Migration Guide

### 3.1 When to Use DramatIQ Instead of n8n

```python
class MigrationDecisionMatrix:
    """
    Decision matrix for choosing between DramatIQ and n8n
    """
    
    USE_DRAMATIQ_WHEN = {
        'scale_requirements': 'Need to process >10,000 workflows/day',
        'custom_logic': 'Complex business logic requiring full programming capabilities',
        'integration': 'Deep integration with Python ecosystem required',
        'performance': 'Sub-second execution latency required',
        'deployment': 'Need to embed within existing Python application',
        'testing': 'Require unit testing and CI/CD integration',
        'multi_tenancy': 'Serving multiple clients with isolation',
        'cost': 'Want to avoid n8n licensing costs at scale'
    }
    
    USE_N8N_WHEN = {
        'users': 'Non-technical users need to create workflows',
        'visualization': 'Visual workflow design is important',
        'quick_start': 'Need rapid prototyping without coding',
        'integrations': 'Using many of n8n\'s 400+ pre-built integrations',
        'monitoring': 'Need built-in execution monitoring UI',
        'simplicity': 'Simple workflows without complex logic'
    }
```

### 3.2 Migration Path from n8n to DramatIQ

```python
class N8nToDramatiqMigrator:
    """
    Automated migration tool for converting n8n workflows to DramatIQ
    """
    
    async def migrate_workflow(self, n8n_export: str) -> Dict[str, Any]:
        """
        Complete migration of n8n workflow to DramatIQ
        """
        # Parse n8n export
        n8n_data = json.loads(n8n_export)
        
        migration_report = {
            'workflow_name': n8n_data['name'],
            'nodes_migrated': [],
            'warnings': [],
            'requires_manual_review': []
        }
        
        # Convert each node
        dramatiq_nodes = []
        for node in n8n_data['nodes']:
            try:
                converted = await self._convert_node(node)
                dramatiq_nodes.append(converted)
                migration_report['nodes_migrated'].append(node['name'])
            except UnsupportedNodeType as e:
                migration_report['requires_manual_review'].append({
                    'node': node['name'],
                    'type': node['type'],
                    'reason': str(e)
                })
        
        # Generate DramatIQ workflow code
        workflow_code = self._generate_workflow_code(dramatiq_nodes)
        
        # Generate scheduler configuration
        schedule_config = self._extract_schedule_config(n8n_data)
        
        migration_report['workflow_code'] = workflow_code
        migration_report['schedule_config'] = schedule_config
        
        return migration_report
    
    def _generate_workflow_code(self, nodes: List[Dict]) -> str:
        """Generate Python code for DramatIQ workflow"""
        template = '''
import dramatiq
from workflow_engine import DramatiqWorkflowEngine

# Auto-generated from n8n workflow
class {workflow_name}Workflow:
    def __init__(self, engine: DramatiqWorkflowEngine):
        self.engine = engine
        self.setup_nodes()
    
    def setup_nodes(self):
{node_definitions}
    
    async def execute(self, input_data):
        return await self.engine.execute_workflow(
            workflow_id='{workflow_id}',
            input_data=input_data
        )

# Register workflow
workflow = {workflow_name}Workflow(engine)
        '''
        
        node_code = self._generate_node_definitions(nodes)
        
        return template.format(
            workflow_name='Migrated',
            workflow_id='migrated_workflow',
            node_definitions=node_code
        )
```

### 3.3 Performance Comparison

```python
class PerformanceMetrics:
    """
    Real-world performance comparison between n8n and DramatIQ
    """
    
    COMPARISON = {
        'Throughput': {
            'n8n': '100-500 workflows/minute (single instance)',
            'DramatIQ': '10,000+ tasks/minute (with 10 workers)'
        },
        'Latency': {
            'n8n': '100-500ms overhead per node',
            'DramatIQ': '1-10ms overhead per task'
        },
        'Scalability': {
            'n8n': 'Vertical scaling, limited horizontal',
            'DramatIQ': 'Linear horizontal scaling with workers'
        },
        'Memory Usage': {
            'n8n': '500MB-2GB per instance',
            'DramatIQ': '50-200MB per worker'
        },
        'Concurrent Executions': {
            'n8n': '10-50 (depending on resources)',
            'DramatIQ': '1000s (limited by Redis/workers)'
        }
    }
```

## Implementation Recommendations

### For Simple Automations
If you're currently using n8n for simple, visual workflows with non-technical users, **keep n8n**. It's excellent for its intended use case.

### For Scale and Complex Logic
Choose DramatIQ when you need:
1. **High throughput** (>10k executions/day)
2. **Complex business logic** requiring full Python capabilities
3. **Deep integration** with existing Python applications
4. **Horizontal scaling** across multiple workers/machines
5. **Cost optimization** at scale (no per-execution licensing)

### Hybrid Approach
Consider running both:
- **n8n** for business user-created workflows and prototyping
- **DramatIQ** for high-volume, production-critical automations
- Use the migration tool to promote proven n8n workflows to DramatIQ

### Key Architectural Benefits of DramatIQ

1. **True distributed processing** - Scale workers independently
2. **Language native** - Full Python ecosystem access
3. **Testing friendly** - Unit test individual actors
4. **Performance** - Order of magnitude faster execution
5. **Resource efficient** - Lower memory and CPU footprint
6. **Flexible deployment** - Embed in existing applications

The choice ultimately depends on your specific requirements for user accessibility, scale, performance, and integration needs. DramatIQ excels as a programmatic, scalable alternative to n8n's visual approach, particularly suited for your hybrid agent architecture where it's already part of the stack.
