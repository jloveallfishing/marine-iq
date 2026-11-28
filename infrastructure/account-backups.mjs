// An explicit backup transport. Keep the existing guest data and restore preview independent.
export function createAccountBackupAccess(client) {
  let account = null;
  let generation = 0;
  function switchAccount(userId) {
    generation++;
    account = userId;
  }
  async function request(token, backup) {
    if (!account || !token) throw new Error("Sign in to access an account backup.");
    const userId = account;
    const started = generation;
    try {
      const result = await client({ userId, token, backup });
      if (started === generation) return result;
    } catch (error) {
      if (started === generation) throw error;
    }
    throw new Error("The active account changed.");
  }
  return { switchAccount, read: token => request(token), write: (token, backup) => request(token, backup) };
}
