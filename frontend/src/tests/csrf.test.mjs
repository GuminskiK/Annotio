import assert from "node:assert/strict";
import { after, test } from "node:test";
import { createServer } from "vite";

const server = await createServer({
  server: { middlewareMode: true, hmr: false, ws: false },
  optimizeDeps: { noDiscovery: true },
  appType: "custom",
});
after(() => server.close());

const { api } = await server.ssrLoadModule("/src/api/axiosClient.ts");

test("mutations use the session CSRF token and refresh it after login", async () => {
  const requests = [];
  let tokenNumber = 0;
  api.defaults.adapter = async (config) => {
    requests.push(config);
    return {
      data: config.url === "/api/auth/csrf"
        ? { csrf_token: `token-${++tokenNumber}` }
        : {},
      status: 200,
      statusText: "OK",
      headers: {},
      config,
    };
  };

  await api.get("/api/resource");
  await api.post("/api/resource");
  await api.put("/api/resource");
  await api.patch("/api/resource");
  await api.delete("/api/resource");
  await api.post("/api/auth/login");
  await api.post("/api/resource");

  assert.deepEqual(requests.map(({ url }) => url), [
    "/api/resource",
    "/api/auth/csrf",
    "/api/resource",
    "/api/resource",
    "/api/resource",
    "/api/resource",
    "/api/auth/login",
    "/api/auth/csrf",
    "/api/resource",
  ]);
  assert.equal(requests[0].headers.get("X-CSRF-Token"), undefined);
  for (const request of requests.slice(2, 7)) {
    assert.equal(request.headers.get("X-CSRF-Token"), "token-1");
  }
  assert.equal(requests[8].headers.get("X-CSRF-Token"), "token-2");
});
