// Isolated browser integration for the review build.
export function openSyncJournal(accountId, {database = "marinecast-encrypted-sync-review"} = {}) {
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(accountId)) {
    throw new Error("An account is required.");
  }
  const opened = new Promise((resolve,reject) => {
    const request = indexedDB.open(database,1);
    request.onupgradeneeded = () => request.result.createObjectStore("journal");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  async function transact(change) {
    const db = await opened;
    return new Promise((resolve,reject) => {
      const transaction = db.transaction("journal",change ? "readwrite" : "readonly");
      const store = transaction.objectStore("journal");
      let result, failure;
      const request = store.get(accountId);
      request.onsuccess = () => {
        try {
          const current = request.result ?? {pending:null,lastSuccessfulAt:null};
          result = change ? change(current) : current;
          if (change) store.put(result,accountId);
        } catch (error) {
          failure = error;
          transaction.abort();
        }
      };
      transaction.oncomplete = () => resolve(result);
      transaction.onabort = () => reject(failure ?? transaction.error ?? new Error("Backup journal write failed."));
    });
  }
  return {
    read: () => transact(),
    replace(expectedId, pending, confirmed = false) {
      return transact(current => {
        if ((current.pending?.id ?? null) !== expectedId) {
          throw new Error("Pending backup changed in another window. Review it before retrying.");
        }
        return {pending,lastSuccessfulAt:confirmed ? new Date().toISOString() : current.lastSuccessfulAt};
      });
    },
    async close() { (await opened).close(); }
  };
}

export function createBrowserSync({sync,journal,key}) {
  const queuedCopy = pending => sync.open({revision:pending.revision + 1,envelope:pending.sealed},key);
  const sameEnvelope = (a,b) => ["version","keyId","nonce","ciphertext"].every(field => a[field] === b[field]);
  async function queue(snapshot, base, expectedId = null) {
    const sealed = await sync.stage(snapshot,key,base);
    return journal.replace(expectedId,{id:crypto.randomUUID(),revision:base.revision,sealed});
  }
  async function flush() {
    const {pending} = await journal.read();
    if (!pending) return {state:"idle"};
    let remote = await sync.read();
    if (remote?.envelope.keyId !== pending.sealed.keyId) {
      return {state:"unavailable", pending};
    }
    const confirmed = () => remote.revision === pending.revision + 1 && sameEnvelope(remote.envelope,pending.sealed);
    if (!confirmed() && remote.revision === pending.revision) {
      if (await sync.upload(pending.revision,pending.sealed) === pending.revision + 1) {
        await journal.replace(pending.id,null,true);
        return {state:"synced"};
      }
      remote = await sync.read();
    }
    if (remote && confirmed()) {
      await journal.replace(pending.id,null,true);
      return {state:"synced"};
    }
    if (!remote || remote.envelope.keyId !== pending.sealed.keyId) return {state:"unavailable",pending};
    return {state:"conflict",pending,remote};
  }
  return {
    queue, flush,
    async review({pending,remote}) {
      return {local:await queuedCopy(pending),cloud:await sync.open(remote,key)};
    },
    async resolve(conflict, reviewedSnapshot) {
      // Resolution creates a new queued revision. A further cloud change still causes a conflict.
      return queue(reviewedSnapshot,conflict.remote,conflict.pending.id);
    }
  };
}
