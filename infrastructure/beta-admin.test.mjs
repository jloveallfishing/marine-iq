import { test } from "node:test";
import assert from "node:assert/strict";

test("invitation handler verifies Origin, the session and owner MFA, with delivery disabled by default", async t => {
  const origin = "https://app.example.invalid";
  const env = new Map(Object.entries({
    BETA_APP_ORIGIN: origin, SUPABASE_URL: "https://auth.example.invalid",
    SUPABASE_ANON_KEY: "mock-public", SUPABASE_SERVICE_ROLE_KEY: "mock-secret",
  }));
  let handler;
  let ownerMfa = false;
  let authenticated = true;
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    const path = new URL(url).pathname;
    calls.push(path);
    if (path === "/auth/v1/user") return new Response(null, { status: authenticated ? 200 : 401 });
    if (path.endsWith("/beta_membership")) return Response.json({ ownerMfa });
    if (path.endsWith("/beta_owner_change")) return new Response(null, { status: 204 });
    assert.equal(options.headers.Authorization, "Bearer mock-secret");
    assert.equal(new URL(url).searchParams.get("redirect_to"), origin + "/beta-auth.html");
    assert.equal(JSON.parse(options.body).email, "synthetic@example.invalid");
    return new Response(null, { status: 200 });
  });
  globalThis.Deno = { env: { get: key => env.get(key) }, serve: callback => { handler = callback; } };
  await import("../supabase/functions/beta-admin/index.ts");
  const send = (from = origin) => handler(new Request(origin, {
    method: "POST", headers: { Origin: from, Authorization: "Bearer mock-token" },
    body: JSON.stringify({ email: "synthetic@example.invalid" }),
  }));
  assert.equal((await send("https://other.example.invalid")).status, 403);
  authenticated = false;
  assert.equal((await send()).status, 401);
  authenticated = true;
  assert.equal((await send()).status, 403);
  ownerMfa = true;
  assert.equal((await send()).status, 503);
  assert.ok(!calls.includes("/auth/v1/invite"));
  env.set("BETA_INVITATIONS_ENABLED", "true");
  assert.equal((await send()).status, 200);
  assert.deepEqual(calls.slice(-2), ["/rest/v1/rpc/beta_owner_change", "/auth/v1/invite"]);
});
