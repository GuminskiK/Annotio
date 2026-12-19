import assert from "node:assert/strict";
import { after, test } from "node:test";
import axios, { AxiosError } from "axios";
import { createServer } from "vite";

const server = await createServer({
  server: { middlewareMode: true, hmr: false, ws: false },
  optimizeDeps: { noDiscovery: true },
  appType: "custom",
});
after(() => server.close());

const { api } = await server.ssrLoadModule("/src/api/axiosClient.ts");
const { setup2FA, enable2FA, disable2FA } = await server.ssrLoadModule(
  "/src/api/auth/totp.ts",
);

test("2FA requests include the session CSRF token", async () => {
  const requests = [];
  const adapter = async (config) => {
    requests.push(config);
    return {
      data: config.url === "/api/auth/csrf" ? { csrf_token: "test-csrf" } : {},
      status: 200,
      statusText: "OK",
      headers: {},
      config,
    };
  };
  axios.defaults.adapter = adapter;
  api.defaults.adapter = adapter;

  await setup2FA();
  await enable2FA("123456");
  await disable2FA("BACKUP12");

  assert.deepEqual(requests.map((request) => request.url), [
    "/api/auth/csrf",
    "/api/2fa/setup",
    "/api/2fa/enable",
    "/api/2fa/disable",
  ]);
  for (const request of requests.slice(1)) {
    assert.equal(request.headers.get("X-CSRF-Token"), "test-csrf");
  }
  assert.deepEqual(JSON.parse(requests[2].data), { code: "123456" });
  assert.deepEqual(JSON.parse(requests[3].data), { code: "BACKUP12" });
});

test("invalid 2FA codes do not log out the user, but expired sessions do", async () => {
  const previousWindow = globalThis.window;
  const events = new EventTarget();
  globalThis.window = events;
  let unauthorized = 0;
  events.addEventListener("auth:unauthorized", () => { unauthorized += 1; });

  let detail = "Invalid 2FA code";
  api.defaults.adapter = async (config) => {
    const response = {
      data: { detail },
      status: 401,
      statusText: "Unauthorized",
      headers: {},
      config,
    };
    throw new AxiosError("Unauthorized", undefined, config, undefined, response);
  };

  try {
    await assert.rejects(enable2FA("000000"));
    await assert.rejects(disable2FA("000000"));
    assert.equal(unauthorized, 0);

    detail = "No valid session or API keySS";
    await assert.rejects(enable2FA("000000"));
    assert.equal(unauthorized, 1);
  } finally {
    globalThis.window = previousWindow;
  }
});
