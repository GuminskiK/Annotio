import assert from "node:assert/strict";
import { after, test } from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({
  server: { middlewareMode: true, hmr: false, ws: false },
  optimizeDeps: { noDiscovery: true },
  appType: "custom",
});
after(() => server.close());

const { AccountRoles } = await server.ssrLoadModule(
  "/src/pages/dashboard/Profile/ProfileSettings.tsx",
);

function buttons(user, roleUpdating = null) {
  const html = renderToStaticMarkup(React.createElement(AccountRoles, {
    user,
    roleUpdating,
    onAddRole: () => {},
  }));
  return [...html.matchAll(/<button\b([^>]*)>(.*?)<\/button>/g)].map((match) => ({
    disabled: /\bdisabled=""/.test(match[1]),
    text: match[2],
  }));
}

test("administrators have both role buttons disabled even without explicit roles", () => {
  const result = buttons({ roles: ["worker"], is_superuser: true });
  assert.deepEqual(result.map((button) => button.disabled), [true, true]);
  assert.ok(result.every((button) => button.text.includes("admin access")));
});

test("ordinary users can add missing roles and cannot re-add existing roles", () => {
  assert.deepEqual(
    buttons({ roles: ["worker"], is_superuser: false }).map((button) => button.disabled),
    [false, false],
  );
  assert.deepEqual(
    buttons({ roles: ["worker", "auditor"], is_superuser: false }).map((button) => button.disabled),
    [true, false],
  );
  assert.deepEqual(
    buttons({ roles: ["worker", "auditor", "requester"], is_superuser: false }).map((button) => button.disabled),
    [true, true],
  );
  assert.deepEqual(
    buttons({ roles: ["worker"], is_superuser: false }, "auditor").map((button) => button.disabled),
    [true, true],
  );
});
