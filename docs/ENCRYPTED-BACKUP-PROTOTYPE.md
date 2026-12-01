# P0-04 encrypted backup envelope prototype

This review module is test-only infrastructure. It is not in the public build, does not call a service, and does not change any hosted backup or workspace format. Tests use synthetic records.

The envelope uses AES-256-GCM and a fresh random 96-bit nonce. Associated data binds the format, account UUID, key UUID, and positive safe-integer revision. The ciphertext has a 128-bit tag. Private fields are kept inside the encrypted payload and the envelope is bounded to 2 MiB of plaintext. JavaScript cannot promise memory erasure for snapshot objects or strings. Successful decryption still requires the existing backup schema validation and a user-authorized restore path.

## Replacement-device rehearsal

Provisioning generates independent random 256-bit backup and recovery keys. The recovery secret is presented as Base64 for this prototype. Keep it separately in a password manager or another offline copy. The recovery envelope uses HKDF-SHA-256 with a fresh 128-bit salt and AES-256-GCM with a fresh 96-bit nonce. The derivation and authentication bind the account and key IDs to the recovery format, and the recovered backup key is nonextractable. In the synthetic test a replacement device opens a backup using the secret and a downloaded envelope.

For a real recovery, first regain account access, then retrieve the encrypted snapshot and recovery envelope, unlock locally and validate the recovered snapshot before previewing a restore. A password reset alone cannot decrypt these backups. Losing the recovery secret and all unlocked devices leaves a ciphertext-only backup unrecoverable. Store the recovery secret separately from these artifacts. Keep the existing export and restore path until the replacement flow is verified.

Before rollout, implement ciphertext-only transport, compare-and-swap revision checks including concurrent updates, refusal of legacy writes after cutover, and a migration journal for interruption and rollback. Authenticated revision metadata depends on the caller supplying a trusted expected revision. Validate account switching, browser storage and recovery on Windows and physical iPhone, and agree on legacy retention before any live migration. Recovery-key rotation and download/restore UX remain pending.

Run `node --test infrastructure/*.test.mjs`.
