// Real local API + provider + Docker workflow, deliberately no route mocking.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawn } = require('node:child_process');
const { chromium } = require('../../apps/web/node_modules/playwright');

const pointer = JSON.parse(fs.readFileSync(process.env.REPOSCOPE_UI_POINTER || 'artifacts/agent-upgrade/ui-current.json', 'utf8'));
const setup = JSON.parse(fs.readFileSync(path.join(pointer.root, 'setup.json'), 'utf8'));
const baseURL = `http://127.0.0.1:${setup.port}`;
const hash = value => crypto.createHash('sha256').update(JSON.stringify(value)).digest('hex');

function worker(label) {
  return new Promise((resolve, reject) => {
    const output = fs.openSync(path.join(pointer.root, label + '.log'), 'a');
    const python = process.env.REPOSCOPE_UI_PYTHON;
    const args = python ? [] : ['run', '--frozen', '--extra', 'agent', '--extra', 'models', '--extra', 'dev', 'python'];
    args.push(...(process.env.REPOSCOPE_UI_WORKER ? [process.env.REPOSCOPE_UI_WORKER] : ['-c',
      'from reposcope.config import Settings; from reposcope.graph.store import Store; from reposcope.jobs.worker import Worker; Worker(Store(Settings())).once()']));
    const child = spawn(python || 'uv', args,
      { env: { ...process.env, REPOSCOPE_HOME: pointer.home }, stdio: ['ignore', output, output] });
    child.on('error', reject);
    child.on('exit', code => { fs.closeSync(output); code === 0 ? resolve() : reject(new Error(`Worker exited ${code}`)); });
  });
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const evidence = { scope: 'Real API, model and Docker UI probe; not independently reviewed semantic quality', errors, started: new Date().toISOString() };
  try {
    const created = await page.request.post(`${baseURL}/api/analyses`, { data: {
      repo_id: 'fixture-01', base: setup.case.base, head: setup.case.head, agent: true, agent_backend: 'langgraph', allow_tests: false,
      question: 'Use the registered base/head test validation to determine whether this change is detected by existing tests. Request authorization if needed. Then explain the actual test feedback and preserve unknown behavior.'
    } });
    if (!created.ok()) throw new Error(await created.text());
    evidence.run_id = (await created.json()).run_id;
    evidence.url = `${baseURL}/?run=${evidence.run_id}`;
    await worker('first-worker');
    const before = await (await page.request.get(`${baseURL}/api/analyses/${evidence.run_id}`)).json();
    evidence.before_approval = { status: before.status, phase: before.report?.metadata?.agent?.phase };
    if (before.status !== 'awaiting_input') throw new Error(`Expected awaiting_input, got ${before.status}`);
    await page.goto(evidence.url);
    await page.getByRole('button', { name: '授权本次验证', exact: true }).waitFor({ timeout: 20000 });
    await page.locator('.agent-panel').screenshot({ path: path.join(pointer.root, 'awaiting-approval.png') });
    await page.getByRole('button', { name: '授权本次验证', exact: true }).click();
    await worker('second-worker');
    await page.reload();
    await page.locator('.agent-answer').waitFor({ timeout: 20000 });
    const after = await (await page.request.get(`${baseURL}/api/analyses/${evidence.run_id}`)).json();
    evidence.after_approval = { status: after.status, phase: after.report?.metadata?.agent?.phase,
      reason: after.report?.metadata?.agent?.completion_reason, answer: after.report?.agent_answer,
      comparisons: after.report?.executions?.filter(row => row.kind === 'comparison').length,
      usage: after.report?.metadata?.agent?.usage };
    if (after.status !== 'completed' || evidence.after_approval.comparisons !== 1) throw new Error('Validation did not complete exactly once');
    await page.locator('.agent-panel').screenshot({ path: path.join(pointer.root, 'investigation-answer.png') });
    await page.locator('.impact-list .impact').first().click();
    await page.locator('.source').waitFor();
    await page.locator('.detail-panel').screenshot({ path: path.join(pointer.root, 'source-evidence.png') });
    const replay = await (await page.request.get(`${baseURL}/api/analyses/${evidence.run_id}/agent/replay`)).json();
    evidence.offline_replay = { external_requests: replay.external_requests, action_count: replay.actions.length };
    const originalHash = hash(after.report);
    await page.getByLabel('围绕此分析追问').fill('Which behavior remains unverified? Answer with the available source evidence; do not request additional test execution.');
    await page.getByRole('button', { name: '创建追问任务', exact: true }).click();
    await page.waitForURL(url => url.searchParams.get('run') !== evidence.run_id);
    evidence.child_run_id = new URL(page.url()).searchParams.get('run');
    await worker('followup-worker');
    const child = await (await page.request.get(`${baseURL}/api/analyses/${evidence.child_run_id}`)).json();
    const unchanged = await (await page.request.get(`${baseURL}/api/analyses/${evidence.run_id}`)).json();
    evidence.followup = { status: child.status, parent_run_id: child.payload.parent_run_id,
      same_base: child.payload.base === after.report.base.commit_sha, same_head: child.payload.head === after.report.head.commit_sha,
      allow_tests: child.payload.allow_tests, parent_unchanged: hash(unchanged.report) === originalHash,
      execution_count: child.report?.executions?.length, reason: child.report?.metadata?.agent?.completion_reason,
      usage: child.report?.metadata?.agent?.usage };
    if (!evidence.followup.parent_unchanged || child.payload.allow_tests) throw new Error('Follow-up changed parent or inherited execution authorization');
    evidence.checks = {
      approval_resumed: evidence.before_approval.status === 'awaiting_input' && evidence.after_approval.status === 'completed',
      validation_once: evidence.after_approval.comparisons === 1,
      answer_completed: evidence.after_approval.reason === 'model_finished' && evidence.after_approval.answer?.reference_validation === 'passed',
      parent_preserved: evidence.followup.parent_unchanged,
      followup_isolated: !evidence.followup.allow_tests && evidence.followup.execution_count === 0,
      followup_completed: child.status === 'completed' && evidence.followup.reason === 'model_finished',
      no_page_errors: errors.length === 0,
    };
    await page.goto(evidence.url);
    await page.locator('.agent-answer').waitFor({ timeout: 20000 });
    await page.screenshot({ path: path.join(pointer.root, 'desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 640, height: 1100 });
    await page.screenshot({ path: path.join(pointer.root, 'narrow.png'), fullPage: true });
    evidence.checks.no_horizontal_overflow = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    evidence.status = Object.values(evidence.checks).every(Boolean) ? 'completed' : 'partial';
    if (evidence.status !== 'completed') process.exitCode = 1;
  } catch (error) {
    evidence.status = 'failed'; evidence.failure = error.message; process.exitCode = 1;
  } finally {
    evidence.finished = new Date().toISOString();
    fs.writeFileSync(path.join(pointer.root, 'ui-verification.json'), JSON.stringify(evidence, null, 2) + '\n');
    console.log(JSON.stringify({ output: path.join(pointer.root, 'ui-verification.json'), ...evidence }));
    await browser.close();
  }
})();
