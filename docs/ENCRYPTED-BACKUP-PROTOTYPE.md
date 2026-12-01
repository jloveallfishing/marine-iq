# P0-04 encrypted backup envelope prototype

This review module is test-only infrastructure. It is not in the public build, does not call a service, and does not change any hosted backup or workspace format. Tests use synthetic records.

The envelope uses AES-256-GCM and a fresh random 96-bit nonce. Associated data binds the format, account UUID, key UUID, and positive safe-integer revision. The ciphertext has a 128-bit tag. Private fields are kept inside the encrypted payload and the envelope is bounded to 2 MiB of plaintext. JavaScript cannot promise memory erasure for snapshot objects or strings. Successful decryption still requires the existing backup schema validation and a user-authorized restore path.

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

1. Pause on any pending local edits or unresolved sync conflict. Keep a verified local copy and a separate encrypted recovery checkpoint. Prepare migration from the server's actual legacy snapshot and revision. Verify the checkpoint on a separate test device with the saved recovery key before opting in. Legacy snapshots over the prototype's 2 MiB limit stay on legacy sync because preparation fails before any mutation.
2. Commit with the exact source revision. In one transaction, the RPC stores ciphertext and wrapped key, removes the legacy row and blocks legacy writes for that account. An uncommitted transaction can be rolled back without changing the legacy backup. A stale revision triggers a conflict and requires another review from a fresh read.
3. If the result is interrupted, check the encrypted record and revision against the prepared checkpoint. A match confirms the commit, an unchanged legacy revision permits a retry, and other results require review. Keep both local and downloaded copies until verified.
4. After commit, roll forward with an encryption-capable client or recover from the checkpoint and export locally. Keep the server write fence during an app rollback. There is no automatic plaintext downgrade. Historical database archives or retention systems may still contain pre-cutover data and need a separate approved retention policy.

A review release still needs the app's full backup validator, persisted checkpoint and conflict UI, browser transport and physical iPhone tests. The real migration and public build remain gated on separate approval.
