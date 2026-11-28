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

  try {
    const signedIn = await fetch(endpoint + "/auth/v1/user", {
      headers: { apikey: publicKey, Authorization: bearer },
    });
    if (!signedIn.ok) return reply(401, "sign_in_required");
    const role = await fetch(endpoint + "/rest/v1/rpc/beta_membership", {
      method: "POST",
      headers: { apikey: publicKey, Authorization: bearer, "Content-Type": "application/json" },
      body: "{}",
    });
    if (!role.ok || !(await role.json()).ownerMfa) return reply(403, "owner_mfa_required");
    if (Deno.env.get("BETA_INVITATIONS_ENABLED") !== "true") return reply(503, "invitations_disabled");
    const { email } = await req.json();
    if (typeof email !== "string" || email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      return reply(400, "invalid_email");
    }
    const audit = await fetch(endpoint + "/rest/v1/rpc/beta_owner_change", {
      method: "POST",
      headers: { apikey: publicKey, Authorization: bearer, "Content-Type": "application/json" },
      body: JSON.stringify({ action: "invite-request", target: null }),
    });
    if (!audit.ok) return reply(403, "invitation_not_authorized");
    const inviteUrl = new URL(endpoint + "/auth/v1/invite");
    inviteUrl.searchParams.set("redirect_to", new URL("/beta-auth.html", origin).href);
    const invite = await fetch(inviteUrl, {
      method: "POST",
      headers: { apikey: serviceKey, Authorization: "Bearer " + serviceKey, "Content-Type": "application/json" },
      body: JSON.stringify({ email }),
    });
    return invite.ok ? reply(200, "invite_requested") : reply(502, "invite_provider_failed");
  } catch {
    return reply(502, "invitation_unavailable");
  }
});
