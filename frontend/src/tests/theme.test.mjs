import assert from "node:assert/strict";
import test from "node:test";

test("theme initializes and follows saved and system preferences", async () => {
  const previousWindow = globalThis.window;
  const previousDocument = globalThis.document;
  const previousStorage = globalThis.localStorage;
  const browser = new EventTarget();
  const systemTheme = new EventTarget();
  systemTheme.matches = false;
  browser.matchMedia = () => systemTheme;
  const classes = new Set();
  const root = {
    classList: {
      add: (...values) => values.forEach((value) => classes.add(value)),
      remove: (...values) => values.forEach((value) => classes.delete(value)),
    },
    style: {},
  };
  let savedTheme = null;
  globalThis.window = browser;
  globalThis.document = { documentElement: root };
  globalThis.localStorage = { getItem: () => savedTheme };

  const notifyStorage = (key) => {
    const event = new Event("storage");
    Object.defineProperty(event, "key", { value: key });
    browser.dispatchEvent(event);
  };

  try {
    await import("../src/theme.ts");
    assert.deepEqual([...classes], ["dark"]);
    assert.equal(root.style.colorScheme, "dark");

    savedTheme = "light";
    notifyStorage("theme");
    assert.deepEqual([...classes], ["light"]);
    assert.equal(root.style.colorScheme, "light");

    savedTheme = "system";
    systemTheme.matches = true;
    notifyStorage("theme");
    assert.deepEqual([...classes], ["dark"]);

    systemTheme.matches = false;
    systemTheme.dispatchEvent(new Event("change"));
    assert.deepEqual([...classes], ["light"]);
    assert.equal(root.style.colorScheme, "light");

    savedTheme = null;
    notifyStorage(null);
    assert.deepEqual([...classes], ["dark"]);
  } finally {
    globalThis.window = previousWindow;
    globalThis.document = previousDocument;
    globalThis.localStorage = previousStorage;
  }
});
