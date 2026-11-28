import { test } from "node:test";
import assert from "node:assert/strict";
import { createAccountBackupAccess } from "./account-backups.mjs";

test("switching accounts drops stale results, retains both backups and never copies guest data", async () => {
  const records = new Map([["a", { activeTrip: { retained: 2, released: 1 } }]]);
  let finish;
  const access = createAccountBackupAccess(({ userId, token, backup }) => {
    assert.equal(userId, token);
    if (backup) records.set(userId, backup);
    const data = records.get(userId);
    if (userId === "a") return new Promise(resolve => { finish = () => resolve(data); });
    return data;
  });
  access.switchAccount("a");
  const previous = access.read("a");
  access.switchAccount("b");
  assert.equal(await access.read("b"), undefined);
  finish();
  await assert.rejects(previous, /active account changed/);
  await access.write("b", { entries: ["Synthetic log"] });
  access.switchAccount(null);
  await assert.rejects(access.read("b"), /Sign in/);
  access.switchAccount("a");
  const restored = access.read("a");
  finish();
  assert.deepEqual(await restored, { activeTrip: { retained: 2, released: 1 } });
  assert.deepEqual(records.get("b"), { entries: ["Synthetic log"] });
});
