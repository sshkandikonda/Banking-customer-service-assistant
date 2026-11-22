export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const DEFAULT_MESSAGES = {
  401: "Please sign in again.",
  404: "This chat has expired. Start a new chat.",
  413: "That message is too long.",
  422: "That message could not be sent.",
  429: "Too many requests. Wait a moment and try again.",
  503: "The assistant is unavailable right now. Try again shortly.",
};

async function postJson(path, body, token) {
  const headers = { "content-type": "application/json" };
  if (token) {
    headers.authorization = `Bearer ${token}`;
  }
  let response;
  try {
    response = await fetch(path, { method: "POST", headers, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "Cannot reach the assistant. Check your connection.");
  }
  if (response.status === 204) {
    return null;
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const detail = typeof data?.detail === "string" ? data.detail : null;
    throw new ApiError(response.status, detail || DEFAULT_MESSAGES[response.status] || "Something went wrong.");
  }
  return data;
}

export function sendMessage(token, sessionId, message) {
  return postJson("/api/chat", { session_id: sessionId, message }, token);
}

export function endChat(token, sessionId) {
  return postJson("/api/chat/end", { session_id: sessionId }, token);
}
