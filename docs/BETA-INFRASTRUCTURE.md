# MarineCast 3.2.2 beta infrastructure

GitHub Pages remains the development environment. Use Cloudflare Pages for
commercial hosting, Supabase for Auth, PostgreSQL and private Storage, and
Resend for transactional SMTP through Supabase Auth. Reserve Stripe for future
subscriptions. The permanent address is https://app.jloveallfishing.com.
Squarespace DNS remains unchanged until separately approved.

## External request audit

| Destination | Trigger and information shared |
| --- | --- |
| NWS | Point forecasts and advisories use the selected coordinates rounded to four decimal places. Wind lookups use sampled points from the map. Subsequent requests use provider grid or station IDs. |
| NOAA CO-OPS | Tide/current/water requests contain dates, products and station IDs. Station selection runs on-device. |
| OpenStreetMap | Requested tile coordinates and zoom reveal the viewed area. Retain OSM attribution and site-origin Referer, and verify caching, usage limits, and suitability for commercial traffic before activation. |
| Photon | Explicit place-name searches send the typed query and fixed California bounds and bias. Map pins, GPS positions and favorites do not trigger Photon requests. |
| Official agency links, credits and Windy | User-initiated visits to public destinations. App links do not include saved fishing coordinates. |
| Analytics | No bundled collection. Feedback is exported locally. |
| Supabase and Resend | Future explicit cloud backup will contain private records. Supabase Auth and Resend receive email addresses for account workflows. Keep fishing information out of email, telemetry and billing. |

Exact saved coordinates remain local. A rounded NWS lookup is still location
data, and third-party services receive ordinary connection metadata. The
cross-origin referrer policy shares the origin while leaving page paths private.

## Prepared capabilities and limits

- The versioned migration keeps one full, version-2 backup per account with
  row-level access policies. Owners cannot view participant backups. Suspension
  blocks data access without removing records. Complimentary Pro grants can
  expire or last indefinitely and do not change ownership or access to export.
- Owner account listing, grant/revoke, suspend/reinstate, and audit RPCs require
  both a server-side owner record and an AAL2 session. The invitation Edge
  Function verifies Auth and the SQL owner guard, logs the authorized attempt
  and uses a fixed callback. Delivery is disabled by default. The audit entry
  records an attempt and is not proof of SMTP delivery.
- The private photograph bucket and RPCs support upload, owner preview, staging
  with species, source, photographer, license and commercial reuse evidence,
  publication and revert to a previously published revision. Use unique object
  paths. Preview and verify identity, licensing, metadata and image quality
  before publishing. The published catalog has no season/retention filter.
  Keep signed URLs short-lived. An issued URL may work until it expires. Existing
  bundled photographs remain unchanged.
- The backup adapter drops stale responses when the active account changes.
  No automatic cloud upload or sync runs in the current frontend. Browser
  sign-in/recovery callbacks, dashboard UI and app gallery consumers require
  integration before activation. The staged build retains the existing backup
  format, including active Catch Tracker trips and retained/released counts.
- Build into an empty directory with python scripts/build_public.py beta dist/beta.
  Development, staging and beta settings are in infrastructure/environments.toml.
  Staging and beta receive Cloudflare headers. Never upload the repository root.

## Local verification

Run node --test infrastructure/*.test.mjs with Node 24. Run a disposable local
PostgreSQL 16 and pipe supabase/tests/bootstrap.sql, the versioned migration and
supabase/tests/policies.sql into psql -v ON_ERROR_STOP=1, in that order. The
bootstrap substitutes Auth and Storage schema and JWT claims. Full Supabase CLI
2.75.0 initialization was blocked because public.ecr.aws refused Docker pulls.
On a machine with registry access, run supabase start and supabase db reset --local.
Use Mailpit at http://127.0.0.1:54324 and synthetic example.invalid addresses.
Run policies.sql alone against the real database after adapting synthetic Auth
fixture inserts if required by that version. Keep external SMTP disabled.

## Activation checklist after approval

1. Wire the beta browser sign-in, invitation acceptance and recovery callbacks,
   owner dashboard and Rules photo catalog. Keep guest data independent. Show
   the active account before any cloud import and confirm overwrites. Clear
   account data and pending views when signing out or switching, including
   other tabs. Add invitation rate limits and record provider outcomes.
2. Test local Supabase Auth, REST, Storage, Edge Functions and Mailpit with
   synthetic accounts. Confirm signup denial, delivery only to Mailpit, invite
   and recovery callback allowlists, single-use and expiry, TOTP enrollment and
   AAL2, real two-account switching, suspended-session denial, signed URL expiry
   and upload/preview/publish/revert. Rehearse account deletion, backups and
   recovery. Confirm privacy notice, retention policy and licensing.
3. Create separate approved Supabase staging and beta projects. Apply migrations
   first to staging. Disable public signup and enable confirmation and TOTP.
   Bootstrap the first owner by exact auth.users.id by setting is_owner on its
   marinecast_private.accounts row. Require project-admin MFA. Keep service role
   and SMTP credentials server-side and rotate them after recovery drills.
4. Set up Cloudflare Pages with manual artifact upload. Protect the staging and
   beta sites and all preview URLs, including provider subdomains, with Cloudflare
   Access. Disable automatic production and preview deployment. Require checks
   and owner approval on the beta release branch. Use the exact allowed
   environment origin for BETA_APP_ORIGIN and leave delivery disabled.
5. Rehearse migration from GitHub Pages to protected staging. Export, review the
   restore preview, merge and compare favorites, logs, settings and each active
   trip count. Re-export and test rollback using both origin backups. Leave
   GitHub Pages running. Keep beta data and credentials out of staging.
6. After separate approval, set up the Resend sending domain and Supabase Auth
   SMTP. Review proposed SPF, DKIM and DMARC records before any Squarespace DNS
   edits. Verify templates, redirect allowlists and approved delivery. Enable
   BETA_INVITATIONS_ENABLED only under explicit approval.
7. After separate DNS approval, attach app.jloveallfishing.com to the protected
   Pages project and add approved validation and CNAME records in Squarespace.
   Verify HTTPS, Access on canonical and alternate hostnames, headers, cache,
   worker upgrade and rollback. Keep Stripe inactive.
8. Record commit, artifact digest, database migration versions and prior good
   deployment. Roll back via the retained artifact and verify fresh and installed
   clients on the same URL. If needed issue a new service-worker cache version
   for rollback. Use forward-compatible database fixes and do not clear browser
   storage. Retain old and new origin backups when records diverge.
