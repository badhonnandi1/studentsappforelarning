// k6 Stage 1 practice load test (07 §E, F.1 #6). Not run in CI, and not run for Build 3: no
// capacity figure is claimed until this has been run against staging.
//
//   k6 run -e BASE_URL=https://api.staging.example -e LEARNERS=./learners.json tests/load/practice.js
//
// 1,000 concurrent learners (one VU each). Each one starts a 10-question chapter session,
// answers one item every 40 s, and after each session reads the progress dashboard and the
// weekly national leaderboard, then starts the next one.
//
// Gates: answer save p95 < 150 ms and p99 < 400 ms; leaderboard read p95 < 50 ms; zero 5xx.
// DB time per answer (p95 < 25 ms) is not visible to k6: read it from the API's
// `db_time_ms` metric (or pg_stat_statements) over the run and record it in the build report.
//
// Preconditions (see BUILD_03_REPORT.md, "Load test"):
// - LEARNERS is a JSON array of {access_token, enrolment_id, track_id, exam_year, node_id}, one
//   per VU, for registered learners enrolled on a published track; node_id is a chapter with
//   live questions. Tokens must outlive the run (or be minted with a long TTL for it).
// - Quotas: the learners are on a paid plan, or the free-tier daily limits would answer 429.
// - Raise the T-read and T-write tiers through runtime config `ratelimit.overrides`.
import http from "k6/http";
import { check, sleep } from "k6";
import { SharedArray } from "k6/data";
import { Counter } from "k6/metrics";

const BASE = __ENV.BASE_URL || "http://127.0.0.1:8000";
const VUS = Number(__ENV.VUS || 1000);
const THINK_S = Number(__ENV.THINK_S || 40);
const ITEMS = 10;
const learners = new SharedArray("learners", () => JSON.parse(open(__ENV.LEARNERS || "./learners.json")));
const serverErrors = new Counter("server_errors");

export const options = {
  scenarios: {
    learners: {
      executor: "constant-vus", exec: "learner", vus: VUS, duration: __ENV.DURATION || "30m",
      gracefulStop: "60s",
    },
  },
  thresholds: {
    "http_req_duration{name:answer_save}": ["p(95)<150", "p(99)<400"],
    "http_req_duration{name:leaderboard}": ["p(95)<50"],
    "http_req_duration{name:session_start}": ["p(95)<200"],
    "server_errors": ["count==0"],
    "checks": ["rate>0.99"],
  },
};

function uuid4() {
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
  });
}

function call(method, path, body, me, name) {
  const params = {
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${me.access_token}` },
    tags: { name },
  };
  const res = http.request(method, `${BASE}${path}`, body ? JSON.stringify(body) : null, params);
  if (res.status >= 500) serverErrors.add(1, { name });
  return res;
}

function answer(me, sessionId, item, syncedAt, startedMs) {
  const options = item.options || [];
  const pick = options.length ? options[Math.floor(Math.random() * options.length)].label : null;
  const res = call("POST", `/v1/practice/sessions/${sessionId}/answers`, {
    answer_id: uuid4(), question_version_id: item.question_version_id, lang: item.lang,
    response: { selected: pick ? [pick] : [] }, time_spent_ms: THINK_S * 1000,
    answered_at: new Date().toISOString(),
    client: { last_server_sync: syncedAt, monotonic_since_sync_ms: Date.now() - startedMs },
  }, me, "answer_save");
  check(res, { "answer saved": (r) => r.status === 201 });
}

export function learner() {
  const me = learners[(__VU - 1) % learners.length];
  const start = call("POST", "/v1/practice/sessions", {
    client_session_id: uuid4(), enrolment_id: me.enrolment_id, kind: "chapter", mode: "learn",
    node_id: me.node_id, count: ITEMS,
  }, me, "session_start");
  if (!check(start, { "session started": (r) => r.status === 201 })) {
    sleep(THINK_S);
    return;
  }
  const session = start.json();
  const syncedAt = new Date().toISOString();
  const startedMs = Date.now();
  for (const item of session.items) {
    sleep(THINK_S * (0.75 + Math.random() * 0.5));
    answer(me, session.session_id, item, syncedAt, startedMs);
  }
  const dash = call("GET", `/v1/progress/dashboard?enrolment_id=${me.enrolment_id}`, null, me, "dashboard");
  check(dash, { "dashboard read": (r) => r.status === 200 });
  const board = call("GET", `/v1/leaderboards?track_id=${me.track_id}&exam_year=${me.exam_year}` +
    "&period=weekly&audience=national", null, me, "leaderboard");
  check(board, { "leaderboard read": (r) => r.status === 200 });
}
