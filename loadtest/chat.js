// Load test: a realistic mix of chat turns through the public HTTPS door, with real Keycloak tokens.
//
//   make up-test && make load
//
// The model is the fake one (150 ms per call), so this measures everything around the model:
// TLS, nginx, token verification, sessions, MCP calls, PostgreSQL, audit writes.
// Thresholds are the service levels in docs/SLO.md; the run fails if any is missed.
import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Trend } from "k6/metrics";

const BASE = __ENV.BASE_URL || "https://localhost:8443";
const PASSWORD = __ENV.DEMO_PASSWORD;
const USERS = ["priya", "rohan", "meera"];
const TOKEN_TTL_MS = 240000; // tokens last 5 minutes; refresh a minute early

const turns = new Counter("chat_turns");
const turnLatency = new Trend("chat_turn_ms", true);

export const options = {
  scenarios: {
    mixed: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: [
        { duration: "30s", target: Number(__ENV.VUS || 20) },
        { duration: __ENV.HOLD || "120s", target: Number(__ENV.VUS || 20) },
        { duration: "15s", target: 0 },
      ],
      gracefulRampDown: "10s",
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"], // under 1% of requests fail
    "http_req_duration{name:chat}": ["p(95)<2000", "p(99)<4000"], // chat turn p95 under 2 s with the fake model
    checks: ["rate>0.99"],
  },
  summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "p(99)", "max"],
};

function signIn(username) {
  const response = http.post(
    `${BASE}/auth/realms/bank/protocol/openid-connect/token`,
    { grant_type: "password", client_id: "bank-test-automation", username, password: PASSWORD },
    { tags: { name: "token" } },
  );
  check(response, { "signed in": (r) => r.status === 200 });
  return response.json("access_token");
}

let session = null; // per-VU state: { user, token, issuedAt }

function token() {
  if (!session || Date.now() - session.issuedAt > TOKEN_TTL_MS) {
    const user = session ? session.user : USERS[(__VU - 1) % USERS.length];
    session = { user, token: signIn(user), issuedAt: Date.now() };
  }
  return session.token;
}

function say(message, sessionId) {
  const response = http.post(
    `${BASE}/api/chat`,
    JSON.stringify({ message, ...(sessionId ? { session_id: sessionId } : {}) }),
    { headers: { "content-type": "application/json", authorization: `Bearer ${token()}` }, tags: { name: "chat" }, timeout: "30s" },
  );
  turns.add(1);
  turnLatency.add(response.timings.duration);
  const ok = check(response, { "chat 200": (r) => r.status === 200, "chat has a reply": (r) => r.status === 200 && !!r.json("reply") });
  return ok ? response.json("session_id") : sessionId;
}

export default function () {
  const roll = Math.random();
  if (roll < 0.4) {
    say("What is my balance?");
  } else if (roll < 0.65) {
    say("Show my last transactions");
  } else if (roll < 0.8) {
    // A conversation: two turns on one session.
    const id = say("What is my balance?");
    say("and my recent transactions", id);
  } else if (roll < 0.9) {
    say("Send me my statement");
  } else if (session && session.user === "meera") {
    // The write path: preview, then confirm. Only the customer with one account, so no follow-up question.
    const id = say("Send me a cheque book");
    say("yes", id);
  } else {
    say("hello");
  }
  sleep(0.5 + Math.random());
}

export function handleSummary(data) {
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const m = data.metrics;
  const line = (name, key) => (m[name] && m[name].values[key] !== undefined ? m[name].values[key].toFixed(1) : "n/a");
  const text = [
    `Load test ${stamp}`,
    `virtual users (peak): ${__ENV.VUS || 20}`,
    `chat turns: ${m.chat_turns.values.count} (${m.chat_turns.values.rate.toFixed(1)}/s)`,
    `chat latency ms: p50 ${line("http_req_duration{name:chat}", "med")}  p95 ${line("http_req_duration{name:chat}", "p(95)")}  p99 ${line("http_req_duration{name:chat}", "p(99)")}  max ${line("http_req_duration{name:chat}", "max")}`,
    `failed requests: ${(m.http_req_failed.values.rate * 100).toFixed(2)}%`,
    `checks passed: ${(m.checks.values.rate * 100).toFixed(2)}%`,
    "",
  ].join("\n");
  return {
    stdout: text,
    [`/loadtest/results/summary-${stamp}.json`]: JSON.stringify(data, null, 2),
    "/loadtest/results/latest.txt": text,
  };
}
