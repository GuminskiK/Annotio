import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { createServer } from "vite";

let server;
let ExportJobRow;

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: "custom" });
  ({ ExportJobRow } = await server.ssrLoadModule("/src/pages/exports/ExportJobsPage.tsx"));
});

after(async () => {
  await server?.close();
});

const ready = {
  id: "export-id",
  task_id: "task-id",
  campaign_id: null,
  new_only: false,
  status: "READY",
  progress_percentage: 100,
  size_bytes: 1024,
  created_at: "2026-01-01T10:00:00Z",
  expires_at: "2999-01-01T10:00:00Z",
  downloaded_at: null,
  error_message: null,
};

function render(job, pending = false) {
  return renderToStaticMarkup(createElement(
    MemoryRouter,
    null,
    createElement("table", null, createElement("tbody", null,
      createElement(ExportJobRow, { job, highlighted: false, pending, onRetry() {}, onConfirmDownload() {} }),
    )),
  ));
}

test("ready exports display a table row with progress, status and source", () => {
  const html = render(ready);
  const text = html.replace(/<[^>]*>/g, "");
  assert.match(html, /<tr[^>]*>/);
  assert.match(text, /Preparation: 100% · ready/);
  assert.doesNotMatch(html, /<progress/);
  assert.match(html, /href="\/tasks\/task-id\/details"/);
  assert.doesNotMatch(text, /task-id|export-id/);
  assert.match(text, /Download ZIP/);
  assert.match(text, /Confirm download/);
  assert.doesNotMatch(text, /Generate again/);
});

test("queued and expired exports retain their appropriate actions", () => {
  const queued = render({ ...ready, campaign_id: "campaign-id", task_id: null, status: "QUEUED", progress_percentage: 12, expires_at: null });
  assert.match(queued, /href="\/campaigns\/campaign-id"/);
  assert.match(queued.replace(/<[^>]*>/g, ""), /Preparation: 12% · queued/);
  assert.doesNotMatch(queued, /Download ZIP|Confirm download|Generate again/);

  const expired = render({ ...ready, status: "EXPIRED" });
  assert.match(expired, /Confirm download/);
  assert.match(expired, /Generate again/);
  assert.doesNotMatch(expired, /Download ZIP/);

  const elapsed = render({ ...ready, expires_at: "2000-01-01T00:00:00Z" });
  assert.match(elapsed.replace(/<[^>]*>/g, ""), /Preparation: 100% · expired/);
  assert.match(elapsed, /Generate again/);
});
