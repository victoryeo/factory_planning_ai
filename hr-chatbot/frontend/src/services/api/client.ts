const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "/hrapp/api/proxy";

interface ApiResponse<T> {
  data?: T;
  error?: string;
  status: number;
}

async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {},
): Promise<ApiResponse<T>> {
  const headers = {
    "Content-Type": "application/json",
    ...options.headers,
  };

  try {
    console.log("Making API request to", `${API_BASE_URL}${endpoint}`);
    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      ...options,
      headers,
    });

    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      return {
        error: data.detail || "An error occurred",
        status: response.status,
      };
    }

    return { data, status: response.status };
  } catch (error) {
    console.error("API request failed:", error);
    return {
      error: error instanceof Error ? error.message : "Network error occurred",
      status: 500,
    };
  }
}

export { API_BASE_URL, apiRequest };
export type { ApiResponse };
