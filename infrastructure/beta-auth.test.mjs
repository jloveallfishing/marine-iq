import { test } from "node:test";
import assert from "node:assert/strict";
import { createBetaAuth } from "./beta-auth.mjs";

test("recovery uses a fixed callback and account switches sign out before signing in", async () => {
  const calls = [];
  const auth = createBetaAuth({
    resetPasswordForEmail: (...args) => { calls.push(args); },
    updateUser: (...args) => { calls.push(args); },
    signOut: (...args) => { calls.push(args); return {}; },
    signInWithPassword: (...args) => { calls.push(args); },
  }, "https://beta.example.invalid/");
  const sample = { email: "synthetic@example.invalid", password: "synthetic-only" };
  await auth.recoverPassword(sample.email);
  await auth.completePasswordChange(sample.password);
  await auth.switchAccount(sample);
  assert.deepEqual(calls, [
    [sample.email, { redirectTo: "https://beta.example.invalid/beta-auth.html" }],
    [{ password: sample.password }], [{ scope: "local" }], [sample],
  ]);
});
