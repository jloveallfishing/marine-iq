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
- On a password reset, re-sign in, use a saved recovery code to rewrap the
  old key, or use the original passphrase for migrated workspaces. Avoid
  clearing site storage. A protected cloud copy or a verified export can
  recover records independently of the old browser.

## Activation gates and remaining implementation

This candidate retains the 3.3.2 short session and offline window. The
server-backed trusted browser session, 24-hour signed offline lease and
server-side lost-browser revocation still need implementation before beta
invitations. Do not persist a refresh token in localStorage or expand the
existing client-controlled unlock window as a substitute. Keep current
Supabase settings and deployment permissions unchanged while reviewing.
Public safety, mandatory owner AAL2, backup policy and the existing manual
Cloudflare deployment process remain in place.

### Physical iPhone tests required

1. In Safari and the installed Home Screen app on the oldest supported and
   current iOS, measure scrypt time and memory. Exercise enrollment, Face ID,
   passcode fallback, cancellation, missing PRF, backgrounding and a relaunch.
   Confirm enrollment retains a usable password fallback.
2. Use a legacy synthetic data copy. Migrate, stop at each write boundary,
   retry the original passphrase, and verify encrypted record continuity.
   Test password reset followed by recovery-code unlock. Restore to a
   separate browser and a replacement device, then compare catch totals and
   cloud revisions.
3. After the server session and lease implementation, test force-quit, reboot,
   normal cookie-based launch, revocation from another browser, and a real
   24-hour airplane-mode cold-launch trip. Log retained and released fish,
   test expiry, and verify sync resumes only after checking account status.
4. Run online and offline account changes, suspension while offline,
   reconnection with queued records, and proof that owner actions still
   require MFA. Confirm official safety information is available to guests.

The Linux matrix covers WebKit, Chromium, Chrome and Edge with synthetic
fixtures. A separate Windows Edge job runs the account tests. Native Safari
and installed physical iPhone testing require Apple hardware and are still
manual gates.
