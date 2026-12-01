// Standalone integration test. Uses an isolated local PostgreSQL 17 container with no network.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { readFileSync, readdirSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";
import { createEncryptedSync } from "./encrypted-sync.mjs";

const name = "marinecast-sync-" + crypto.randomUUID();
const docker = (...args) => execFileSync("docker", args, { encoding:"utf8" });
const psqlArgs = ["exec","-i",name,"psql","-U","postgres","-Atq","-v","ON_ERROR_STOP=1"];
function sql(query) {
  return execFileSync("docker", psqlArgs, {input:query,encoding:"utf8",maxBuffer:20_000_000,stdio:["pipe","pipe","pipe"]}).trim();
}
function parallelSql(query) {
  return new Promise((resolve,reject) => {
    const child = spawn("docker",psqlArgs);
    let output = "", errors = "";
    child.on("error",reject);
    child.stdin.on("error",reject);
    child.stdout.on("data", data => output += data);
    child.stderr.on("data", data => errors += data);
    child.on("close", code => code === 0 ? resolve(output.trim()) : reject(new Error(errors)));
    child.stdin.end(query);
  });
}
const quote = value => "'" + value.replaceAll("'","''") + "'";
const json = value => quote(JSON.stringify(value)) + "::jsonb";
const customer = crypto.randomUUID(), other = crypto.randomUUID();
const as = (account, query) => `set role authenticated; set request.jwt.claims='${JSON.stringify({sub:account,aal:'aal1'})}'; ${query}`;
const migrate = { format:"marinecast-backup",version:2,entries:[{note:"synthetic-catch"}] };
const validateSnapshot = snapshot => assert.equal(snapshot.format,"marinecast-backup");
const expectError = (query, pattern) => assert.throws(() => sql(query),
  error => pattern.test(error.stderr));
const client = accountId => createEncryptedSync({
  accountId, validateSnapshot,
  readLegacy() {
    const row = sql(as(accountId,"select jsonb_build_object('revision',revision,'snapshot',backup) from public.fishing_backups;"));
    return row ? JSON.parse(row) : null;
  },
  rpc(method,args) {
    if (method === "beta_read_encrypted_backup") {
      return JSON.parse(sql(as(accountId,`select coalesce(public.${method}(),'null'::jsonb);`)));
    }
    const response = sql(as(accountId,`select public.${method}(${args.expected_revision},${json(args.sealed)},${args.recovery_material ? json(args.recovery_material) : "null"});`));
    return response ? Number(response) : null;
  }
});

let started = false;
try {
  docker("run","--pull=never","--rm","--network","none","-d","--name",name,
    "-e","POSTGRES_HOST_AUTH_METHOD=trust","postgres:17","postgres","-c","listen_addresses=");
  started = true;
  for (let attempt = 0; ; attempt++) {
    try {
      if (docker("exec",name,"cat","/proc/1/comm").trim() !== "postgres") {
        throw new Error("Waiting for the final PostgreSQL server.");
      }
      sql("select 1;");
      break;
    }
    catch (error) { if (attempt === 49) throw error; await delay(200); }
  }
  sql(readFileSync(new URL("../supabase/tests/bootstrap.sql",import.meta.url),"utf8"));
  const migrations = new URL("../supabase/migrations/",import.meta.url);
  for (const file of readdirSync(migrations).filter(file => file.endsWith(".sql")).sort()) {
    sql(readFileSync(new URL(file,migrations),"utf8"));
  }
  sql(`insert into auth.users(id) values('${customer}'),('${other}');`);
  const legacyWrite = revision => `select public.beta_save_backup(${revision},${json(migrate)});`;
  assert.equal(sql(as(customer,legacyWrite(0))),"1");
  const device = client(customer), replacement = client(customer), another = client(other);
  const {prepared:stale,recoverySecret:staleSecret} = await device.prepareMigration();
  await assert.rejects(device.commitMigration(stale,"AAA="));
  assert.equal(await device.migrationStatus(stale),"retryable");
  assert.equal(sql(as(customer,legacyWrite(1))),"2");
  assert.equal(await device.commitMigration(stale,staleSecret),null);
  assert.equal(await device.migrationStatus(stale),"conflict");
  const oversized = {...migrate,entries:[{note:"x".repeat(10_000_000)}]};
  const oversizedClient = createEncryptedSync({accountId:customer,validateSnapshot,
    readLegacy:()=>({revision:2,snapshot:oversized}),
    rpc:()=>assert.fail("Unexpected write for oversized backup")});
  await assert.rejects(oversizedClient.prepareMigration(),/size/);
  assert.equal(sql(as(customer,"select revision from public.fishing_backups;")),"2");
  const {prepared,recoverySecret} = await device.prepareMigration();
  assert.ok(!JSON.stringify(prepared).includes(recoverySecret));
  assert.deepEqual(await device.verifyPrepared(prepared,recoverySecret),migrate);
  const cutover = `select public.beta_write_encrypted_backup(2,${json(prepared.sealed)},${json(prepared.recoveryEnvelope)});`;
  sql(as(customer,`begin; ${cutover} rollback;`));
  assert.equal(await device.migrationStatus(prepared),"retryable");
  assert.equal(await device.commitMigration(prepared,recoverySecret),3);
  assert.equal(await device.migrationStatus(prepared),"committed");
  assert.equal(sql(as(customer,"select count(*) from public.fishing_backups;")),"0");
  expectError(as(customer,legacyWrite(0)),/Upgrade required/);
  expectError(as(customer,legacyWrite(2)),/Upgrade required/);
  assert.equal(await another.read(),null);
  assert.equal(sql(as(other,legacyWrite(0))),"1");
  expectError(as(other,"select * from marinecast_private.encrypted_backups;"),/permission denied/);
  expectError("set role anon; select public.beta_read_encrypted_backup();",/permission denied/);
  expectError(as(customer,`select public.beta_write_encrypted_backup(3,${json(migrate)});`),/Invalid encrypted backup/);
  const remote = await replacement.read();
  const key = await replacement.unlock(remote,recoverySecret);
  assert.deepEqual(await replacement.open(remote,key),migrate);
  assert.ok(!JSON.stringify(remote).includes("synthetic-catch"));

  const writeA = `select public.beta_write_encrypted_backup(3,${json(remote.envelope)});`;
  // Generate separate, valid revision-4 payloads using the authenticated client before racing the real SQL writes.
  const {sealBackup} = await import("./encrypted-backup.mjs");
  const binding = {accountId:customer,keyId:remote.envelope.keyId,revision:4};
  const changes = [{...migrate,entries:[{note:"device-one"}]},{...migrate,entries:[{note:"device-two"}]}];
  const candidates = await Promise.all(changes.map(snapshot => sealBackup(snapshot,key,binding)));
  const race = await Promise.all(candidates.map(candidate => parallelSql(as(customer,
    `select public.beta_write_encrypted_backup(3,${json(candidate)});`))));
  assert.deepEqual([...race].sort(),["","4"]);
  const latest = await replacement.read();
  assert.deepEqual(await replacement.open(latest,key),changes[race.indexOf("4")]);
  assert.equal(await device.save(changes[race.indexOf("")],key,remote),null);
  assert.equal(sql(as(customer,writeA)),"");
  const large = {...migrate,entries:Array.from({length:1000},() => ({note:"x".repeat(9980)}))};
  const padding = 10_000_000 - Buffer.byteLength(JSON.stringify(large));
  assert.ok(padding >= 0 && padding <= 10_000);
  large.entries[0].note += "x".repeat(padding);
  assert.equal(Buffer.byteLength(JSON.stringify(large)),10_000_000);
  assert.equal(await device.save(large,key,latest),5);
  assert.deepEqual(await device.open(await device.read(),key),large);
  large.entries[0].note += "x";
  await assert.rejects(device.save(large,key,await device.read()),/size/);
  assert.equal((await device.read()).revision,5);
  // Restore the synthetic database into a separate, empty database on the networkless server.
  // The server already has the fixture roles; this does not restore or validate cluster globals.
  const archive = execFileSync("docker",["exec",name,"pg_dump","-U","postgres","-Fc","postgres"],
    {maxBuffer:30_000_000});
  docker("exec",name,"createdb","-U","postgres","marinecast_restore");
  execFileSync("docker",["exec","-i",name,"pg_restore","-U","postgres","--exit-on-error",
    "--single-transaction","--dbname=marinecast_restore"],{input:archive});
  const restored = query => execFileSync("docker",[...psqlArgs,"-d","marinecast_restore"],
    {input:query,encoding:"utf8",maxBuffer:20_000_000}).trim();
  const restoredBackup = JSON.parse(restored(as(customer,"select public.beta_read_encrypted_backup();")));
  assert.equal(restoredBackup.revision,5);
  const original = await device.read();
  assert.deepEqual(restoredBackup,original);
  assert.equal(restored(as(other,"select public.beta_read_encrypted_backup() is null;")),"t");
  assert.equal(restored(as(customer,"select count(*) from public.fishing_backups;")),"0");
  sql(`update marinecast_private.accounts set suspended=true where user_id='${customer}';`);
  await assert.rejects(device.read(),/Active account required/);
  expectError(as(customer,writeA),/Active account required/);
  console.log("PASS: six migrations, stale migration, transaction rollback, lost-response readback, older client protection, concurrent edits, account isolation, suspension, replacement-device recovery, and an exact 10 MB encrypted round trip and oversized-write rejection. Synthetic archive restored and verified in a separate database.");
} finally {
  if (started) docker("rm","-f",name);
}
