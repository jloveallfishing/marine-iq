import { test } from "node:test";
import assert from "node:assert/strict";

test("invitation endpoint authorizes owner MFA and defers duplicate, quota and delivery state to SQL", async t => {
  const origin = "https://app.example.invalid";
  const actor = "00000000-0000-4000-8000-000000000001";
  const env = new Map(Object.entries({
    BETA_APP_ORIGIN: origin, SUPABASE_URL: "https://auth.example.invalid",
    SUPABASE_ANON_KEY: "mock-public", SUPABASE_SERVICE_ROLE_KEY: "mock-secret",
    BETA_INVITE_TTL_SECONDS: "3600",
  }));
  let handler, ownerMfa = false, authenticated = true, provider = 200;
  let reservation = "reserved";
  const outcomes = [], reservations = [];
  let providerCalls = 0;
  t.mock.method(globalThis, "fetch", async (url, options) => {
    const path = new URL(url).pathname;
    if (path === "/auth/v1/user") return Response.json({id:actor}, {status:authenticated ? 200 : 401});
    if (path.endsWith("/beta_membership")) return Response.json({ ownerMfa });
    assert.equal(options.headers.Authorization,"Bearer mock-secret");
    const body = JSON.parse(options.body);
    if (path.endsWith("/beta_invitation_reserve")) {
      reservations.push(body);
      assert.equal(body.p_actor,actor);
      return Response.json({code:reservation,attempt:"synthetic-attempt"});
    }
    if (path.endsWith("/beta_invitation_finish")) {
      assert.equal(body.p_attempt,"synthetic-attempt");
      assert.equal(body.p_ttl,3600);
      outcomes.push(body.p_result);
      return Response.json(body.p_result);
    }
    assert.equal(path,"/auth/v1/invite");
    providerCalls++;
    assert.equal(new URL(url).searchParams.get("redirect_to"),origin+"/beta-auth.html?flow=invite");
    assert.deepEqual(body,{email:"synthetic@example.invalid"});
    if (provider === "timeout") throw Error("Synthetic timeout");
    return new Response(null,{status:provider});
  });
  globalThis.Deno = {env:{get:key=>env.get(key)},serve:callback=>{handler=callback;}};
  await import("../supabase/functions/beta-admin/index.ts");
  const send = (from=origin, override={}) => handler(new Request(origin, {
    method:"POST",headers:{Origin:from,Authorization:"Bearer mock-token"},
    body:JSON.stringify({action:"send",email:" Synthetic@Example.invalid ",membership:"lifetime",...override}),
  }));
  assert.equal((await send("https://other.example.invalid")).status,403);
  authenticated=false;
  assert.equal((await send()).status,401);
  authenticated=true;
  assert.equal((await send()).status,403);
  ownerMfa=true;
  assert.equal((await send()).status,503);
  env.set("BETA_INVITATIONS_ENABLED","true");
  assert.equal((await send(origin,{membership:"dated",expiration:"2020-01-01"})).status,400);
  assert.equal(providerCalls,0);
  assert.deepEqual(await (await send()).json(),{code:"submitted"});
  assert.equal(reservations.at(-1).p_membership,"lifetime");
  reservation="invitation_exists";
  assert.deepEqual(await (await send()).json(),{code:"invitation_exists"});
  reservation="rate_limited";
  assert.deepEqual(await (await send(origin,{action:"resend"})).json(),{code:"rate_limited"});
  assert.equal(providerCalls,1);
  reservation="reserved";
  provider=429;
  assert.deepEqual(await (await send(origin,{action:"resend"})).json(),{code:"failed"});
  assert.equal(reservations.at(-1).p_membership,null);
  provider="timeout";
  assert.deepEqual(await (await send()).json(),{code:"unknown"});
  assert.deepEqual(outcomes,["submitted","failed","unknown"]);
  assert.equal(providerCalls,3);
});
