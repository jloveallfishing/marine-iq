# MarineCast 3.4.0 review candidate

## Current scope

This branch builds on 3.3.2 and leaves production configuration alone.
Set MARINECAST_SIMPLIFIED_ACCESS_ENABLED=1 only for an explicitly approved
synthetic beta build. The standard build does not open new workspaces under
the new format. Existing new-format workspaces remain readable if enrollment
is later turned off in a 3.4.0 build.

For the opt-in build, an active customer can sign in and open a new encrypted
workspace with the same password. The password is never persisted. The
workspace uses a random 256-bit data key with a versioned AES-GCM wrapper
using scrypt-js 3.0.1 (N=65536, r=8, p=2, about 64 MiB working memory).
The user password remains a fallback if WebAuthn PRF is absent. Benchmark
that cost and the password policy on the oldest supported physical iPhone
before enabling the feature. Browser storage copies of password-wrapped keys
are subject to offline guessing. Use a strong unique password.

The device option requests WebAuthn user verification, evaluates the actual
credential's PRF result and verifies a wrapped-key round trip. The OS may
choose Face ID, Touch ID or a device passcode. No biometric data or PRF
output goes to Supabase. Browser and installed app enrollment must be tested
separately. Synced passkeys are not proof of physical device binding.
The simulated browser fixture validates the application contract only.

The optional recovery code opens this browser's existing encrypted records
after a password reset and successful account reauthentication. It is
high-entropy, displayed when generated and stored only as an encrypted key
wrapper. Save it securely. It does not restore local-only data from an erased
or lost device. To set up a replacement device, sign in and use the existing
account-scoped cloud backup or restore a verified export. Cloud sync is
opt-in. Existing sync retries on reconnect after checking membership and
keeps conflicts available for review.

## Migration and rollback

- An existing customer first unlocks with their original passphrase. On the
  Account page, **Enable account-password unlock** reauthenticates against
  Supabase and wraps the existing key. The original salt, encrypted rows,
  restore journal and backup revision are untouched. (The account action
  writes only a new wrapper.) Verify history and active catches before
  closing the app. If interrupted, use the original passphrase.
- To roll back a migrated existing workspace to 3.3.2, use its original
  passphrase. For a workspace first created with 3.4.0, the old shell
  cannot open the new wrapper. Keep a verified synced copy or export before
  an application rollback. A local protection marker makes the older shell
  fail closed rather than replacing the new vault. Prefer disabling new
  enrollment instead of rolling back the reader.
- After a password reset, sign in with the new password. Use a saved
  recovery code to rewrap the workspace key, or unlock with the original
  passphrase or enrolled device and then reconnect the account password.
  The same key and ciphertext stay in place. Without an available unlock
  method, download a previously synced backup from Account and preview its
  import in a separate browser or profile. Keep the original browser data.

## Trusted browser and offline testing

The review build is inert until trusted access is configured. For a separately
approved protected staging test, apply only the new trusted-browser migration.
Confirm that staging already has the backup revision column, the
beta_owner_directory() RPC and the beta_save_backup(bigint, jsonb) RPC.
If the trusted_browsers table already exists, verify the installed migration
before proceeding. Apply migration 20261128000400_trusted_browsers.sql in a
single transaction. It enables RLS on the new table and has no backfill or
reset step. Keep marinecast_private outside the exposed API schemas.
The existing Supabase authentication, MFA, redirects and invitation settings
stay in place. Use the same Wrangler manual upload process. The public build
includes a Pages advanced-mode worker, with no embedded credentials.

Configure these settings on the staging worker only:

- MARINECAST_ACCOUNT_ORIGIN with the exact protected HTTPS origin.
- MARINECAST_SUPABASE_URL, MARINECAST_SUPABASE_PUBLIC_KEY and
  MARINECAST_SUPABASE_SERVICE_KEY. The service key is a worker secret only,
  never a Python build variable or a browser configuration value.
- MARINECAST_SESSION_KEY as a random 32-byte AES key encoded in Base64URL.
  MARINECAST_LEASE_PRIVATE_JWK and MARINECAST_LEASE_PUBLIC_JWK as a matching
  P-256 keypair. The private key stays in worker secrets. Rotate the sealing
  key by revoking old sessions and requiring sign-in before enabling the new
  key. Key rotation does not delete encrypted fishing records.
- Build the protected staging shell with the public Supabase URL and publishable
  key and both MARINECAST_SIMPLIFIED_ACCESS_ENABLED=1 and
  MARINECAST_TRUSTED_ACCESS_ENABLED=1. Keep existing invitation and email
  controls. Confirm Cloudflare Access protects every associated hostname.

A customer who chooses **Stay signed in on this browser** receives an opaque
30-day Secure, HttpOnly cookie. Only the worker and private server database
state can restore the Supabase refresh token. The browser receives a short
lived access token for permitted API calls. Sign out, revoke a browser in
Account security, or reset the account password to invalidate trusted rows.
The protected database operations consult those rows so a previously issued
JWT cannot continue accessing backups. The owner dashboard uses the original
short session and retains server-verified MFA.

On a trusted browser, Account can issue a 24-hour P-256 signed offline lease
after checking online status and ownership. Near the 30-day trusted browser
expiry, sign in again before preparing a full trip. A cold offline launch
can unlock using a device prompt or the same MarineCast password. Surfaced
forecast and advisory values are labeled potentially outdated while offline.
Reconnection verifies membership and the trusted session before retrying
enabled cloud sync. Conflicts still require the user to choose a copy.
There is no background sync guarantee when iOS has closed the app.

Offline revocation cannot reach an already disconnected browser. Any valid
remaining lease may still allow offline use. The browser clock and same-origin
storage are not hardware-backed, and someone who can execute arbitrary code
on that origin or use an already unlocked tab is outside this protection.
The original local and cloud recovery limits still apply. Keep public safety
links accessible independently of a private workspace.

## Review, deployment and physical iPhone gates

1. PR #35 has landed on main. Review draft PR #36 against main separately.
   A PR artifact does not publish anything.
2. In GitHub Actions, open the successful MarineCast 3.4.3 review package run
   and download MarineCast-3.4.3-reviewed-package. Extract the outer GitHub
   ZIP. Verify the inner deployment ZIP with its .sha256 file before
   extracting. The packaged beta-config.json is empty. Do not treat it as a
   live connected build. Apply the protected staging configuration only
   after approval. Manual Cloudflare upload still uses the extracted
   dist/beta folder and the existing project settings.
3. On the oldest supported and current physical iOS releases, independently
   test Safari and the installed Home Screen app. Measure scrypt time and
   memory. Exercise Face ID, device passcode, cancellation and missing PRF.
   Verify one-tap device unlock works when a browser requires a gesture.
4. Force-quit and reboot. Confirm normal online launches retain sign-in on a
   trusted browser. Run a real 24-hour airplane-mode trip including a cold
   launch, several catches, retained and released totals, expiry, and
   reconnection. Check suspended and revoked accounts on a second device
   while the phone is offline. Verify that pending catches remain encrypted
   and are never uploaded before revalidation or across accounts.
5. Test old vault migration interruption, original passphrase rollback,
   expired Supabase sessions, password reset, revocation from a separate
   browser, new-device cloud recovery, and cloud conflict preservation.
   Confirm the offline forecast alert and public advisories work while
   signed out. Verify owner actions continue requiring AAL2. Exercise the
   actual GoTrue gateway and Cloudflare cookie/worker on protected staging.

Automated WebKit and synthetic credentials cannot prove native Safari, Face
ID or installed iPhone behavior. The physical tests and full hosted
integration remain prerequisites for inviting beta users.

## Physical recovery verification

On protected staging, use synthetic accounts and record a saved location,
favorite species, log entry and active catch before resetting the password.
Exercise a migrated workspace with the original passphrase and a
password-only workspace with its saved recovery code. Check an invalid
proof first, then verify the new password opens the same records after
closing and reopening the app. In a separate profile, exercise an account
with a synced backup and no recovery code. Confirm the reviewed restore
contains the expected records while the original device and cloud revision
stay unchanged. Repeat on Windows Edge, iPhone Safari and the installed Home
Screen app with separate checks for each container’s saved workspace.
Complete Access in each browser before opening the newest recovery email.
