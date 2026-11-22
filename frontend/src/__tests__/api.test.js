import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, endChat, sendMessage } from "../api.js";

function respond(status, body) {
  return vi.fn().mockResolvedValue({
    status,
    ok: status >= 200 && status < 300,
    json: async () => {
      if (body === undefined) throw new Error("no body");
      return body;
    },
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("api", () => {
  it("sends the bearer token and the session id", async () => {
    const fetchMock = respond(200, { session_id: "s", reply: "hi", agents: [] });
    vi.stubGlobal("fetch", fetchMock);
    await sendMessage("tok", "sess", "hello");
    const [path, options] = fetchMock.mock.calls[0];
    expect(path).toBe("/api/chat");
    expect(options.headers.authorization).toBe("Bearer tok");
    expect(JSON.parse(options.body)).toEqual({ session_id: "sess", message: "hello" });
  });

  it("never sends a customer id", async () => {
    const fetchMock = respond(200, {});
    vi.stubGlobal("fetch", fetchMock);
    await sendMessage("tok", null, "balance");
    expect(Object.keys(JSON.parse(fetchMock.mock.calls[0][1].body))).toEqual(["session_id", "message"]);
  });

  it.each([
    [401, "Please sign in again."],
    [404, "This chat has expired. Start a new chat."],
    [429, "Too many requests. Wait a moment and try again."],
    [503, "The assistant is unavailable right now. Try again shortly."],
  ])("explains a %i in plain words", async (status, message) => {
    vi.stubGlobal("fetch", respond(status));
    await expect(sendMessage("t", null, "x")).rejects.toMatchObject({ status, message });
  });

  it("prefers the server's own message", async () => {
    vi.stubGlobal("fetch", respond(429, { detail: "This chat has reached its limit. Start a new chat." }));
    await expect(sendMessage("t", null, "x")).rejects.toThrow("reached its limit");
  });

  it("reports a network failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(sendMessage("t", null, "x")).rejects.toBeInstanceOf(ApiError);
  });

  it("treats 204 as success", async () => {
    vi.stubGlobal("fetch", respond(204));
    await expect(endChat("t", "s")).resolves.toBeNull();
  });
});
