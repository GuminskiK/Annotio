import assert from "node:assert/strict";
import test from "node:test";
import { availableViewModes, highestViewMode } from "../src/components/viewMode.ts";

test("the highest available role determines the default view", () => {
  const user = (roles, is_superuser = false) => ({ roles, is_superuser });
  assert.equal(highestViewMode(user(["worker"])), "worker");
  assert.equal(highestViewMode(user(["worker", "auditor"])), "auditor");
  assert.equal(highestViewMode(user(["worker", "requester", "auditor"])), "requester");
  assert.equal(highestViewMode(user(["worker"], true)), "requester");
  assert.equal(highestViewMode(user([])), "worker");
  assert.deepEqual(availableViewModes(user(["worker", "auditor", "requester"])), [
    "worker", "auditor", "requester",
  ]);
});
