import asyncio
import os
import sys
from mcp.server.fastmcp import FastMCP
from mcp.client.stdio import stdio_client
from mcp.client.session import ClientSession
from typing import Any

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

@mcp_server.tool("call_odoo_api")
def call_odoo_api(endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
    """Simulates calling an Odoo API endpoint."""
    # In a real implementation, you would make an HTTP request to the Odoo API here
    print(f"Simulating Odoo API call to {endpoint} with data: {data}", file=sys.stderr)
    # Return a mock response
    return {"status": "success", "endpoint": endpoint, "received_data": data}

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