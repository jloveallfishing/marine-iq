import assert from "node:assert/strict";
import {test} from "node:test";
import {createEncryptedSyncTransport} from "./encrypted-sync-transport.mjs";

test("encrypted Supabase transport denies legacy writes and discards a late result across workspaces", async () => {
  let active = "account", calls = [];
  let finish;
  const result = new Promise(resolve => { finish = resolve; });
  const adapter = createEncryptedSyncTransport({
    accountId:"account", current:id => active === id,
    verifiedClient:async () => ({rpc(method) { calls.push(method); return result; }})
  });
  assert.throws(() => adapter.rpc("beta_save_backup",{}), /Unsupported/);
  assert.deepEqual(calls,[]);
  const pending = adapter.rpc("beta_read_encrypted_backup");
  await Promise.resolve();
  active = "other";
  finish({data:{revision:1}});
  await assert.rejects(pending,/workspace changed/);
  await assert.rejects(adapter.rpc("beta_read_encrypted_backup"),/workspace changed/);
  assert.deepEqual(calls,["beta_read_encrypted_backup"]);
});
