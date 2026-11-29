const origin = Deno.env.get("BETA_APP_ORIGIN");
const endpoint = Deno.env.get("SUPABASE_URL");
const publicKey = Deno.env.get("SUPABASE_ANON_KEY");
const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");

Deno.serve(async (req) => {
  const headers = {
    "Access-Control-Allow-Origin": origin ?? "null",
    "Access-Control-Allow-Headers": "authorization, content-type, apikey, x-client-info",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Cache-Control": "no-store",
    "Vary": "Origin",
  };
  const reply = (status: number, code: string) => Response.json({ code }, { status, headers });
  if (!origin || req.headers.get("Origin") !== origin) return reply(403, "origin_denied");
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers });
  if (req.method !== "POST") return reply(405, "method_denied");
  if (!endpoint || !publicKey || !serviceKey) return reply(503, "unconfigured");
  const bearer = req.headers.get("Authorization");
  if (!bearer?.startsWith("Bearer ")) return reply(401, "sign_in_required");

  const rpc = (name: string, body: object, privileged = false) => fetch(endpoint + "/rest/v1/rpc/" + name, {
    method: "POST", signal: AbortSignal.timeout(12000),
    headers: {
      apikey: privileged ? serviceKey : publicKey,
      Authorization: privileged ? "Bearer " + serviceKey : bearer,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  try {
    const signedIn = await fetch(endpoint + "/auth/v1/user", {
      signal: AbortSignal.timeout(12000), headers: { apikey: publicKey, Authorization: bearer },
    });
    if (!signedIn.ok) return reply(401, "sign_in_required");
    const user = await signedIn.json();
    const role = await rpc("beta_membership", {});
    if (!role.ok || !(await role.json()).ownerMfa) return reply(403, "owner_mfa_required");
    if (Deno.env.get("BETA_INVITATIONS_ENABLED") !== "true") return reply(503, "invitations_disabled");
    const ttl = Number(Deno.env.get("BETA_INVITE_TTL_SECONDS"));
    if (!Number.isInteger(ttl) || ttl < 60 || ttl > 86400) return reply(503, "unconfigured");
    let input;
    try {
      const raw = await req.text();
      if (raw.length > 2048) return reply(400, "invalid_request");
      input = JSON.parse(raw);
    } catch { return reply(400, "invalid_request"); }
    const email = typeof input?.email === "string" ? input.email.trim().toLowerCase() : "";
    if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return reply(400, "invalid_email");
    if (!["send", "resend"].includes(input.action)) return reply(400, "invalid_request");
    const resend = input.action === "resend";
    if (!resend && (!["free", "lifetime", "dated"].includes(input.membership)
        || (input.membership === "dated" && (typeof input.expiration !== "string"
          || !Number.isFinite(Date.parse(input.expiration)) || Date.parse(input.expiration) <= Date.now()))
        || (input.membership !== "dated" && input.expiration != null))) return reply(400, "invalid_membership");
    const reservation = await rpc("beta_invitation_reserve", {
      p_actor: user.id, p_email: email, p_resend: resend,
      p_membership: resend ? null : input.membership,
      p_expiration: !resend && input.membership === "dated" ? input.expiration : null,
    }, true);
    if (!reservation.ok) return reply(502, "invitation_unavailable");
    const { code, attempt } = await reservation.json();
    if (code !== "reserved") return reply(200, code);
    const inviteUrl = new URL(endpoint + "/auth/v1/invite");
    inviteUrl.searchParams.set("redirect_to", new URL("/beta-auth.html?flow=invite", origin).href);
    let outcome = "unknown";
    try {
      const invite = await fetch(inviteUrl, {
        method: "POST", signal: AbortSignal.timeout(12000),
        headers: { apikey: serviceKey, Authorization: "Bearer " + serviceKey, "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });
      outcome = invite.ok ? "submitted" : invite.status < 500 ? "failed" : "unknown";
    } catch {
      // A timed-out request may already have reached the provider. Do not retry it.
    }
    const completed = await rpc("beta_invitation_finish", {
      p_email: email, p_attempt: attempt, p_result: outcome, p_ttl: ttl,
    }, true);
    return reply(200, completed.ok ? await completed.json() : "unknown");
  } catch {
    return reply(502, "invitation_unavailable");
  }
});
