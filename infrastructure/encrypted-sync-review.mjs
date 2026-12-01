import { createBrowserSync } from "./encrypted-sync-browser.mjs";

// The isolated test harness supplies an account-bound transport and synthetic workspace.
export function mountReview({sync,journal,snapshot,root=document,current=()=>true,restore}) {
  const byId = id => root.getElementById(id);
  const status = message => { byId("status").textContent = message; };
  let controller, conflict, base, recovered;
  async function updateJournal() {
    const {pending,lastSuccessfulAt} = await journal.read();
    byId("last").textContent = lastSuccessfulAt ? "Last successful backup on this device: " +
      new Intl.DateTimeFormat("en-US",{dateStyle:"short",timeStyle:"short",timeZone:"America/Los_Angeles"})
        .format(new Date(lastSuccessfulAt)) + " Pacific" : "No successful backup recorded on this device.";
    return pending;
  }
  function showPreview(title, cloud, local) {
    byId("review").hidden = false;
    byId("review-title").textContent = title;
    byId("cloud").textContent = "Cloud\n" + JSON.stringify(cloud,null,2);
    byId("local").hidden = !local;
    byId("local").textContent = local ? "Pending on this device\n" + JSON.stringify(local,null,2) : "";
    byId("resolve").hidden = !local;
    byId("download").hidden = !local;
    byId("apply-recovery").hidden = !!local || !restore;
  }
  async function flush() {
    if (!controller) return;
    const result = await controller.flush();
    await updateJournal();
    if (result.state === "conflict") {
      const {local,cloud} = await controller.review(result);
      conflict = {result,local};
      showPreview("Review backup conflict",cloud,local);
      status("Two versions are available. Your pending backup is still saved on this device.");
    } else if (result.state === "synced") {
      conflict = null;
      // Refresh the reference for subsequent offline edits if the connection is still available.
      base = await sync.read().catch(() => base);
      byId("review").hidden = true;
      status("Encrypted backup synchronized.");
    } else if (result.state === "unavailable") {
      status("Encrypted sync is unavailable. Your pending backup remains on this device.");
    }
  }
  function run(action) {
    return async event => {
      event?.preventDefault();
      if (!current()) return;
      try { await action(); }
      catch {
        const pending = await updateJournal().catch(() => null);
        if (!current()) return;
        status(pending ? "Sync could not finish. Your pending backup remains on this device." :
          "Encrypted backup is unavailable. Check your recovery key and connection, or export your local records.");
      }
    };
  }
  byId("recover").onsubmit = run(async () => {
    const secret = byId("key").value;
    byId("key").value = "";
    const remote = await sync.read();
    const key = await sync.unlock(remote,secret);
    recovered = await sync.open(remote,key);
    if (!current()) return;
    base = remote;
    controller = createBrowserSync({sync,journal,key});
    showPreview("Recovery preview",recovered);
    status("Encrypted backup verified. Review these records.");
    if (await updateJournal()) await flush();
  });
  byId("apply-recovery").onclick = run(async () => {
    if (recovered && restore && confirm("Replace this device’s records with the verified cloud copy? Export local records first.")) {
      await restore(recovered);
    }
  });
  byId("backup").onclick = run(async () => {
    if (!controller) return status("Unlock your encrypted backup first.");
    if (!(await updateJournal())) {
      await controller.queue(await snapshot(),base);
      status("Encrypted backup pending.");
    }
    await flush();
  });
  byId("download").onclick = () => {
    if (!current() || !conflict) return;
    const {pending,remote} = conflict.result;
    const checkpoint = {format:"marinecast-encrypted-conflict",version:1,cloud:remote,
      pending:{revision:pending.revision+1,envelope:pending.sealed}};
    const url = URL.createObjectURL(new Blob([JSON.stringify(checkpoint)],{type:"application/json"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = "marinecast-encrypted-conflict.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url),1000);
  };
  byId("resolve").onclick = run(async () => {
    if (!conflict || !confirm("Use the pending copy as the next cloud backup? Export both copies first if you need both versions.")) return;
    await controller.resolve(conflict.result,conflict.local);
    await flush();
  });
  window.addEventListener("online",run(flush));
  return updateJournal().then(pending => {
    if (pending) status("An encrypted backup is pending. Unlock to resume synchronization.");
  });
}
