import assert from "node:assert/strict";
import test from "node:test";
import { clearPaymentAttempt, paymentAttemptKey } from "../src/api/paymentIdempotency.ts";

test("retries reuse the key until the operation succeeds", () => {
  const values = new Map();
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
  let count = 0;
  const createKey = () => `key-${++count}`;
  const first = paymentAttemptKey(storage, "user", "DEPOSIT", "10.00", createKey);
  const retry = paymentAttemptKey(storage, "user", "DEPOSIT", "10.00", createKey);
  assert.equal(first.key, retry.key);
  assert.notEqual(paymentAttemptKey(storage, "user", "WITHDRAWAL", "10.00", createKey).key, first.key);
  assert.notEqual(paymentAttemptKey(storage, "other", "DEPOSIT", "10.00", createKey).key, first.key);
  clearPaymentAttempt(storage, first.storageKey, "another-attempt");
  assert.equal(storage.getItem(first.storageKey), first.key);
  clearPaymentAttempt(storage, first.storageKey, first.key);
  assert.notEqual(paymentAttemptKey(storage, "user", "DEPOSIT", "10.00", createKey).key, first.key);
});
