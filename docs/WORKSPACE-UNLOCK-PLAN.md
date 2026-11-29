# Private workspace unlock plan

## Proposed account experience

Offer **Unlock with your device** after online sign-in on a supported browser.
Keep the current passphrase as a recovery and compatibility option. Begin with
existing workspace owners who explicitly opt in and know their passphrase.
A new workspace may skip creating a separate passphrase only after a hardware-
or authenticator-protected wrap and a recovery path both pass a round-trip test.

A passkey assertion by itself signs an authentication challenge. It does not
supply the existing encryption key. Use WebAuthn PRF to derive a scoped wrapping
key, require user verification, and keep Supabase authentication independent.
The authenticator may use Face ID, Touch ID, a device PIN, or another method.
MarineCast cannot know or require the specific biometric. Store the encrypted
key, credential reference, random salt and version in the same origin's
IndexedDB. Bind encryption to workspace UUID and origin, using versioned
authenticated metadata. Store no reusable plaintext key or password in
persistent storage. Keep account and owner MFA requirements in force.

WebKit announced WebAuthn PRF in Safari 18. Detect actual extension results
from the selected credential and fail closed if PRF is absent. A synced
passkey is not proof of single-device binding. Describe eligibility as this
browser workspace, with separate authenticated enrollment per origin.
Storage in a Home Screen web app can differ from Safari. Validate the actual
installed iPhone experience, including OS PIN fallback, cancelled prompts,
lack of a compatible credential and loss of biometric enrollment.

## Implementation order and safety gates

1. Prototype using synthetic data on protected staging. Test PRF registration and
   readback, offline assertions, Safari, installed iPhone web app, desktop
   Chrome/Edge, and browsers that ignore PRF. Check behavior after browser
   restart, device loss, passkey sync or replacement and browser storage eviction.
2. Introduce a versioned key-wrap record. After verifying the active online
   account, unlock the old workspace with its original passphrase and wrap the
   existing workspace key, preserving ciphertext and anonymous records. Verify
   the new wrapper against an existing encrypted record before promoting it.
   Preserve the legacy unlock material. If interrupted, resume legacy unlock.
3. Keep the existing 30-minute maximum offline authorization window and JWT
   expiry cap. Require fresh online account verification after expiry. On logout,
   account switch or detected suspension, lock and clear active key material.
   Test stale callbacks, multi-tab switching, origin changes and removal of
   the local unlock method. Revocation does not reach offline devices instantly.
4. Rehearse failure and recovery using exported backups and cloud revisions.
   Test restoring to a different origin with a new local wrapper. Never copy
   credentials or wrapping keys in backups. Keep the passphrase option until
   compatible-device and recovery tests pass. Gate rollout on review and retain
   a rollback path that continues to read the legacy workspace format.

Persistent login and plaintext device keys would increase exposure on shared
devices. Reusing the account password would couple encrypted data recovery to
password resets. Keep the current session storage and unlock limits until the
prototype passes. No key migration or new authenticator dependency in 3.3.2.

- [WebKit Safari 18 feature notes](https://webkit.org/blog/15865/webkit-features-in-safari-18-0/)
- [W3C WebAuthn Level 3](https://www.w3.org/TR/webauthn-3/)
