# MarineCast 3.3.0 customer accounts

For 3.3.1 account isolation, sync and activation, see [private account storage](PRIVATE-ACCOUNT-STORAGE.md).
The customer page is linked from More. The separate owner page requires an active
owner record and a verified AAL2 Supabase session. The interface never receives
or uses a service-role key. The repository version of beta-config.json is empty.
The development build leaves authentication disabled. A future, approved staging
or beta build accepts MARINECAST_SUPABASE_URL (the HTTPS origin) and
MARINECAST_SUPABASE_PUBLIC_KEY (an sb_publishable_ key) through the build script.
MARINECAST_RECOVERY_ENABLED and MARINECAST_INVITATIONS_ENABLED default to false.
Invitation delivery additionally requires BETA_INVITATIONS_ENABLED=true on the
existing Edge Function. Public registration remains disabled in Supabase.

## Privacy and offline access

Fishing logs, active trips, favorite locations and preferences stay in the existing
device-local workspace. Signing in neither imports nor reveals a customer's
cloud fishing records. This release provides no automatic cloud sync or upload.
The owner dashboard receives account email, account state, complimentary grants,
feedback text and administrative history. It has no access to customer backup
rows or coordinates. Feedback is optional and includes no automatically attached
coordinates. Free text can still contain anything the reporter chooses to type.

The device-local workspace belongs to the browser profile. People sharing that
profile can see its local fishing data even after logging out. Use separate
browser profiles for sensitive data. Signed-in views and credentials are kept
in the account tab, and switching clears account views without changing the
local workspace. Same-origin tabs react to a logout/switch notification. Access
and refresh tokens are stored in sessionStorage and may be accessible to
same-origin JavaScript or a person with access to the device. In offline sign-out,
the local credentials are cleared but server revocation cannot be confirmed.
Account and owner pages require an online connection. The main app remains
available offline via its existing worker. Signed photo URLs are short-lived and
an issued URL can remain usable until expiration; bundled photos remain available.

Weather requests still send NWS points rounded to four decimal places. Wind-grid
sampling and tile requests disclose the viewed map area. NOAA station requests
use station IDs. Photon receives explicit text searches only. The [provider
audit](BETA-INFRASTRUCTURE.md#external-request-audit) gives the request inventory.

## Owner workflow and integration gates

- Configure invitation and recovery templates to open the approved
  HTTPS callback with a URL fragment such as
  /beta-auth.html#type=invite&token_hash={{ .TokenHash }}. For recovery use
  type=recovery in that fragment. Keep the token out of the URL query so it
  stays out of hosting access logs. Set a fixed callback and redirect allowlist
  in Supabase. The app clears the fragment and verifies the one-time hash. Enforce a minimum 12-character password in the Auth provider
  too. Exercise expired and replayed links with Mailpit before enabling email.
- Apply the 3.2.2 and 3.3.0 migrations, provision the owner through controlled
  database access and enroll TOTP. Verify the database denies RPC requests from
  non-owners and AAL1 owners. Active testers are confirmed, non-suspended
  customer accounts. Pending invitations are invited accounts still
  unconfirmed in Auth. Paid memberships remain inactive.
- Upload only out-of-water photographs with verified identity, commercial
  permission and embedded privacy metadata already removed. The owner must
  confirm this review before upload. Drafts require source, photographer,
  license and reuse evidence. Publish or restore versions using the owner
  dashboard. Bundled versions remain installed and signed-in Rules adds the
  latest approved revision independently from regulatory status. Confirm
  Storage permissions, short-lived signed URLs and image access after
  suspension. A failed metadata save may leave a private orphan object for
  a project administrator to reconcile before retrying. Add infrastructure
  invite throttling and review signed URL and feedback retention before launch.

Local Playwright tests use synthetic client doubles and address fixtures.
PostgreSQL tests use the actual migration against simulated Auth/Storage
schemas. Real Supabase Auth, email templates, TOTP, PostgREST, Edge Function,
and Storage/membership flows still need end-to-end testing on an approved
local or staging stack. Follow the existing activation checklist before
enabling this feature externally.

The vendored browser client is the UMD distribution from
@supabase/supabase-js 2.119.2 (MIT). It loads on the account pages and lazily in
Rules for a signed-in tab. No SDK CDN or analytics request is needed.
