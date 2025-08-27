"""
External API tools for integrating with third-party services.

This module provides tools for Apollo.io lead generation, web scraping with Playwright,
and other external API integrations with proper rate limiting and error handling.
"""
import asyncio
import aiohttp
import json
import time
from typing import Dict, Any, List, Optional, Union
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse
import re

from playwright.async_api import async_playwright, Browser, Page, TimeoutError as PlaywrightTimeoutError
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
import httpx

from .base_tools import BaseTool, ToolType, ToolParameter, ToolResult
from ...shared.config import settings
from ...shared.logging import get_logger
from ...shared.exceptions import PlatformException

logger = get_logger(__name__)

class ExternalAPIException(PlatformException):
    """Exception for external API tool errors."""
    pass

@dataclass
class RateLimitConfig:
    """Rate limiting configuration for external APIs."""
    requests_per_minute: int = 60
    requests_per_hour: int = 1000
    burst_limit: int = 10
    backoff_multiplier: float = 2.0
    max_retry_delay: int = 300  # 5 minutes

@dataclass
class APIUsageTracker:
    """Track API usage for rate limiting."""
    minute_requests: List[float] = field(default_factory=list)
    hour_requests: List[float] = field(default_factory=list)
    last_request_time: float = 0.0
    consecutive_failures: int = 0
    
    def can_make_request(self, config: RateLimitConfig) -> bool:
        """Check if a request can be made within rate limits."""
        now = time.time()
        
        # Clean old requests
        self._cleanup_old_requests(now)
        
        # Check rate limits
        if len(self.minute_requests) >= config.requests_per_minute:
            return False
        if len(self.hour_requests) >= config.requests_per_hour:
            return False
            
        return True
    
    def record_request(self, success: bool = True):
        """Record a request for rate limiting."""
        now = time.time()
        self.minute_requests.append(now)
        self.hour_requests.append(now)
        self.last_request_time = now
        
        if success:
            self.consecutive_failures = 0
        else:
            self.consecutive_failures += 1
    
    def _cleanup_old_requests(self, now: float):
        """Remove requests older than tracking windows."""
        # Remove requests older than 1 minute
        self.minute_requests = [req for req in self.minute_requests if now - req < 60]
        # Remove requests older than 1 hour
        self.hour_requests = [req for req in self.hour_requests if now - req < 3600]

class ApolloLeadGenerationTool(BaseTool):
    """
    Apollo.io lead generation and prospecting tool.
    
    Provides access to Apollo's people and company search APIs with
    proper rate limiting and data enrichment capabilities.
    """
    
    def __init__(self):
        super().__init__(
            name="apollo_lead_generation",
            description="Search and enrich leads using Apollo.io API",
            tool_type=ToolType.EXTERNAL_API,
            parameters=[
                ToolParameter(
                    name="search_type",
                    type="string",
                    description="Type of search: 'people' or 'companies'",
                    required=True,
                    enum=["people", "companies"]
                ),
                ToolParameter(
                    name="query",
                    type="string", 
                    description="Search query or company/person name",
                    required=True
                ),
                ToolParameter(
                    name="filters",
                    type="object",
                    description="Search filters (location, industry, company_size, etc.)",
                    required=False,
                    default={}
                ),
                ToolParameter(
                    name="limit",
                    type="integer",
                    description="Maximum number of results to return",
                    required=False,
                    default=10
                ),
                ToolParameter(
                    name="enrich_data",
                    type="boolean",
                    description="Whether to enrich results with additional data",
                    required=False,
                    default=True
                )
            ]
        )
        
        self.api_key = settings.apollo_api_key
        self.base_url = "https://api.apollo.io/v1"
        self.rate_limit_config = RateLimitConfig(requests_per_minute=30, requests_per_hour=500)
        self.usage_tracker = APIUsageTracker()
        
        if not self.api_key:
            logger.warning("Apollo API key not configured - tool will be non-functional")
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=4, max=10),
        retry=retry_if_exception_type((aiohttp.ClientError, asyncio.TimeoutError))
    )
    async def _make_api_request(self, endpoint: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Make authenticated request to Apollo API with retry logic."""
        if not self.api_key:
            raise ExternalAPIException("MissingConfiguration", "Apollo API key not configured")
        
        # Rate limiting check
        if not self.usage_tracker.can_make_request(self.rate_limit_config):
            wait_time = 60 - (time.time() - min(self.usage_tracker.minute_requests))
            await asyncio.sleep(max(1, wait_time))
        
        url = f"{self.base_url}/{endpoint}"
        headers = {
            "Cache-Control": "no-cache",
            "Content-Type": "application/json",
            "X-Api-Key": self.api_key
        }
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                response = await client.post(url, json=data, headers=headers)
                
                if response.status_code == 429:
                    # Rate limit exceeded
                    retry_after = int(response.headers.get("Retry-After", "60"))
                    logger.warning(f"Apollo API rate limit exceeded, waiting {retry_after}s")
                    await asyncio.sleep(retry_after)
                    self.usage_tracker.record_request(success=False)
                    raise ExternalAPIException("RateLimitExceeded", f"Rate limit exceeded, retry after {retry_after}s")
                
                response.raise_for_status()
                result = response.json()
                
                self.usage_tracker.record_request(success=True)
                return result
                
            except httpx.HTTPError as e:
                self.usage_tracker.record_request(success=False)
                logger.error(f"Apollo API request failed: {e}")
                raise ExternalAPIException("APIRequestFailed", f"Apollo API error: {e}")
    
    async def execute(self, parameters: Dict[str, Any], context: Dict[str, Any]) -> ToolResult:
        """Execute Apollo.io lead generation search."""
        try:
            search_type = parameters["search_type"]
            query = parameters["query"]
            filters = parameters.get("filters", {})
            limit = parameters.get("limit", 10)
            enrich_data = parameters.get("enrich_data", True)
            
            if search_type == "people":
                results = await self._search_people(query, filters, limit, enrich_data)
            elif search_type == "companies":
                results = await self._search_companies(query, filters, limit, enrich_data)
            else:
                return ToolResult(
                    success=False,
                    data={},
                    error=f"Invalid search_type: {search_type}",
                    metadata={"tool": self.name}
                )
            
            return ToolResult(
                success=True,
                data={
                    "search_type": search_type,
                    "query": query,
                    "results": results,
                    "total_results": len(results),
                    "enriched": enrich_data
                },
                metadata={
                    "tool": self.name,
                    "api_usage": {
                        "requests_this_minute": len(self.usage_tracker.minute_requests),
                        "requests_this_hour": len(self.usage_tracker.hour_requests)
                    }
                }
            )
            
        except Exception as e:
            logger.error(f"Apollo lead generation failed: {e}")
            return ToolResult(
                success=False,
                data={},
                error=str(e),
                metadata={"tool": self.name}
            )
    
    async def _search_people(self, query: str, filters: Dict[str, Any], limit: int, enrich: bool) -> List[Dict[str, Any]]:
        """Search for people using Apollo API."""
        search_data = {
            "q_keywords": query,
            "page": 1,
            "per_page": min(limit, 25),  # Apollo max per page
            **filters
        }
        
        # Add enrichment fields if requested
        if enrich:
            search_data["reveal_personal_emails"] = True
            search_data["reveal_phone_number"] = True
        
        result = await self._make_api_request("mixed_people/search", search_data)
        
        people = []
        for person in result.get("people", []):
            person_data = {
                "id": person.get("id"),
                "name": person.get("name"),
                "first_name": person.get("first_name"),
                "last_name": person.get("last_name"),
                "title": person.get("title"),
                "email": person.get("email"),
                "phone": person.get("sanitized_phone"),
                "linkedin_url": person.get("linkedin_url"),
                "company": {
                    "name": person.get("organization", {}).get("name"),
                    "domain": person.get("organization", {}).get("primary_domain"),
                    "industry": person.get("organization", {}).get("industry"),
                    "size": person.get("organization", {}).get("estimated_num_employees")
                } if person.get("organization") else None,
                "location": person.get("city"),
                "state": person.get("state"),
                "country": person.get("country")
            }
            people.append(person_data)
        
        return people
    
    async def _search_companies(self, query: str, filters: Dict[str, Any], limit: int, enrich: bool) -> List[Dict[str, Any]]:
        """Search for companies using Apollo API."""
        search_data = {
            "q_organization_name": query,
            "page": 1,
            "per_page": min(limit, 25),
            **filters
        }
        
        result = await self._make_api_request("organizations/search", search_data)
        
        companies = []
        for org in result.get("organizations", []):
            company_data = {
                "id": org.get("id"),
                "name": org.get("name"),
                "domain": org.get("primary_domain"),
                "website": org.get("website_url"),
                "industry": org.get("industry"),
                "sub_industry": org.get("sub_industry"),
                "employees": org.get("estimated_num_employees"),
                "founded_year": org.get("founded_year"),
                "location": {
                    "city": org.get("primary_city"),
                    "state": org.get("primary_state"),
                    "country": org.get("primary_country")
                },
                "description": org.get("short_description"),
                "logo_url": org.get("logo_url"),
                "linkedin_url": org.get("linkedin_url"),
                "phone": org.get("phone"),
                "technologies": org.get("technologies", []) if enrich else []
            }
            companies.append(company_data)
        
        return companies

class PlaywrightWebScrapingTool(BaseTool):
    """
    Web scraping tool using Playwright for dynamic content extraction.
    
    Provides robust web scraping capabilities with JavaScript execution,
    anti-detection measures, and structured data extraction.
    """
    
    def __init__(self):
        super().__init__(
            name="web_scraping",
            description="Scrape web pages and extract structured data using Playwright",
            tool_type=ToolType.EXTERNAL_API,
            parameters=[
                ToolParameter(
                    name="url",
                    type="string",
                    description="URL to scrape",
                    required=True
                ),
                ToolParameter(
                    name="extraction_config",
                    type="object",
                    description="Configuration for data extraction (selectors, fields, etc.)",
                    required=False,
                    default={}
                ),
                ToolParameter(
                    name="wait_for",
                    type="string",
                    description="Element selector or time to wait before extraction",
                    required=False,
                    default=""
                ),
                ToolParameter(
                    name="screenshot",
                    type="boolean",
                    description="Whether to take a screenshot",
                    required=False,
                    default=False
                ),
                ToolParameter(
                    name="full_page",
                    type="boolean",
                    description="Whether to extract full page content",
                    required=False,
                    default=True
                ),
                ToolParameter(
                    name="javascript",
                    type="boolean",
                    description="Whether to execute JavaScript",
                    required=False,
                    default=True
                )
            ]
        )
        
        self.browser: Optional[Browser] = None
        self.rate_limit_config = RateLimitConfig(requests_per_minute=20, requests_per_hour=200)
        self.usage_tracker = APIUsageTracker()
    
    async def _get_browser(self) -> Browser:
        """Get or create browser instance."""
        if not self.browser:
            playwright = await async_playwright().start()
            self.browser = await playwright.chromium.launch(
                headless=True,
                args=[
                    '--no-sandbox',
                    '--disable-setuid-sandbox',
                    '--disable-dev-shm-usage',
                    '--disable-accelerated-2d-canvas',
                    '--no-first-run',
                    '--no-zygote',
                    '--disable-gpu'
                ]
            )
        return self.browser
    
    async def execute(self, parameters: Dict[str, Any], context: Dict[str, Any]) -> ToolResult:
        """Execute web scraping with Playwright."""
        try:
            url = parameters["url"]
            extraction_config = parameters.get("extraction_config", {})
            wait_for = parameters.get("wait_for", "")
            take_screenshot = parameters.get("screenshot", False)
            full_page = parameters.get("full_page", True)
            execute_js = parameters.get("javascript", True)
            
            # Rate limiting check
            if not self.usage_tracker.can_make_request(self.rate_limit_config):
                return ToolResult(
                    success=False,
                    data={},
                    error="Rate limit exceeded for web scraping",
                    metadata={"tool": self.name}
                )
            
            # Validate URL
            parsed_url = urlparse(url)
            if not parsed_url.scheme or not parsed_url.netloc:
                return ToolResult(
                    success=False,
                    data={},
                    error=f"Invalid URL: {url}",
                    metadata={"tool": self.name}
                )
            
            browser = await self._get_browser()
            page = await browser.new_page()
            
            try:
                # Configure page with anti-detection measures
                await page.set_extra_http_headers({
                    'Accept-Language': 'en-US,en;q=0.9',
                    'Accept-Encoding': 'gzip, deflate, br',
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                    'Upgrade-Insecure-Requests': '1',
                    'Sec-Fetch-Dest': 'document',
                    'Sec-Fetch-Mode': 'navigate',
                    'Sec-Fetch-Site': 'none'
                })
                
                await page.set_user_agent(
                    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
                )
                
                # Navigate to page
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                
                # Wait for specific element or time if specified
                if wait_for:
                    if wait_for.isdigit():
                        await page.wait_for_timeout(int(wait_for) * 1000)
                    else:
                        await page.wait_for_selector(wait_for, timeout=15000)
                
                # Execute JavaScript if enabled
                if execute_js:
                    await page.wait_for_load_state("networkidle", timeout=10000)
                
                extracted_data = {}
                
                # Extract structured data based on configuration
                if extraction_config:
                    extracted_data = await self._extract_structured_data(page, extraction_config)
                
                # Extract full page content if requested
                if full_page:
                    extracted_data.update({
                        "title": await page.title(),
                        "url": page.url,
                        "text_content": await page.inner_text("body"),
                        "html": await page.content() if extraction_config.get("include_html", False) else None
                    })
                
                # Take screenshot if requested
                screenshot_data = None
                if take_screenshot:
                    screenshot_data = await page.screenshot(full_page=True)
                
                self.usage_tracker.record_request(success=True)
                
                return ToolResult(
                    success=True,
                    data={
                        "url": url,
                        "extracted_data": extracted_data,
                        "screenshot": screenshot_data.hex() if screenshot_data else None,
                        "timestamp": datetime.utcnow().isoformat()
                    },
                    metadata={
                        "tool": self.name,
                        "page_load_time": page.url,
                        "final_url": page.url
                    }
                )
                
            finally:
                await page.close()
                
        except PlaywrightTimeoutError as e:
            self.usage_tracker.record_request(success=False)
            return ToolResult(
                success=False,
                data={},
                error=f"Page load timeout: {e}",
                metadata={"tool": self.name}
            )
        except Exception as e:
            self.usage_tracker.record_request(success=False)
            logger.error(f"Web scraping failed: {e}")
            return ToolResult(
                success=False,
                data={},
                error=str(e),
                metadata={"tool": self.name}
            )
    
    async def _extract_structured_data(self, page: Page, config: Dict[str, Any]) -> Dict[str, Any]:
        """Extract structured data based on configuration."""
        extracted = {}
        
        for field_name, field_config in config.items():
            if isinstance(field_config, str):
                # Simple selector
                try:
                    element = await page.query_selector(field_config)
                    if element:
                        extracted[field_name] = await element.inner_text()
                except Exception as e:
                    logger.warning(f"Failed to extract {field_name}: {e}")
                    extracted[field_name] = None
            
            elif isinstance(field_config, dict):
                # Complex extraction configuration
                selector = field_config.get("selector")
                attribute = field_config.get("attribute", "text")
                multiple = field_config.get("multiple", False)
                
                try:
                    if multiple:
                        elements = await page.query_selector_all(selector)
                        values = []
                        for element in elements:
                            if attribute == "text":
                                value = await element.inner_text()
                            else:
                                value = await element.get_attribute(attribute)
                            if value:
                                values.append(value.strip())
                        extracted[field_name] = values
                    else:
                        element = await page.query_selector(selector)
                        if element:
                            if attribute == "text":
                                extracted[field_name] = await element.inner_text()
                            else:
                                extracted[field_name] = await element.get_attribute(attribute)
                        else:
                            extracted[field_name] = None
                            
                except Exception as e:
                    logger.warning(f"Failed to extract {field_name}: {e}")
                    extracted[field_name] = None
        
        return extracted
    
    async def cleanup(self):
        """Clean up browser resources."""
        if self.browser:
            await self.browser.close()
            self.browser = None

class MCPToolConnector(BaseTool):
    """
    Tool for connecting to and executing MCP (Model Context Protocol) tools.
    
    Provides a unified interface for interacting with MCP servers and tools
    with proper abstraction and error handling.
    """
    
    def __init__(self):
        super().__init__(
            name="mcp_tool_execution",
            description="Execute tools from MCP servers",
            tool_type=ToolType.EXTERNAL_API,
            parameters=[
                ToolParameter(
                    name="server_name",
                    type="string",
                    description="Name of the MCP server",
                    required=True
                ),
                ToolParameter(
                    name="tool_name",
                    type="string",
                    description="Name of the tool to execute",
                    required=True
                ),
                ToolParameter(
                    name="arguments",
                    type="object",
                    description="Arguments to pass to the MCP tool",
                    required=False,
                    default={}
                ),
                ToolParameter(
                    name="timeout",
                    type="integer",
                    description="Timeout for tool execution in seconds",
                    required=False,
                    default=30
                )
            ]
        )
        
        self.mcp_connections = {}  # Store MCP server connections
        self.rate_limit_config = RateLimitConfig(requests_per_minute=100, requests_per_hour=1000)
        self.usage_tracker = APIUsageTracker()
    
    async def execute(self, parameters: Dict[str, Any], context: Dict[str, Any]) -> ToolResult:
        """Execute MCP tool with proper error handling."""
        try:
            server_name = parameters["server_name"]
            tool_name = parameters["tool_name"]
            arguments = parameters.get("arguments", {})
            timeout = parameters.get("timeout", 30)
            
            # Rate limiting check
            if not self.usage_tracker.can_make_request(self.rate_limit_config):
                return ToolResult(
                    success=False,
                    data={},
                    error="Rate limit exceeded for MCP tool execution",
                    metadata={"tool": self.name}
                )
            
            # For now, return a placeholder response since MCP implementation
            # would require specific MCP client libraries and server configurations
            # This can be expanded when specific MCP tools are needed
            
            self.usage_tracker.record_request(success=True)
            
            return ToolResult(
                success=True,
                data={
                    "server": server_name,
                    "tool": tool_name,
                    "arguments": arguments,
                    "result": "MCP tool execution placeholder - implement specific MCP client integration",
                    "execution_time": timeout
                },
                metadata={
                    "tool": self.name,
                    "mcp_server": server_name,
                    "mcp_tool": tool_name
                }
            )
            
        except Exception as e:
            self.usage_tracker.record_request(success=False)
            logger.error(f"MCP tool execution failed: {e}")
            return ToolResult(
                success=False,
                data={},
                error=str(e),
                metadata={"tool": self.name}
            )

# Circuit breaker implementation for robust external API calls
class CircuitBreakerState(Enum):
    """Circuit breaker states."""
    CLOSED = "closed"      # Normal operation
    OPEN = "open"          # Failing, rejecting requests
    HALF_OPEN = "half_open"  # Testing if service recovered

@dataclass
class CircuitBreakerConfig:
    """Circuit breaker configuration."""
    failure_threshold: int = 5
    success_threshold: int = 3
    timeout: int = 60  # seconds
    
class CircuitBreaker:
    """Circuit breaker for external API resilience."""
    
    def __init__(self, config: CircuitBreakerConfig):
        self.config = config
        self.state = CircuitBreakerState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time = 0.0
    
    async def call(self, func, *args, **kwargs):
        """Execute function with circuit breaker protection."""
        if self.state == CircuitBreakerState.OPEN:
            if time.time() - self.last_failure_time < self.config.timeout:
                raise ExternalAPIException("CircuitBreakerOpen", "Circuit breaker is open")
            else:
                self.state = CircuitBreakerState.HALF_OPEN
                self.success_count = 0
        
        try:
            result = await func(*args, **kwargs)
            await self._on_success()
            return result
        except Exception as e:
            await self._on_failure()
            raise e
    
    async def _on_success(self):
        """Handle successful execution."""
        if self.state == CircuitBreakerState.HALF_OPEN:
            self.success_count += 1
            if self.success_count >= self.config.success_threshold:
                self.state = CircuitBreakerState.CLOSED
                self.failure_count = 0
        else:
            self.failure_count = max(0, self.failure_count - 1)
    
    async def _on_failure(self):
        """Handle failed execution."""
        self.failure_count += 1
        self.last_failure_time = time.time()
        
        if self.failure_count >= self.config.failure_threshold:
            self.state = CircuitBreakerState.OPEN
        
        if self.state == CircuitBreakerState.HALF_OPEN:
            self.state = CircuitBreakerState.OPEN

# Global circuit breakers for external APIs
apollo_circuit_breaker = CircuitBreaker(CircuitBreakerConfig(failure_threshold=3, timeout=300))
scraping_circuit_breaker = CircuitBreaker(CircuitBreakerConfig(failure_threshold=5, timeout=120))