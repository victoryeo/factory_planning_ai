const AI_ENGINE_ACCESS_TOKEN_KEY = "ai_engine_access_token";
const AI_ENGINE_TOKEN_TYPE_KEY = "ai_engine_token_type";

/**
 * The app historically used `access_token` for multiple auth flows (e.g. OAuth, NextAuth).
 * The AI Engine backend (/planning) expects its own JWT.
 * Store it under dedicated keys to avoid collisions.
 */
export function setAiEngineToken(
  accessToken: string,
  tokenType: string = "bearer",
) {
  localStorage.setItem(AI_ENGINE_ACCESS_TOKEN_KEY, accessToken);
  localStorage.setItem(AI_ENGINE_TOKEN_TYPE_KEY, tokenType);
}

export function clearAiEngineToken() {
  localStorage.removeItem(AI_ENGINE_ACCESS_TOKEN_KEY);
  localStorage.removeItem(AI_ENGINE_TOKEN_TYPE_KEY);
}

export function getAiEngineToken(): {
  accessToken: string | null;
  tokenType: string;
} {
  const accessToken = localStorage.getItem(AI_ENGINE_ACCESS_TOKEN_KEY);
  const tokenType = localStorage.getItem(AI_ENGINE_TOKEN_TYPE_KEY) || "bearer";
  return { accessToken, tokenType };
}

function toAuthScheme(tokenType: string) {
  // FastAPI HTTPBearer is case-insensitive, but standardize formatting for debugging.
  const t = (tokenType || "bearer").toLowerCase();
  return t === "bearer" ? "Bearer" : tokenType;
}

export function getAiEngineAuthHeaders(): { Authorization: string } {
  const { accessToken, tokenType } = getAiEngineToken();
  if (!accessToken) {
    // Backwards-compat: fall back to the old key, but keep AI Engine logic isolated.
    const legacy = localStorage.getItem("access_token");
    if (legacy) return { Authorization: `Bearer ${legacy}` };
    throw new Error("Missing AI Engine access token. Please sign in again.");
  }
  return { Authorization: `${toAuthScheme(tokenType)} ${accessToken}` };
}
