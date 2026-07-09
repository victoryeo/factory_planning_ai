const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  "/backend";

interface ApiResponse<T> {
  data?: T;
  error?: string;
  status: number;
}

async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {},
  timeoutMs?: number,
): Promise<ApiResponse<T>> {
  const headers = {
    "Content-Type": "application/json",
    ...options.headers,
  };

  const controller = new AbortController();
  const timeoutId =
    timeoutMs && timeoutMs > 0
      ? setTimeout(() => controller.abort(), timeoutMs)
      : undefined;

  try {
    console.log("Making API request to", `${API_BASE_URL}${endpoint}`);
    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      ...options,
      headers,
      signal: timeoutMs ? controller.signal : options.signal,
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
    if (error instanceof DOMException && error.name === "AbortError") {
      return {
        error: "Request timed out",
        status: 408,
      };
    }
    console.error("API request failed:", error);
    return {
      error: error instanceof Error ? error.message : "Network error occurred",
      status: 500,
    };
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }
}

export { API_BASE_URL, apiRequest };
export type { ApiResponse };
