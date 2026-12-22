import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let TaskDetailsSummary;

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: "custom" });
  ({ TaskDetailsSummary } = await server.ssrLoadModule("/src/pages/tasks/TaskDetailsSummary.tsx"));
});

after(async () => {
  await server?.close();
});

const task = {
  data_json: { instruction: "Example task" },
  reward: "1",
  time_limit_minutes: 30,
  required_assignments: 1,
  max_assignments_per_worker: 1,
  task_content_type: "text",
  task_answer_type: "text",
  active: true,
};

function render(actions = {}) {
  return renderToStaticMarkup(createElement(TaskDetailsSummary, {
    task, statusPending: false, statusOpen: false, onStatusOpenChange() {}, ...actions,
  }));
}

test("copy and end actions appear beside the title and availability", () => {
  const html = render({ onCopy() {}, onEnd() {} });
  const title = html.indexOf("Example task");
  const copy = html.indexOf('aria-label="Create a copy"');
  const availability = html.indexOf("Availability: ");
  const end = html.indexOf('aria-label="End task"');
  assert.ok(title >= 0 && title < copy && copy < availability && availability < end);
  assert.doesNotMatch(html, /aria-label="Delete draft task"/);
});

test("only permitted actions are displayed, including deleting a draft", () => {
  const draft = render({ onDelete() {} });
  assert.match(draft, /aria-label="Delete draft task"/);
  assert.doesNotMatch(draft, /aria-label="End task"|aria-label="Create a copy"/);
  assert.doesNotMatch(render(), /aria-label="End task"|aria-label="Delete draft task"|aria-label="Create a copy"/);
});
