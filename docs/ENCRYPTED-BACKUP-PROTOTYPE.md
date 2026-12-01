# P0-04 encrypted backup envelope prototype

This review module is test-only infrastructure. It is not in the public build, does not call a service, and does not change any hosted backup or workspace format. Tests use synthetic records.

The envelope uses AES-256-GCM and a fresh random 96-bit nonce. Associated data binds the format, account UUID, key UUID, and positive safe-integer revision. The ciphertext has a 128-bit tag. Private fields are kept inside the encrypted payload and the envelope is bounded to 10,000,000 bytes of plaintext. JavaScript cannot promise memory erasure for snapshot objects or strings. Successful decryption still requires the existing backup schema validation and a user-authorized restore path.

## Replacement-device rehearsal

Provisioning generates independent random 256-bit backup and recovery keys. The recovery secret is presented as Base64 for this prototype. Keep it separately in a password manager or another offline copy. The recovery envelope uses HKDF-SHA-256 with a fresh 128-bit salt and AES-256-GCM with a fresh 96-bit nonce. The derivation and authentication bind the account and key IDs to the recovery format, and the recovered backup key is nonextractable. In the synthetic test a replacement device opens a backup using the secret and a downloaded envelope.

For a real recovery, first regain account access, then retrieve the encrypted snapshot and recovery envelope, unlock locally and validate the recovered snapshot before previewing a restore. A password reset alone cannot decrypt these backups. Losing the recovery secret and all unlocked devices leaves a ciphertext-only backup unrecoverable. Store the recovery secret separately from these artifacts. Keep the existing export and restore path until the replacement flow is verified.

Before rollout, implement ciphertext-only transport, compare-and-swap revision checks including concurrent updates, refusal of legacy writes after cutover, and a migration journal for interruption and rollback. Authenticated revision metadata depends on the caller supplying a trusted expected revision. Validate account switching, browser storage and recovery on Windows and physical iPhone, and agree on legacy retention before any live migration. Recovery-key rotation and download/restore UX remain pending.

Run `node --test infrastructure/*.test.mjs`.

## Isolated PostgreSQL review

Migration `20261128000600_encrypted_backups.sql` and `infrastructure/encrypted-sync.mjs` are available for a local rehearsal. Run `node infrastructure/encrypted-sync-postgres.mjs` with Docker and a locally available `postgres:17` image. The test applies migrations 00100–00600 to an ephemeral, network-disabled database with minimal Auth and Storage fixtures. It runs actual database roles, policies and RPCs against synthetic accounts. The test does not exercise Supabase HTTP transport or live authentication.

Each write compares the last confirmed revision and takes the same per-account transaction lock as the old backup writer. A conflicting device keeps its pending copy and must read the newest version before any user-reviewed retry. The test verifies conflict detection; the app still needs a persistent queue and conflict review interface. The encrypted RPCs enforce active-account access and use the caller's identity. Supabase can still see account identifiers, revisions, activity and ciphertext sizes. An authenticated client can submit invalid ciphertext for its own account; only an authorized device with the recovery key can authenticate the decrypted contents.

### Customer recovery instructions for review

1. Save your MarineCast recovery key in your password manager or in a safe place separate from your device. Keep the exact characters. Anyone with both the key and an encrypted copy can open that copy, so keep the key private.
2. On a replacement device, sign in and choose encrypted backup recovery. Enter the key on that device. Use the preview to confirm your records before restoring.
3. If you lose the key, export your records from an existing unlocked device while you still have access. If you lose the key and access to every unlocked copy, resetting your account password cannot recover the encrypted backup.

### Migration and rollback procedure for review

1. Pause on any pending local edits or unresolved sync conflict. Keep a verified local copy and a separate encrypted recovery checkpoint. Prepare migration from the server's actual legacy snapshot and revision. Verify the checkpoint on a separate test device with the saved recovery key before opting in. An oversized snapshot stops before any mutation. If a device cannot encrypt or queue an edit, retain the original workspace and offer local export. The encrypted client never calls the legacy write RPC. Accounts that have yet to opt in still use their existing app path, which must be addressed before release.
2. Commit with the exact source revision. In one transaction, the RPC stores ciphertext and wrapped key, removes the legacy row and blocks legacy writes for that account. An uncommitted transaction can be rolled back without changing the legacy backup. A stale revision triggers a conflict and requires another review from a fresh read.
3. If the result is interrupted, check the encrypted record and revision against the prepared checkpoint. A match confirms the commit, an unchanged legacy revision permits a retry, and other results require review. Keep both local and downloaded copies until verified.
4. After commit, roll forward with an encryption-capable client or recover from the checkpoint and export locally. Keep the server write fence during an app rollback. There is no automatic plaintext downgrade. Historical database archives or retention systems may still contain pre-cutover data and need a separate approved retention policy.

A review release still needs the app's full backup validator, persisted checkpoint and conflict UI, browser transport and physical iPhone tests. The real migration and public build remain gated on separate approval.

## Browser review and larger backups

Run `python tests/test_encrypted_sync_browser.py` locally. Set `MARINECAST_SYNC_BROWSER=webkit` for Playwright WebKit. The localhost review uses the app's version-2 record validator, Web Crypto, IndexedDB and a simulated account-bound transport. It presents recovery, Back Up Now, pending state, last confirmed backup time in Pacific time and both conflict copies. It can download both conflict envelopes for safekeeping. The key stays in the unlocked review session and is never persisted by the journal or sent through the transport. The journal holds ciphertext and metadata per account. It is subject to browser storage quotas and eviction. After reopening, enter the key again to verify and resume. The synthetic harness injects the session; the static page is excluded from the Cloudflare public build.

The encrypted RPC supports up to 10,000,000 plaintext bytes, matching the existing legacy database record size ceiling. Base64 adds roughly one third to the wire size before JSON overhead. The local PostgreSQL rehearsal verifies a synthetic 2.7 MB round trip. Live Supabase gateway payload limits, memory use on physical iPhones and project quotas are still unverified. Never route a failed or oversized encrypted write to the legacy RPC. Keep the workspace available locally and report that sync is unavailable.

For growth beyond this review limit, evaluate private Supabase Storage with resumable uploads. Encrypt before upload, use staged object names scoped to the authenticated account and bind each chunk to the account, key, revision and chunk index. Publish a small authenticated manifest through a revision-checked database transaction only after every chunk is present. Keep the last committed manifest readable until the replacement is verified, and clean up abandoned uploads separately. Deny cross-account reads, listing and writes via Storage RLS. Verify Free-plan storage, egress and request limits, interrupted uploads, tampering, replay and cleanup in a disposable project before choosing it. This branch creates no buckets and changes no hosted infrastructure. See [Supabase private buckets](https://supabase.com/docs/guides/storage/buckets/fundamentals) and [resumable uploads](https://supabase.com/docs/guides/storage/uploads/resumable-uploads).

Release integration still needs the live workspace adapter, persisted account-bound unlock integration, restore of exported conflict checkpoints, account-switch invalidation and end-to-end verification with real Supabase transport. No owner dashboard changes or owner-facing keys, coordinates or decrypted records are introduced by this review.

## Local app integration and release checklist

Serve the checked-out repository on localhost and open the app with `?encrypted-sync-review=1` in a synthetic signed-in workspace. The isolated integration uses the existing account and membership checks and the full backup validator. It accepts a valid recovery key for an already encrypted synthetic account, previews the records and uses the existing transactional local replacement path after confirmation. The review's request adapter allowlists encrypted read and write RPCs and only permits a scoped legacy read for migration. Review mode never schedules the legacy writer. The public package excludes the review modules and the ordinary production app remains unchanged. Existing-legacy cutover still requires the explicit rehearsal API; the release needs the migration preview and confirmation UI, recovery-checkpoint import, and a verified hosted gateway and rollout.

The local PostgreSQL test now verifies the exact 10,000,000-byte plaintext boundary and rejects one extra byte without changing the cloud revision. The browser test simulates a quota failure on the IndexedDB write, verifies no upload or false acknowledgment, then retries successfully. It also checks lost-response handling and recovery through the localhost app adapter with simulated authentication. Real gateway request limits and physical iPhone storage eviction are separate release checks.

## Restore rehearsal and hosted verification gate

The PostgreSQL 17 test now takes a custom-format dump of the synthetic database and restores it into a separate empty database on the same network-disabled server. The fixture roles already exist at cluster level. The rehearsal verifies the restored encrypted snapshot and revision, restored account isolation and removal of the migrated legacy row. It does not import globals or prove recovery of hosted Auth, Storage, provider configuration or SMTP.

Before any protected hosted test, use an approved disposable Supabase environment, no real accounts or records, and outbound mail and invitations disabled. Record the database/app revision and local export before cutover. Run migration 00600 and the same read/write permission matrix there, then test two clients, suspended sessions, an interrupted response and a download/restoration from a replacement device. Verify the authenticated gateway accepts the tested payload sizes. For app rollback, leave the server's encrypted records and old-client write fence intact. Use a compatible client for recovery and validate the local export. Keep legacy and hosted backups under their separate retention and disposal policy.
