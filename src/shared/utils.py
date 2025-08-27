"""
Shared utility functions for the Hybrid AI Agent Platform.
"""
import hashlib
import uuid
from typing import Any, Dict, List, Optional, Union
from datetime import datetime, timezone
import json

import asyncio
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type


def generate_id() -> str:
    """Generate a unique ID."""
    return str(uuid.uuid4())


def generate_short_id() -> str:
    """Generate a short unique ID (8 characters)."""
    return str(uuid.uuid4()).split('-')[0]


def generate_chunk_id(tenant_id: str, project_id: str, content: str, index: int) -> str:
    """Generate deterministic chunk ID for deduplication."""
    content_hash = hashlib.md5(content.encode()).hexdigest()
    return f"{tenant_id}_{project_id}_{content_hash}_{index}"


def generate_content_hash(content: str) -> str:
    """Generate SHA-256 hash of content for deduplication."""
    return hashlib.sha256(content.encode()).hexdigest()


def utc_now() -> datetime:
    """Get current UTC datetime."""
    return datetime.now(timezone.utc)


def sanitize_schema_name(name: str) -> str:
    """Sanitize string for use as database schema name."""
    # Remove non-alphanumeric characters and convert to lowercase
    sanitized = ''.join(c for c in name if c.isalnum() or c == '_').lower()
    
    # Ensure it starts with a letter
    if sanitized and not sanitized[0].isalpha():
        sanitized = f"t_{sanitized}"
    
    return sanitized or "tenant_default"


def calculate_tokens(text: str) -> int:
    """Estimate token count for text (rough approximation)."""
    # Simple approximation: ~4 characters per token
    return len(text) // 4


def format_file_size(size_bytes: int) -> str:
    """Format file size in human-readable format."""
    if size_bytes == 0:
        return "0B"
    
    size_names = ["B", "KB", "MB", "GB", "TB"]
    size_index = 0
    
    while size_bytes >= 1024 and size_index < len(size_names) - 1:
        size_bytes /= 1024
        size_index += 1
    
    return f"{size_bytes:.1f}{size_names[size_index]}"


def chunk_list(items: List[Any], chunk_size: int) -> List[List[Any]]:
    """Split list into chunks of specified size."""
    return [items[i:i + chunk_size] for i in range(0, len(items), chunk_size)]


def safe_json_loads(text: str, default: Any = None) -> Any:
    """Safely parse JSON string, returning default on error."""
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


def safe_json_dumps(obj: Any, default: str = "{}") -> str:
    """Safely serialize object to JSON, returning default on error."""
    try:
        return json.dumps(obj, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        return default


class AsyncRetry:
    """Async retry utility with exponential backoff."""
    
    @staticmethod
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=4, max=10),
        retry=retry_if_exception_type(Exception)
    )
    async def execute_with_retry(coro):
        """Execute async function with retry logic."""
        return await coro


class CircuitBreaker:
    """Simple circuit breaker implementation."""
    
    def __init__(self, failure_threshold: int = 5, timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.timeout = timeout
        self.failure_count = 0
        self.last_failure_time: Optional[datetime] = None
        self.state = "closed"  # closed, open, half-open
    
    async def call(self, func, *args, **kwargs):
        """Execute function with circuit breaker protection."""
        if self.state == "open":
            if self._should_attempt_reset():
                self.state = "half-open"
            else:
                raise Exception("Circuit breaker is open")
        
        try:
            result = await func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as e:
            self._on_failure()
            raise e
    
    def _should_attempt_reset(self) -> bool:
        """Check if enough time has passed to attempt reset."""
        if self.last_failure_time is None:
            return True
        
        return (utc_now() - self.last_failure_time).seconds > self.timeout
    
    def _on_success(self):
        """Handle successful execution."""
        self.failure_count = 0
        self.state = "closed"
    
    def _on_failure(self):
        """Handle failed execution."""
        self.failure_count += 1
        self.last_failure_time = utc_now()
        
        if self.failure_count >= self.failure_threshold:
            self.state = "open"


class RateLimiter:
    """Simple in-memory rate limiter."""
    
    def __init__(self):
        self._calls: Dict[str, List[datetime]] = {}
    
    async def is_allowed(self, key: str, max_calls: int, window_seconds: int) -> bool:
        """Check if request is allowed under rate limit."""
        now = utc_now()
        window_start = now.timestamp() - window_seconds
        
        # Get or create call history for key
        if key not in self._calls:
            self._calls[key] = []
        
        # Remove old calls outside window
        self._calls[key] = [
            call_time for call_time in self._calls[key]
            if call_time.timestamp() > window_start
        ]
        
        # Check if under limit
        if len(self._calls[key]) >= max_calls:
            return False
        
        # Record this call
        self._calls[key].append(now)
        return True
    
    def get_remaining_calls(self, key: str, max_calls: int, window_seconds: int) -> int:
        """Get remaining calls in current window."""
        if key not in self._calls:
            return max_calls
        
        now = utc_now()
        window_start = now.timestamp() - window_seconds
        
        # Count calls in current window
        current_calls = sum(
            1 for call_time in self._calls[key]
            if call_time.timestamp() > window_start
        )
        
        return max(0, max_calls - current_calls)


async def run_parallel(tasks: List[Any], max_concurrent: int = 10) -> List[Any]:
    """Run async tasks in parallel with concurrency limit."""
    semaphore = asyncio.Semaphore(max_concurrent)
    
    async def bounded_task(task):
        async with semaphore:
            return await task
    
    return await asyncio.gather(*[bounded_task(task) for task in tasks])


def validate_tenant_id(tenant_id: str) -> bool:
    """Validate tenant ID format."""
    if not tenant_id or len(tenant_id) < 3 or len(tenant_id) > 50:
        return False
    
    # Must contain only alphanumeric characters, hyphens, and underscores
    return tenant_id.replace('-', '').replace('_', '').isalnum()


def mask_sensitive_data(data: Union[str, Dict[str, Any]], keys_to_mask: Optional[List[str]] = None) -> Union[str, Dict[str, Any]]:
    """Mask sensitive data in strings or dictionaries."""
    if keys_to_mask is None:
        keys_to_mask = [
            'password', 'token', 'secret', 'key', 'api_key', 
            'access_token', 'refresh_token', 'auth'
        ]
    
    if isinstance(data, str):
        # Simple string masking for common patterns
        for key in keys_to_mask:
            if key.lower() in data.lower():
                return "***MASKED***"
        return data
    
    elif isinstance(data, dict):
        masked_data = {}
        for k, v in data.items():
            if any(sensitive in k.lower() for sensitive in keys_to_mask):
                masked_data[k] = "***MASKED***"
            elif isinstance(v, (dict, str)):
                masked_data[k] = mask_sensitive_data(v, keys_to_mask)
            else:
                masked_data[k] = v
        return masked_data
    
    return data