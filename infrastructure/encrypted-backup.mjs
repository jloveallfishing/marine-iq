// Review prototype. No runtime or hosted endpoint imports this module.
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", { fatal: true });
const maxBytes = 2 * 1024 * 1024;
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;

function associatedData({ accountId, keyId, revision }) {
  if (!uuid.test(accountId || "") || !uuid.test(keyId || "") ||
      !Number.isSafeInteger(revision) || revision < 1) {
    throw new Error("Invalid encrypted backup binding");
  }
  return encoder.encode(JSON.stringify(["marinecast-backup", 1, accountId, keyId, revision]));
}

const encode = bytes => {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
};

function decode(value, limit) {
  if (typeof value !== "string" || value.length > Math.ceil(limit / 3) * 4) {
    throw new Error("Invalid encrypted backup size");
  }
  const bytes = Uint8Array.from(atob(value), character => character.charCodeAt(0));
  if (bytes.length > limit || encode(bytes) !== value) {
    throw new Error("Invalid encrypted backup encoding");
  }
  return bytes;
}

function requireBackupKey(key) {
  if (key?.algorithm?.name !== "AES-GCM" || key.algorithm.length !== 256) {
    throw new Error("An AES-256-GCM backup key is required");
  }
}

export async function sealBackup(snapshot, key, binding) {
  requireBackupKey(key);
  const additionalData = associatedData(binding);
  const bytes = encoder.encode(JSON.stringify(snapshot));
  if (!bytes.length || bytes.length > maxBytes) throw new Error("Invalid backup size");
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  try {
    const ciphertext = await crypto.subtle.encrypt({name:"AES-GCM",iv:nonce,additionalData,tagLength:128}, key, bytes);
    return {version:1,keyId:binding.keyId,nonce:encode(nonce),ciphertext:encode(new Uint8Array(ciphertext))};
  } finally {
    bytes.fill(0);
  }
}

export async function openBackup(envelope, key, binding) {
  requireBackupKey(key);
  const additionalData = associatedData(binding);
  if (envelope?.version !== 1 || envelope.keyId !== binding.keyId) {
    throw new Error("Unsupported encrypted backup or key");
  }
  const nonce = decode(envelope.nonce, 12);
  const ciphertext = decode(envelope.ciphertext, maxBytes + 16);
  if (nonce.length !== 12 || ciphertext.length <= 16) throw new Error("Invalid encrypted backup");
  const buffer = await crypto.subtle.decrypt({name:"AES-GCM",iv:nonce,additionalData,tagLength:128}, key, ciphertext);
  const bytes = new Uint8Array(buffer);
  try {
    return JSON.parse(decoder.decode(bytes));
  } finally {
    bytes.fill(0);
  }
}

function recoveryBinding({ accountId, keyId }) {
  if (!uuid.test(accountId || "") || !uuid.test(keyId || "")) {
    throw new Error("Invalid recovery binding");
  }
  return encoder.encode(JSON.stringify(["marinecast-backup-recovery", 1, accountId, keyId]));
}

async function deriveRecoveryKey(secret, salt, info, usage) {
  const bytes = decode(secret, 32);
  try {
    if (bytes.length !== 32) throw new Error("Invalid recovery secret");
    const material = await crypto.subtle.importKey("raw", bytes, "HKDF", false, ["deriveKey"]);
    return await crypto.subtle.deriveKey({name:"HKDF",hash:"SHA-256",salt,info}, material,
      {name:"AES-GCM",length:256}, false, [usage]);
  } finally {
    bytes.fill(0);
  }
}

export async function provisionBackupRecovery(binding) {
  const additionalData = recoveryBinding(binding);
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  const secretBytes = crypto.getRandomValues(new Uint8Array(32));
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  try {
    const recoverySecret = encode(secretBytes);
    const wrappingKey = await deriveRecoveryKey(recoverySecret, salt, additionalData, "encrypt");
    const wrapped = await crypto.subtle.encrypt({name:"AES-GCM",iv:nonce,additionalData,tagLength:128}, wrappingKey, bytes);
    const key = await crypto.subtle.importKey("raw", bytes, "AES-GCM", false, ["encrypt","decrypt"]);
    return {key,recoverySecret,recoveryEnvelope:{version:1,keyId:binding.keyId,
      salt:encode(salt),nonce:encode(nonce),wrapped:encode(new Uint8Array(wrapped))}};
  } finally {
    bytes.fill(0);
    secretBytes.fill(0);
  }
}

export async function recoverBackupKey(recoveryEnvelope, recoverySecret, binding) {
  const additionalData = recoveryBinding(binding);
  if (recoveryEnvelope?.version !== 1 || recoveryEnvelope.keyId !== binding.keyId) {
    throw new Error("Unsupported recovery envelope or key");
  }
  const salt = decode(recoveryEnvelope.salt, 16);
  const nonce = decode(recoveryEnvelope.nonce, 12);
  const wrapped = decode(recoveryEnvelope.wrapped, 48);
  if (salt.length !== 16 || nonce.length !== 12 || wrapped.length !== 48) {
    throw new Error("Invalid recovery envelope");
  }
  const wrappingKey = await deriveRecoveryKey(recoverySecret, salt, additionalData, "decrypt");
  const bytes = new Uint8Array(await crypto.subtle.decrypt(
    {name:"AES-GCM",iv:nonce,additionalData,tagLength:128}, wrappingKey, wrapped));
  try {
    return await crypto.subtle.importKey("raw", bytes, "AES-GCM", false, ["encrypt","decrypt"]);
  } finally {
    bytes.fill(0);
  }
}
