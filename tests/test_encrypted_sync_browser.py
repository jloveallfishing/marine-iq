"""Exercise the isolated encrypted sync review. No hosted service is used."""
import os
import shutil
import subprocess
import time
import urllib.request

from playwright.sync_api import sync_playwright


def main():
    server = subprocess.Popen(["python", "-m", "http.server", "8931", "--bind", "127.0.0.1"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    address = "http://127.0.0.1:8931/infrastructure/encrypted-sync-browser.html"
    try:
        for _ in range(40):
            try:
                urllib.request.urlopen(address, timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as playwright:
            engine = os.environ.get("MARINECAST_SYNC_BROWSER", "chromium")
            browser_type = getattr(playwright, engine)
            executable = shutil.which("chromium") if engine == "chromium" and not os.path.exists(browser_type.executable_path) else None
            browser = browser_type.launch(executable_path=executable)
            page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
            page.goto(address)
            page.evaluate("""async () => {
              const assert = (ok,desc) => { if (!ok) throw Error(desc); };
              const {createEncryptedSync} = await import('./encrypted-sync.mjs');
              const {openSyncJournal,createBrowserSync} = await import('./encrypted-sync-browser.mjs');
              const {mountReview} = await import('./encrypted-sync-review.mjs');
              window.MarineWorkspace = {guest:true,storage:localStorage};
              const script = document.createElement('script');
              script.src = '../marine-data.js';
              await new Promise((resolve,reject) => {
                script.onload=resolve; script.onerror=reject; document.head.append(script);
              });
              const owner = crypto.randomUUID();
              const makeSnapshot = label => ({
                format:'marinecast-backup',version:2, locations:[{id:'spot',name:label,latitude:37.123456,longitude:-122}],
                favorites:{locations:['spot'],species:[]}, entries:[], preferences:{},
                activeTrip:null,lastLocation:null,recentPlaces:[]
              });
              let remote, disconnect=false, loseResponse=false, writes=0;
              const sync = createEncryptedSync({
                accountId:owner,readLegacy:()=>({revision:1,snapshot:makeSnapshot('Initial')}),
                validateSnapshot:data=>MarineData.validateSyncBackup(data,[]),
                rpc(name,args) {
                  if (disconnect) throw Error('Offline');
                  if (name==='beta_read_encrypted_backup') return remote;
                  if (remote && args.expected_revision!==remote.revision) return null;
                  assert(!JSON.stringify(args).includes('37.123456'),'private coordinates reached RPC');
                  remote={revision:args.expected_revision+1,envelope:args.sealed,recovery:args.recovery_material??remote.recovery};
                  writes++;
                  if (loseResponse) throw Error('Response lost');
                  return remote.revision;
                }
              });
              const {prepared,recoverySecret} = await sync.prepareMigration();
              await sync.commitMigration(prepared,recoverySecret);
              const key = await sync.unlock(remote,recoverySecret);
              const first = openSyncJournal(owner);
              const tab = openSyncJournal(owner);
              const controller = createBrowserSync({sync,journal:first,key});
              const base=remote;
              await controller.queue(makeSnapshot('Offline edit'),base);
              let competing=false;
              try { await createBrowserSync({sync,journal:tab,key}).queue(makeSnapshot('Unexpected'),base); }
              catch { competing=true; }
              assert(competing,'second tab overwrote pending edit');
              await first.close();
              await tab.close();
              const reopened = openSyncJournal(owner);
              const pending = await reopened.read();
              assert(pending.pending && !JSON.stringify(pending).includes('Offline edit'),'pending did not survive securely');
              const separate = openSyncJournal(crypto.randomUUID());
              assert(!(await separate.read()).pending,'journal crossed account boundary');
              await separate.close();
              const again = createBrowserSync({sync,journal:reopened,key});
              disconnect=true;
              let offline=false;
              try { await again.flush(); } catch { offline=true; }
              assert(offline && (await reopened.read()).pending,'offline pending was lost');
              disconnect=false;
              await sync.save(makeSnapshot('Second device'),key,base);
              const conflict=await again.flush();
              const copies=await again.review(conflict);
              assert(conflict.state==='conflict' && copies.local.locations[0].name==='Offline edit' &&
                copies.cloud.locations[0].name==='Second device','conflict review missing a copy');
              await again.resolve(conflict,copies.local);
              loseResponse=true;
              try { await again.flush(); } catch {}
              loseResponse=false;
              assert((await reopened.read()).pending,'lost response cleared pending');
              const before=writes;
              assert((await again.flush()).state==='synced' && writes===before,'lost response caused duplicate write');
              assert((await reopened.read()).lastSuccessfulAt,'missing successful timestamp');
              const originalPut = IDBObjectStore.prototype.put;
              let quota = false;
              try {
                IDBObjectStore.prototype.put = () => { throw new DOMException('Quota exceeded','QuotaExceededError'); };
                await again.queue(makeSnapshot('Keep locally'),remote);
              } catch (error) { quota = error.name === 'QuotaExceededError'; }
              finally { IDBObjectStore.prototype.put = originalPut; }
              assert(quota && !(await reopened.read()).pending && writes===before,'storage failure acknowledged a write');
              await again.queue(makeSnapshot('Retry after quota'),remote);
              assert((await again.flush()).state==='synced','queue did not recover after quota failure');
              const invalid=makeSnapshot('Invalid');
              invalid.locations[0].latitude=200;
              let rejected=false;
              try { await again.queue(invalid,remote); } catch { rejected=true; }
              assert(rejected && !(await reopened.read()).pending,'malformed records were queued');
              await mountReview({sync,journal:reopened,snapshot:()=>makeSnapshot('Manual backup')});
              window.syntheticSecret = recoverySecret;
              window.disconnectSync = value => { disconnect=value; };
            }""")
            page.locator("#key").fill("invalid")
            page.get_by_role("button", name="Preview recovery").click()
            page.get_by_text("Encrypted backup is unavailable.", exact=False).wait_for()
            page.locator("#key").fill(page.evaluate("window.syntheticSecret"))
            page.get_by_role("button", name="Preview recovery").click()
            page.get_by_role("heading", name="Recovery preview").wait_for()
            page.evaluate("window.disconnectSync(true)")
            page.get_by_role("button", name="Back Up Now").click()
            page.get_by_text("Your pending backup remains on this device.", exact=False).wait_for()
            page.evaluate("window.disconnectSync(false); window.dispatchEvent(new Event('online'))")
            page.get_by_text("Encrypted backup synchronized.", exact=True).wait_for()
            page.get_by_text("Last successful backup on this device:", exact=False).wait_for()
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            page.goto(address + "?encrypted-sync-review=1")
            page.evaluate("""async () => {
              const {createEncryptedSync} = await import('./encrypted-sync.mjs');
              const account = crypto.randomUUID();
              const snapshot = {format:'marinecast-backup',version:2,entries:[],locations:[]};
              let remote;
              const sync = createEncryptedSync({accountId:account,validateSnapshot:()=>{},
                readLegacy:()=>({snapshot,revision:1}),rpc(name,args) {
                  remote={revision:2,envelope:args.sealed,recovery:args.recovery_material};
                  return 2;
                }});
              const {prepared,recoverySecret} = await sync.prepareMigration();
              await sync.commitMigration(prepared,recoverySecret);
              window.syntheticSecret = recoverySecret;
              window.calls = [];
              window.MarineWorkspace = {account,storage:localStorage,offlineUntil:()=>null,current:()=>true,renew:()=>{}};
              window.supabase = {};
              window.MarineBeta = {checked:result=>result.data,connect:async ()=>({client:{
                auth:{getUser:async ()=>({data:{user:{id:account}}}),getSession:async ()=>({data:{session:{user:{id:account}}}})},
                rpc(name) {
                  window.calls.push(name);
                  if (name==='beta_membership') return {data:{active:true}};
                  if (name==='beta_read_encrypted_backup') return {data:remote};
                  throw Error('Unexpected RPC '+name);
                }
              }})};
              for (const id of ['sync-status','lock-workspace','sync-toggle','account-sync']) {
                const node=document.createElement('div'); node.id=id; document.body.append(node);
              }
              const script=document.createElement('script'); script.src='../marine-sync.js';
              await new Promise((resolve,reject)=>{script.onload=resolve;script.onerror=reject;document.head.append(script);});
              MarineAccountSync.install({snapshot,validateEncrypted:()=>{},replace:()=>{},isPending:()=>false});
            }""")
            page.locator("#account-sync #key").fill(page.evaluate("window.syntheticSecret"))
            page.locator("#account-sync").get_by_role("button", name="Preview recovery").click()
            page.locator("#account-sync").get_by_text("Encrypted backup verified.", exact=False).wait_for()
            assert page.evaluate("JSON.stringify(calls) === JSON.stringify(['beta_membership','beta_read_encrypted_backup'])")
            assert not page.locator("#sync-toggle").is_visible()
            browser.close()
            print(f"PASS: {engine} encrypted sync review, durable journal, conflict, recovery and backup")
    finally:
        server.terminate()
        server.wait()


if __name__ == "__main__":
    main()
