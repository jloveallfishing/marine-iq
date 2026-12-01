// Supabase capability adapter for the encrypted review. The account client is verified
// by the caller before every request and the workspace guard is checked again on return.
export function createEncryptedSyncTransport({verifiedClient, current, accountId}) {
  async function request(operation) {
    if (!current(accountId)) throw new Error("The active workspace changed.");
    const client = await verifiedClient();
    if (!client || !current(accountId)) throw new Error("Encrypted sync is unavailable.");
    const {data,error} = await operation(client);
    if (!current(accountId)) throw new Error("The active workspace changed.");
    if (error) throw error;
    return data;
  }
  return {
    rpc(method,args) {
      if (method !== "beta_read_encrypted_backup" && method !== "beta_write_encrypted_backup") {
        throw new Error("Unsupported encrypted sync operation.");
      }
      return request(client => client.rpc(method,args));
    },
    async readLegacy() {
      const row = await request(client => client.from("fishing_backups")
        .select("backup,revision").eq("user_id",accountId).maybeSingle());
      return row ? {snapshot:row.backup,revision:row.revision} : null;
    }
  };
}
