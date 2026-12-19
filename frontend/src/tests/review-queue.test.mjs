import assert from "node:assert/strict";
import test from "node:test";
import { filterAndSortReviewQueue, formatTimeRemaining } from "../src/pages/tasks/reviewQueueHelpers.ts";

const items = [
  { assignment_id: "a", campaign_title: "Konie", submitted_at: "2026-01-01T10:00:00Z", auto_accept_at: "2026-01-03T10:00:00Z" },
  { assignment_id: "b", campaign_title: "Samochody", submitted_at: "2026-01-01T11:00:00Z", auto_accept_at: "2026-01-01T12:00:00Z" },
  { assignment_id: "c", campaign_title: "Małe KONIE", submitted_at: null, auto_accept_at: null },
];

test("review queue filters by campaign and sorts submitted dates and deadlines", () => {
  const ids = (name, sort) => filterAndSortReviewQueue(items, name, sort).map((item) => item.assignment_id);
  assert.deepEqual(ids(" konie ", "submitted_desc"), ["a", "c"]);
  assert.deepEqual(ids("", "submitted_asc"), ["a", "b", "c"]);
  assert.deepEqual(ids("", "submitted_desc"), ["b", "a", "c"]);
  assert.deepEqual(ids("", "deadline_asc"), ["b", "a", "c"]);
  assert.deepEqual(ids("", "deadline_desc"), ["a", "b", "c"]);
  assert.deepEqual(ids("missing", "submitted_asc"), []);
  assert.deepEqual(items.map((item) => item.assignment_id), ["a", "b", "c"]);
});

test("remaining time handles missing, upcoming and elapsed deadlines", () => {
  const now = Date.parse("2026-01-01T10:00:00Z");
  assert.equal(formatTimeRemaining(null, now), "—");
  assert.equal(formatTimeRemaining("invalid", now), "—");
  assert.equal(formatTimeRemaining("2026-01-02T11:01:00Z", now), "1d 1h 1m");
  assert.equal(formatTimeRemaining("2026-01-01T10:00:01Z", now), "1m");
  assert.equal(formatTimeRemaining("2026-01-01T09:00:00Z", now), "Due (awaiting auto-approval)");
});
