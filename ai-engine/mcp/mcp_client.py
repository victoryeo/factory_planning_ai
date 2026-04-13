import asyncio
import os
import sys
from mcp.client.stdio import stdio_client
from mcp.client.session import ClientSession

# Server configuration class
class ServerConfig:
    def __init__(self, command: str, args: list[str]):
        self.command = command
        self.args = args
        self.env = os.environ.copy()
        self.cwd = os.getcwd()
        self.encoding = "utf-8"
        self.encoding_error_handler = "strict"
        self.stderr = None

# Client function
async def run_client():
    """Run the MCP client"""
    # Point to the SERVER file, not the client file
    server_file_path = os.path.join(os.path.dirname(__file__), "mcp_server.py")
    
    # Check if mcpserver.py exists
    if not os.path.exists(server_file_path):
        print(f"❌ Server file not found: {server_file_path}", file=sys.stderr)
        print("   Make sure server.py is in the same directory", file=sys.stderr)
        return False
    
    server_config = ServerConfig(
        command=sys.executable,
        args=[server_file_path, "--run-server"]
    )
    
    print(f"🔗 Connecting to MCP server...")
    print(f"   Command: {server_config.command}")
    print(f"   Args: {server_config.args}")
    
    try:
        async with stdio_client(server_config) as (read, write):
            async with ClientSession(read, write) as session:
                # Initialize the session
                print("🔄 Initializing session...")
                await session.initialize()
                print("✅ Connection to server successful!")

                # List available tools
                print("📋 Listing tools from server...")
                tools_result = await session.list_tools()
                if hasattr(tools_result, 'tools'):
                    tool_names = [tool.name for tool in tools_result.tools]
                    print(f"   Available tools: {tool_names}")
                else:
                    print(f"   Tools result: {tools_result}")

                # Call the greeting tool
                print("🛠️ Calling the 'get_greeting' tool...")
                response = await session.call_tool("get_greeting", {"name": "Alice"})
                # Extract text from response
                if hasattr(response, 'content') and len(response.content) > 0:
                    greeting_text = response.content[0].text
                    print(f"📨 Response: {greeting_text}")
                else:
                    print(f"📨 Response: {response}")
                
                # Call the add_numbers tool
                print("🛠️ Calling the 'add_numbers' tool...")
                response2 = await session.call_tool("add_numbers", {"a": 5, "b": 3})
                if hasattr(response2, 'content') and len(response2.content) > 0:
                    sum_text = response2.content[0].text
                    print(f"📨 Response: {sum_text}")
                else:
                    print(f"📨 Response: {response2}")

                # Call the Odoo API tool
                print("🛠️ Calling the 'call odoo_api' tool...")
                response3 = await session.call_tool("call_odoo_api", {"endpoint": "/api/odoo", "data": {"key": "value"}})
                if hasattr(response3, 'content') and len(response3.content) > 0:
                    odoo_text = response3.content[0].text
                    print(f"📨 Odoo Response: {odoo_text}")
                else:
                    print(f"📨 OdooResponse: {response3}")

    except Exception as e:
        print(f"❌ Failed to connect to server: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return False
    
    return True

# Main execution logic
def main():
    async def client_main():
        success = await run_client()
        if success:
            print("✅ Client execution completed successfully!")
        else:
            print("❌ Client execution failed!")
            sys.exit(1)
    
    asyncio.run(client_main())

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