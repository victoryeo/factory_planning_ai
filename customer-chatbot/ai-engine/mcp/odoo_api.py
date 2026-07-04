import sys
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
    print(f"Calling Odoo API at {url} with domain={domain}, fields={fields}, limit={limit}, offset={offset}, order={order}", file=sys.stderr)
    
    # Set default values if not provided
    if domain is None:
        domain = []
    if fields is None:
        fields = ["id", 
                  "display_name",
                  "product_id",
                  "product_qty",
                  "product_uom_id",
                  "state",]
    
    # Build request payload
    payload = {
        "domain": domain,
        "fields": fields,
        "limit": limit,
        "offset": offset
    }
    
    # Add order if provided
    if order:
        payload["order"] = order
    
    # Set headers with API key
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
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
        print(f"Odoo API response: {json.dumps(result, indent=2)}", file=sys.stderr)
        
        # Check for JSON-RPC errors
        if "error" in result:
            raise Exception(f"Odoo API error: {result['error'].get('message', 'Unknown error')}")
        
        return result
        
    except requests.exceptions.RequestException as e:
        raise Exception(f"Request failed: {str(e)}")
    except json.JSONDecodeError as e:
        raise Exception(f"Failed to parse JSON response: {str(e)}")

def generic_call(
    query: str,
    base_url: str,
    api_key: str,
    domain: Optional[List[List]] = None,
    fields: Optional[List[str]] = None,
    limit: int = 20,
    offset: int = 0,
    order: Optional[str] = None
) -> Dict[str, Any]:
    """
    Call a generic Odoo /json/2 endpoint with the given query and parameters.    
    Args:
        query: The Odoo model or endpoint to query (e.g., "res.partner" or "mrp.production")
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
    url = f"{base_url.rstrip('/')}/json/2/{query}/search_read"
    print(f"Calling Odoo API at {url} with domain={domain}, fields={fields}, limit={limit}, offset={offset}, order={order}", file=sys.stderr)
    
    # Set default values if not provided
    if domain is None:
        domain = [
            ["company_id", "=", 3]
        ]
    if fields is [] or fields is None:
        fields = [
            "display_name",
            "product_id",
            "product_qty"
        ]
    
    # Build request payload
    payload = {
        "domain": domain,
        "fields": fields,
        "limit": limit,
        "offset": offset
    }
    
    # Add order if provided
    if order:
        payload["order"] = order
    
    # Set headers with API key
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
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
        print(f"Odoo API response: {json.dumps(result, indent=2)}", file=sys.stderr)
        
        # Check for JSON-RPC errors
        if "error" in result:
            raise Exception(f"Odoo API error: {result['error'].get('message', 'Unknown error')}")
        
        return result
        
    except requests.exceptions.RequestException as e:
        raise Exception(f"Request failed: {str(e)}")
    except json.JSONDecodeError as e:
        raise Exception(f"Failed to parse JSON response: {str(e)}")
