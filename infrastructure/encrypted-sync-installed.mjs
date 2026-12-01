import {createEncryptedSync} from "./encrypted-sync.mjs";
import {openSyncJournal} from "./encrypted-sync-browser.mjs";
import {mountReview} from "./encrypted-sync-review.mjs";
import {createEncryptedSyncTransport} from "./encrypted-sync-transport.mjs";

export async function mountInstalledReview({
  notice,accountId,current,verifiedClient,snapshot,validateEncrypted,replace,isPending
}) {
  const url = new URL("./encrypted-sync-browser.html",import.meta.url);
  const response = await fetch(url);
  if (!response.ok || !current(accountId)) throw new Error("Encrypted sync is unavailable.");
  const markup = new DOMParser().parseFromString(await response.text(),"text/html");
  if (!current(accountId)) throw new Error("The active workspace changed.");
  const container = document.createElement("div");
  const root = container.attachShadow({mode:"open"});
  root.append(markup.querySelector("style"),markup.querySelector("main"));
  notice.append(container);
  const transport = createEncryptedSyncTransport({verifiedClient,current,accountId});
  const sync = createEncryptedSync({accountId,...transport,validateSnapshot:validateEncrypted});
  return mountReview({
    sync,root,journal:openSyncJournal(accountId),current:()=>current(accountId),
    snapshot() {
      if (!current(accountId) || isPending()) throw new Error("Save local changes before backing up.");
      return snapshot();
    },
    restore(data) {
      if (!current(accountId) || isPending()) throw new Error("Save local changes before restoring.");
      replace(data);
      location.reload();
    }
  });
}
