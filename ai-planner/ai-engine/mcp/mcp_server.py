import asyncio
import os
import sys
from mcp.server.fastmcp import FastMCP
from mcp.client.stdio import stdio_client
from mcp.client.session import ClientSession
from typing import Any
from odoo_api import generic_call, search_mrp_productions
from dotenv import load_dotenv

load_dotenv()

# Define a simple MCP server with a single tool
mcp_server = FastMCP("example")

@mcp_server.tool("get_greeting")
def get_greeting(name: str) -> str:
    """Returns a personalized greeting."""
    return f"Hello, {name}!"

@mcp_server.tool("add_numbers")
def add_numbers(a: float, b: float) -> float:
    """Adds two numbers together."""
    return a + b

@mcp_server.tool("mock_call_odoo_api")
def mock_call_odoo_api(endpoint: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Simulates calling an Odoo API endpoint."""
    # In a real implementation, you would make an HTTP request to the Odoo API here
    safe_data: dict[str, Any] = data or {}
    print(f"Simulating Odoo API call to {endpoint} with data: {safe_data}", file=sys.stderr)
    # Return a mock response
    return {"status": "success", "endpoint": endpoint, "received_data": safe_data}

@mcp_server.tool("call_odoo_mrp_production")
def call_odoo_mrp_production(endpoint: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """ Calling an Odoo API endpoint."""
    safe_data: dict[str, Any] = data or {}
    print(f"Calling Odoo API call to {endpoint} with data: {safe_data}", file=sys.stderr)

    base_url = os.getenv("ODOO_BASE_URL", "").strip()
    api_key = os.getenv("ODOO_API_KEY", "").strip()
    print(f"Using Odoo configuration - Base URL: '{base_url}', API Key: {'set' if api_key else 'not set'}", file=sys.stderr)
    if not base_url or not api_key:
        return {
            "status": "error",
            "endpoint": endpoint,
            "error": "Missing Odoo configuration. Set ODOO_BASE_URL and ODOO_API_KEY.",
        }

    try:
        query = safe_data.get("query")
    except Exception:
        print("Warning: 'query' parameter is missing or invalid in data", file=sys.stderr)
        query = None

    query_str = str(query).strip() if query is not None else ""

    domain_in = safe_data.get("domain")
    domain = domain_in if isinstance(domain_in, list) else []

    try:
        fields_in = safe_data.get("fields")
    except Exception:
        print("Warning: 'fields' parameter is missing or invalid in data", file=sys.stderr)
        fields_in = None

    fields = fields_in if isinstance(fields_in, list) and all(isinstance(f, str) for f in fields_in) else ["id", "display_name"]

    try:
        limit_in = safe_data.get("limit", 20)
        limit = int(limit_in)
    except Exception:
        print("Warning: 'limit' parameter is missing or invalid in data", file=sys.stderr)
        limit = 20
        
    limit = max(1, min(limit, 200))

    try:
        offset_in = safe_data.get("offset", 0)
        offset = int(offset_in)
    except Exception:
        print("Warning: 'offset' parameter is missing or invalid in data", file=sys.stderr)
        offset = 0

    offset = max(0, offset)

    order_in = safe_data.get("order")
    order = order_in if isinstance(order_in, str) and order_in.strip() else None
    
    try:
        result = search_mrp_productions(
            base_url=base_url,
            api_key=api_key,
            domain=domain,
            fields=fields,
            limit=limit,
            offset=offset,
            order=order
        )
        
        # Handle both dictionary and list responses
        if isinstance(result, dict):
            print(f"Dict response received with keys: {list(result.keys())}")
            records = result.get('records', [])
            print(f"Found {len(records)} records")
            for record in records:
                print(f"Record: {record}")
            return {"status": "success", "endpoint": endpoint, "result": result}
        elif isinstance(result, list):
            print(f"List response received with {len(result)} items")
            records = result
            print(f"Found {len(records)} records")
            for record in records:
                print(f"Record: {record}")
            return {"status": "success", "endpoint": endpoint, "result": {"records": records}}
        else:
            return {"status": "error", "endpoint": endpoint, "error": f"Unexpected result type: {type(result)}"}

        
    except Exception as e:
        print(f"Error: {str(e)}", file=sys.stderr)
        return {"status": "error", "endpoint": endpoint, "error": str(e)}

@mcp_server.tool("call_odoo_api")
def call_odoo_api(endpoint: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """ Calling an Odoo API endpoint."""
    safe_data: dict[str, Any] = data or {}
    print(f"Calling Odoo API call to {endpoint} with data: {safe_data}", file=sys.stderr)

    base_url = os.getenv("ODOO_BASE_URL", "").strip()
    api_key = os.getenv("ODOO_API_KEY", "").strip()
    print(f"Using Odoo configuration - Base URL: '{base_url}', API Key: {'set' if api_key else 'not set'}", file=sys.stderr)
    if not base_url or not api_key:
        return {
            "status": "error",
            "endpoint": endpoint,
            "error": "Missing Odoo configuration. Set ODOO_BASE_URL and ODOO_API_KEY.",
        }

    try:
        query = safe_data.get("query")
    except Exception:
        print("Warning: 'query' parameter is missing or invalid in data", file=sys.stderr)
        query = None

    query_str = str(query).strip() if query is not None else ""

    domain_in = safe_data.get("domain")
    domain = domain_in if isinstance(domain_in, list) else []

    try:
        fields_in = safe_data.get("fields")
    except Exception:
        print("Warning: 'fields' parameter is missing or invalid in data", file=sys.stderr)
        fields_in = None

    fields = fields_in if isinstance(fields_in, list) and all(isinstance(f, str) for f in fields_in) else ["id", "display_name"]

    try:
        limit_in = safe_data.get("limit", 20)
        limit = int(limit_in)
    except Exception:
        print("Warning: 'limit' parameter is missing or invalid in data", file=sys.stderr)
        limit = 20
        
    limit = max(1, min(limit, 200))

    try:
        offset_in = safe_data.get("offset", 0)
        offset = int(offset_in)
    except Exception:
        print("Warning: 'offset' parameter is missing or invalid in data", file=sys.stderr)
        offset = 0

    offset = max(0, offset)

    order_in = safe_data.get("order")
    order = order_in if isinstance(order_in, str) and order_in.strip() else None
    
    try:
        result = generic_call(
            query=query_str,
            base_url=base_url,
            api_key=api_key,
            domain=domain,
            fields=fields,
            limit=limit,
            offset=offset,
            order=order
        )
        
        # Handle both dictionary and list responses
        if isinstance(result, dict):
            print(f"Dict response received with keys: {list(result.keys())}")
            records = result.get('records', [])
            print(f"Found {len(records)} records")
            for record in records:
                print(f"Record: {record}")
            return {"status": "success", "endpoint": endpoint, "result": result}
        elif isinstance(result, list):
            print(f"List response received with {len(result)} items")
            records = result
            print(f"Found {len(records)} records")
            for record in records:
                print(f"Record: {record}")
            return {"status": "success", "endpoint": endpoint, "result": {"records": records}}
        else:
            return {"status": "error", "endpoint": endpoint, "error": f"Unexpected result type: {type(result)}"}

        
    except Exception as e:
        print(f"Error: {str(e)}", file=sys.stderr)
        return {"status": "error", "endpoint": endpoint, "error": str(e)}
    
# Server configuration class
class ServerConfig:
    def __init__(self, command: str, args: list[str]):
        self.command = command
        self.args = args
        self.env = os.environ.copy()
        self.cwd = os.getcwd()
        # Add missing attributes expected by MCP client
        self.encoding = "utf-8"
        self.encoding_error_handler = "strict"
        self.stderr = None  # Let subprocess handle stderr normally
        self.capabilities = None

def run_server_sync():
    """Run the MCP server using FastMCP synchronously"""
    print("🚀 Starting MCP server...", file=sys.stderr)
    try:
        # FastMCP's run() method manages its own event loop
        mcp_server.run()
    except Exception as e:
        print(f"❌ Server error: {e}", file=sys.stderr)
        raise      


# Main execution logic
def main():
    if '--run-server' in sys.argv:
        # Try different server implementations in order of preference
        try:
            # FastMCP handles its own event loop
            run_server_sync()
        except Exception as e:
            print(f"⚠️ FastMCP failed ({e}), trying async alternatives...", file=sys.stderr)
    else:
        # If not running as server, just print usage
        print("Usage: python server.py --run-server", file=sys.stderr)
        print("This file should be launched by the MCP client", file=sys.stderr)
            

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n🛑 Interrupted by user", file=sys.stderr)
        sys.exit(0)
    except Exception as e:
        print(f"❌ Unexpected error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)  
