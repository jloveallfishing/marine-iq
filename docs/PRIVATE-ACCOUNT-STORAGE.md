# MarineCast 3.3.1 private storage and synchronization

The default GitHub Pages build has no account backend configured. Anonymous
workspaces and their existing backup keys still work. With a verified active
account, create or unlock that account's private device workspace from Account.
In Settings, select **Review anonymous records for import**, review the counts
and optional settings or trip replacement, and confirm **Restore backup** to copy
them. The original remains in the anonymous workspace. Export a full backup
before copying or resolving a sync conflict. Existing backup JSON files remain
portable across browsers and domains.

## Privacy and offline limits

- Workspace data, including restore journals, is stored under the account ID
  using TweetNaCl Secretbox with a random nonce per write. PBKDF2-SHA-256 uses
  600,000 iterations and an account-local random salt. The device passphrase
  never goes to Supabase. Use an independent strong passphrase. Password
  recovery does not recover it. Keep a separate, secure backup or opt in to
  cloud sync before relying on it.
- An unlocked tab keeps its key in sessionStorage so it can reload offline.
  Sign-out or an account switch discards the key, clears the account view, and
  preserves ciphertext. **Lock private workspace** also clears this tab locally\n  while offline. Use Account sign-out for a server revocation when connected.\n  The lease lasts at most 30 minutes from the most recent
  online check and ends no later than the current session token. An open,
  visible workspace checks account status once a minute and on reconnection.
  A suspension can only be detected on reconnection when offline. An expired
  workspace fails closed and needs online verification to unlock again.
- This protects encrypted records from another ordinary MarineCast account
  using the same browser. It cannot protect an already unlocked tab from someone
  who can use it, inspect its browser process or run code on the same origin.
  Use separate browser profiles on untrusted shared devices. Anonymous records
  remain visible in the anonymous workspace. Exported files contain readable
  coordinates and fishing history. Browser storage can fill up or be cleared
  by the operating system. Recover or export any pending writes before closing
  the tab or when you see a save warning.
- Cloud sync is optional. The cloud copy is unencrypted by the device key and
  protected by Supabase transport and row-level access. Supabase operators and
  privileged project administrators have infrastructure access. The MarineCast
  owner dashboard cannot read customer backup rows. Weather queries still send
  the necessary rounded NWS points, and map tiles disclose the viewed area.
  See the [provider audit](BETA-INFRASTRUCTURE.md#external-request-audit).

## Sync behavior

Enable sync explicitly in Settings. The same version-2 backup format carries
locations, favorites, fishing logs, the active trip and preferences. A device
reads its own row and uses a revision-checked write. Interrupted writes retry
from the latest server version. If the server saved an identical snapshot
before the client lost the response, the client recognizes it without creating
another revision. When both versions diverge, export the cloud copy and the
device backup, then choose which version to keep. The existing backup preview
can merge recovered files using stable IDs. A paused sync leaves the current
cloud copy in place. Deleting the local copy in Settings pauses sync, preserves
any cloud backup, and lets you restore it later by enabling sync again. Use
separate test accounts for each integration run.

## Beta activation checklist

1. Start a new, disposable Supabase CLI stack with Docker access. Confirm Auth,
   PostgREST, Storage and Mailpit are bound locally and no external SMTP relay
   is configured. Run supabase start and supabase db reset --local. Verify
   public signup is off, minimum password length is 12, and TOTP is enabled.
2. Read local keys via supabase status. From the repository, set
   MARINECAST_LOCAL_PUBLIC_KEY and MARINECAST_LOCAL_SERVICE_ROLE_KEY in the
   local shell only. Set MARINECAST_LOCAL_MAIL_TEST=1, then run
   python supabase/tests/local_auth.py. The opt-in harness uses fixed loopback
   endpoints and disposable example.invalid addresses. It exercises signup
   denial, an invitation and recovery captured by Mailpit, token reuse denial,
   password sign-in, TOTP, owner AAL1 denial and AAL2 access, and private draft
   Storage permissions. Never run the harness against real accounts or email.
3. Serve an approved local app build with only the public key and the loopback
   Supabase URL in beta-config.json. Keep invitation delivery and recovery
   disabled except during approved Mailpit testing. Verify the actual email
   fragment callbacks in-browser, including expiry, completed password setup,
   owner MFA, preview/publish/revert, and two-account switching on the same
   device. Test cross-origin backup transfer, offline expiry and suspension.
4. Rehearse a simultaneous two-device edit, server revision race, interrupted
   upload, cloud-to-device restore and explicit anonymous import in the full
   stack. Verify RLS rejects cross-account and suspended reads and writes.
   Confirm records and active trip counts match across download and restore.
5. Review failures and privacy/retention implications before configuring any
   hosted environment. Keep GitHub Pages unconfigured. When separately
   approved, provision protected staging, apply versioned migrations and
   validate templates, redirect allowlists, short signed-URL expiry, database
   backup/restore, and throttling. Use only a publishable key in the app build.
   Reviews and successful tests do not authorize production, DNS, email or billing.
6. Rehearse release rollback and retain the previous public artifact. Preserve
   database revisions and encrypted local records. Do not clear browser storage
   or reverse migrations destructively. Follow the existing [beta infrastructure
   checklist](BETA-INFRASTRUCTURE.md#activation-checklist-after-approval).

The checked-in browser tests use synthetic service responses. SQL tests run on
PostgreSQL with Auth and Storage schema fixtures. Full Supabase/Mailpit
integration requires the local service images and remains an activation gate.
