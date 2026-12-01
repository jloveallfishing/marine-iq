// Review client. Only encrypted envelopes cross the new write RPC boundary.
import { openBackup, provisionBackupRecovery, recoverBackupKey, sealBackup } from "./encrypted-backup.mjs";

export function createEncryptedSync({ accountId, rpc, readLegacy, validateSnapshot }) {
  const bind = (keyId, revision) => ({ accountId, keyId, revision });

  async function read() {
    return rpc("beta_read_encrypted_backup");
  }

  async function prepareMigration() {
    const legacy = await readLegacy();
    if (!legacy || !Number.isSafeInteger(legacy.revision) || legacy.revision < 1) {
      throw new Error("An existing cloud backup is required for migration.");
    }
    const {snapshot, revision:expectedRevision} = legacy;
    // Validate without transforming the payload; retain fields from the source export.
    validateSnapshot(snapshot);
    const keyId = crypto.randomUUID();
    const binding = bind(keyId, expectedRevision + 1);
    const { recoveryEnvelope, recoverySecret } = await provisionBackupRecovery(binding);
    const key = await recoverBackupKey(recoveryEnvelope, recoverySecret, binding);
    const sealed = await sealBackup(snapshot, key, binding);
    return { prepared: {expectedRevision,sealed,recoveryEnvelope}, recoverySecret };
  }

  async function verifyPrepared(prepared, savedSecret) {
    const binding = bind(prepared.sealed.keyId, prepared.expectedRevision + 1);
    const key = await recoverBackupKey(prepared.recoveryEnvelope, savedSecret, binding);
    const snapshot = await openBackup(prepared.sealed, key, binding);
    validateSnapshot(snapshot);
    return snapshot;
  }

  async function write(expectedRevision, sealed, recoveryMaterial) {
    const args = {expected_revision:expectedRevision, sealed};
    if (recoveryMaterial) args.recovery_material = recoveryMaterial;
    // A null revision is a conflict. Leave both copies intact for explicit review.
    return rpc("beta_write_encrypted_backup", args);
  }

  return {
    read,
    prepareMigration,
    verifyPrepared,
    async commitMigration(prepared, savedSecret) {
      await verifyPrepared(prepared, savedSecret);
      return write(prepared.expectedRevision, prepared.sealed, prepared.recoveryEnvelope);
    },
    async migrationStatus(prepared) {
      const remote = await read();
      if (remote) {
        const matches = remote.revision === prepared.expectedRevision + 1 &&
          ["version","keyId","nonce","ciphertext"].every(field => remote.envelope[field] === prepared.sealed[field]) &&
          ["version","keyId","salt","nonce","wrapped"].every(field => remote.recovery[field] === prepared.recoveryEnvelope[field]);
        return matches ? "committed" : "conflict";
      }
      const legacy = await readLegacy();
      return legacy?.revision === prepared.expectedRevision ? "retryable" : "conflict";
    },
    async unlock(remote, recoverySecret) {
      return recoverBackupKey(remote.recovery, recoverySecret, bind(remote.envelope.keyId, remote.revision));
    },
    async open(remote, key) {
      const snapshot = await openBackup(remote.envelope, key, bind(remote.envelope.keyId, remote.revision));
      validateSnapshot(snapshot);
      return snapshot;
    },
    async stage(snapshot, key, {revision,envelope}) {
      validateSnapshot(snapshot);
      return sealBackup(snapshot, key, bind(envelope.keyId, revision + 1));
    },
    upload: (revision, sealed) => write(revision, sealed),
    async save(snapshot, key, {revision,envelope}) {
      validateSnapshot(snapshot);
      return write(revision, await sealBackup(snapshot, key, bind(envelope.keyId, revision + 1)));
    }
  };
}
