import requests
import json
from typing import List, Dict, Any, Optional

def search_mrp_productions(
    base_url: str,
    api_key: str,
    domain: Optional[List[List]] = None,
    fields: Optional[List[str]] = None,
    limit: int = 20,
    offset: int = 0,
    order: Optional[str] = None
) -> Dict[str, Any]:
    """
    Call Odoo /json/2/mrp.production/search_read endpoint
    
    Args:
        base_url: Odoo base URL (e.g., "https://your-odoo-instance.com")
        api_key: Odoo API key
        domain: Search domain conditions, e.g., [["display_name","ilike","a%"]]
        fields: List of fields to return
        limit: Maximum number of records to return
        offset: Number of records to skip
        order: Sort order (e.g., "display_name desc")
    
    Returns:
        Dictionary containing the API response
    """
    
    # Construct full URL
    url = f"{base_url.rstrip('/')}/json/2/mrp.production/search_read"
    print(f"Calling Odoo API at {url} with domain={domain}, fields={fields}, limit={limit}, offset={offset}, order={order}")
    
    # Set default values if not provided
    if domain is None:
        domain = []
    if fields is None:
        fields = ["id", "display_name"]
    
    # Build request payload
    payload = {
        "jsonrpc": "2.0",
        "method": "call",
        "params": {
            "domain": domain,
            "fields": fields,
            "limit": limit,
            "offset": offset
        },
        "id": 1  # Request ID for JSON-RPC
    }
    
    # Add order if provided
    if order:
        payload["params"]["order"] = order
    
    # Set headers with API key
    headers = {
        "Content-Type": "application/json",
        "API-Key": api_key
    }
    
    try:
        # Make the request
        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=30
        )
        
        # Raise exception for bad status codes
        response.raise_for_status()
        
        # Parse the JSON response
        result = response.json()
        
        # Check for JSON-RPC errors
        if "error" in result:
            raise Exception(f"Odoo API error: {result['error'].get('message', 'Unknown error')}")
        
        return result.get("result", {})
        
    except requests.exceptions.RequestException as e:
        raise Exception(f"Request failed: {str(e)}")
    except json.JSONDecodeError as e:
        raise Exception(f"Failed to parse JSON response: {str(e)}")

# Alternative using direct POST without JSON-RPC wrapper
def search_mrp_productions_simple(
    base_url: str,
    api_key: str,
    domain: Optional[List[List]] = None,
    fields: Optional[List[str]] = None,
    limit: int = 20
) -> List[Dict[str, Any]]:
    """
    Simpler version using direct POST request
    """
    
    url = f"{base_url.rstrip('/')}/json/2/mrp.production/search_read"
    
    # Default values
    if domain is None:
        domain = []
    if fields is None:
        fields = ["id", "display_name"]
    
    payload = {
        "domain": domain,
        "fields": fields,
        "limit": limit
    }
    
    headers = {
        "Content-Type": "application/json",
        "API-Key": api_key
    }
    
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=30)
        response.raise_for_status()
        
        data = response.json()
        
        # Handle different response formats
        if isinstance(data, dict):
            return data.get("records", [])
        elif isinstance(data, list):
            return data
        else:
            return []
            
    except requests.exceptions.RequestException as e:
        raise Exception(f"Request failed: {str(e)}")
