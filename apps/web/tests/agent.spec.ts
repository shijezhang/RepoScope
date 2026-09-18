import { test, expect } from "@playwright/test";

// UI contract fixtures, not model/semantic evaluation.
const report = {
  run_id: "agent-contract", revision: 2,
  base: { snapshot_id: "b", commit_sha: "1111111111" }, head: { snapshot_id: "h", commit_sha: "2222222222" },
  changes: [], impacts: [], claims: [], limitations: ["Dynamic behavior remains unknown"],
  test_plan: { plan_id: "p", nodeids: [], status: "collection_required", reasons: [] }, executions: [], completeness: "partial",
  agent_answer: { summary: "A cited investigation answer", completeness: "partial", semantic_validation: "not_independently_reviewed",
    claims: [{ claim_id: "c1", text: "Potential structural impact", status: "inferred", evidence_ids: ["e1"] }],
    unknowns: ["Untested behavior"], next_steps: ["Review the pending path"] },
};
const detail = {
  state: { phase: "done", version: 7, reason: "model_finished",
    plan: { goal: "Investigate the change", next_action: "Finish", hypotheses: [{ hypothesis_id: "h1", statement: "Potential impact",
      status: "open", evidence_ids: ["e1"], counterevidence_ids: [], gaps: [{ question: "Is the path covered?", kind: "behavior", resolved: false }] }] } },
  usage: { input_tokens: 1000, output_tokens: 200, charged_tokens: 1200, decisions: 3, tools: 2, active_seconds: 2.5, unknown_usage: 0 },
  events: [{ event_id: 1, kind: "tool_result", state: "act", timestamp: 1789757000, tool: "read_evidence", status: "ok", evidence_ids: ["e1"] }],
};

test("answer evidence, trace export and same-snapshot follow-up", async ({ page }) => {
  let followup: Record<string, unknown> | undefined;
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/repositories" || path === "/api/analyses") return route.fulfill({ json: [] });
    if (path.endsWith("/events")) return route.fulfill({ contentType: "text/event-stream", body: "" });
    if (path.endsWith("/agent")) return route.fulfill({ json: detail });
    if (path.endsWith("/followups")) { followup = route.request().postDataJSON(); return route.fulfill({ json: { run_id: "child-run" } }); }
    if (path === "/api/evidence/e1") return route.fulfill({ json: { path: "calc.py", snapshot_id: "b", start: 1, end: 2, source: "def total(x):\n    return x" } });
    return route.fulfill({ json: { run_id: "agent-contract", status: "completed", payload: { agent: true, agent_backend: "durable" }, report } });
  });
  await page.goto("/?run=agent-contract");
  await expect(page.getByRole("heading", { name: "Agent 调查", exact: true })).toBeVisible();
  await expect(page.getByText("A cited investigation answer")).toBeVisible();
  await page.getByRole("button", { name: "支持证据 1", exact: true }).click();
  await expect(page.locator(".source")).toContainText("def total(x):");
  await expect(page.getByRole("link", { name: /导出离线回放/ })).toHaveAttribute("href", "/api/analyses/agent-contract/agent/replay");
  await page.getByLabel("围绕此分析追问").fill("What is still unknown?");
  await page.getByRole("button", { name: "创建追问任务", exact: true }).click();
  expect(followup).toEqual({ question: "What is still unknown?" });
  await expect(page).toHaveURL(/run=child-run/);
});

test("approval is versioned and bound to the pending validation scope", async ({ page }) => {
  let submitted: Record<string, unknown> | undefined;
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/repositories" || path === "/api/analyses") return route.fulfill({ json: [] });
    if (path.endsWith("/events")) return route.fulfill({ contentType: "text/event-stream", body: "" });
    if (path.endsWith("/resume")) { submitted = route.request().postDataJSON(); return route.fulfill({ json: { status: "queued" } }); }
    if (path.endsWith("/agent")) return route.fulfill({ json: { ...detail, state: { ...detail.state, phase: "await_input",
      approval: { status: "pending", scope_hash: "frozen-scope", profile_id: "fixture", expires_at: 9999999999,
        base: report.base, head: report.head } } } });
    return route.fulfill({ json: { run_id: "agent-contract", status: "awaiting_input", payload: { agent: true, agent_backend: "langgraph" }, report } });
  });
  await page.goto("/?run=agent-contract");
  await page.getByRole("button", { name: "授权本次验证", exact: true }).click();
  expect(submitted).toEqual({ version: 7, action: "approve", scope_hash: "frozen-scope" });
});

test("trace service failure is visible and does not remove the deterministic report", async ({ page }) => {
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/repositories" || path === "/api/analyses") return route.fulfill({ json: [] });
    if (path.endsWith("/events")) return route.fulfill({ contentType: "text/event-stream", body: "" });
    if (path.endsWith("/agent")) return route.fulfill({ status: 503, json: { message: "Trace temporarily unavailable" } });
    return route.fulfill({ json: { run_id: "agent-contract", status: "completed", payload: { agent: true, agent_backend: "durable" }, report } });
  });
  await page.goto("/?run=agent-contract");
  await expect(page.getByRole("alert")).toContainText("Trace temporarily unavailable");
  await expect(page.getByRole("heading", { name: "结论概览", exact: true })).toBeVisible();
});
