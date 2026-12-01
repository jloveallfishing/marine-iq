# P0-04 encrypted backup envelope prototype

This review module is test-only infrastructure. It is not in the public build, does not call a service, and does not change any hosted backup or workspace format. Tests use synthetic records.

The envelope uses AES-256-GCM and a fresh random 96-bit nonce. Associated data binds the format, account UUID, key UUID, and positive safe-integer revision. The ciphertext has a 128-bit tag. Private fields are kept inside the encrypted payload and the envelope is bounded to 2 MiB of plaintext. JavaScript cannot promise memory erasure for snapshot objects or strings. Successful decryption still requires the existing backup schema validation and a user-authorized restore path.

The next review stage must implement securely wrapped sync keys and replacement-device recovery before attempting migration. The planned transaction must compare the exact legacy revision, block subsequent legacy writes, handle conflicts and interruptions, and preserve local backup and restore. Hosted retention, a recovery rehearsal, and explicit rollout approval remain separate. The tested rejection of a ciphertext under a different revision depends on a trusted caller supplying the expected revision. Server-side replay protection is still to be implemented.

Run `node --test infrastructure/*.test.mjs`.
