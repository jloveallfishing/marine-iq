import { test } from "node:test";
import assert from "node:assert/strict";
import { sealBackup, openBackup, provisionBackupRecovery, recoverBackupKey } from "./encrypted-backup.mjs";

const binding = {accountId:"f032f292-d257-47c7-8cb9-633ab4156d51",
  keyId:"558892ba-9f4d-4520-a179-6670c1a73656",revision:4};
const sample = {location:{name:"Synthetic marker",latitude:37.928123,longitude:-122.400234},
  activeTrip:{retained:2,released:1},entries:[{note:"Synthetic catch record"}]};
const generateKey = () => crypto.subtle.generateKey({name:"AES-GCM",length:256}, false, ["encrypt","decrypt"]);

test("encrypted backup round trip keeps private fields out of the envelope", async () => {
  const key = await generateKey();
  const first = await sealBackup(sample,key,binding);
  const second = await sealBackup(sample,key,binding);
  assert.deepEqual(Object.keys(first).sort(), ["ciphertext","keyId","nonce","version"]);
  assert.doesNotMatch(JSON.stringify(first), /Synthetic|37\.928123|122\.400234|retained|released/);
  assert.notEqual(first.nonce,second.nonce);
  assert.notEqual(first.ciphertext,second.ciphertext);
  assert.deepEqual(await openBackup(first,key,binding),sample);
});

test("rejects cross-account, wrong key and stale revision reuse", async () => {
  const key = await generateKey();
  const sealed = await sealBackup(sample,key,binding);
  await assert.rejects(openBackup(sealed,key,{...binding,accountId:crypto.randomUUID()}));
  await assert.rejects(openBackup(sealed,key,{...binding,revision:5}));
  await assert.rejects(openBackup(sealed,key,{...binding,keyId:crypto.randomUUID()}));
  await assert.rejects(openBackup(sealed,await generateKey(),binding));
});

test("rejects modified or malformed envelopes and checks size", async () => {
  const key = await generateKey();
  const sealed = await sealBackup(sample,key,binding);
  const changed = (sealed.ciphertext[0]==="A"?"B":"A") + sealed.ciphertext.slice(1);
  await assert.rejects(openBackup({...sealed,ciphertext:changed},key,binding));
  await assert.rejects(openBackup({...sealed,nonce:"AAA="},key,binding));
  await assert.rejects(openBackup({...sealed,version:2},key,binding));
  await assert.rejects(sealBackup({note:"x".repeat(2*1024*1024)},key,binding), /size/);
});

test("replacement device restores synthetic records with the recovery secret and wrapped key", async () => {
  const {key,recoverySecret,recoveryEnvelope} = await provisionBackupRecovery(binding);
  const sealed = await sealBackup(sample,key,binding);
  const downloaded = JSON.parse(JSON.stringify(recoveryEnvelope));
  assert.deepEqual(Object.keys(downloaded).sort(), ["keyId","nonce","salt","version","wrapped"]);
  assert.ok(!JSON.stringify(downloaded).includes(recoverySecret));
  const recovered = await recoverBackupKey(downloaded,recoverySecret,binding);
  assert.equal(key.extractable,false);
  assert.equal(recovered.extractable,false);
  assert.deepEqual(await openBackup(sealed,recovered,binding),sample);
});

test("recovery rejects incorrect secrets, account and key substitution, and altered metadata", async () => {
  const {recoverySecret,recoveryEnvelope} = await provisionBackupRecovery(binding);
  const other = await provisionBackupRecovery(binding);
  await assert.rejects(recoverBackupKey(recoveryEnvelope,other.recoverySecret,binding));
  await assert.rejects(recoverBackupKey(recoveryEnvelope,"AAA=",binding));
  await assert.rejects(recoverBackupKey(recoveryEnvelope,recoverySecret,{...binding,accountId:crypto.randomUUID()}));
  const keyId = crypto.randomUUID();
  await assert.rejects(recoverBackupKey({...recoveryEnvelope,keyId},recoverySecret,{...binding,keyId}));
  for (const field of ["salt","nonce","wrapped"]) {
    const original = recoveryEnvelope[field];
    const changed = (original[0]==="A"?"B":"A") + original.slice(1);
    await assert.rejects(recoverBackupKey({...recoveryEnvelope,[field]:changed},recoverySecret,binding));
  }
  await assert.rejects(recoverBackupKey({...recoveryEnvelope,version:2},recoverySecret,binding));
});
