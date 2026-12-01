window.MarineAccountSync = (() => {
  const key = 'sync-state';
  const workspace = MarineWorkspace;
  const script = src => new Promise((resolve,reject)=>{
    const element = document.createElement('script');
    const existing=document.querySelector('script[src="'+src+'"]');
    if(existing) {
      if(existing.dataset.loaded) {resolve();return;}
      existing.addEventListener('load',resolve,{once:true});
      existing.addEventListener('error',reject,{once:true});
      return;
    }
    element.src = src;
    element.onload = ()=>{element.dataset.loaded='true';resolve();};
    element.onerror = ()=>{element.remove();reject();};
    document.head.append(element);
  });
  const ordered = value => {
    if (Array.isArray(value)) return value.map(ordered);
    if (value && typeof value==='object') {
      return Object.fromEntries(Object.keys(value).sort().map(name=>[name,ordered(value[name])]));
    }
    return value;
  };
  async function hash(snapshot) {
    const {exportedAt, release, statistics, ...records} = snapshot;
    const data = new TextEncoder().encode(JSON.stringify(ordered(records)));
    const digest = await crypto.subtle.digest('SHA-256',data);
    return Array.from(new Uint8Array(digest),byte=>byte.toString(16).padStart(2,'0')).join('');
  }
  function empty(data) {
    return !data.entries.length&&!data.locations.length&&!data.favorites.locations.length&&
      !data.favorites.species.length&&!data.activeTrip&&!data.lastLocation&&!data.recentPlaces.length&&
      !Object.keys(data.preferences).length;
  }
  function install({snapshot, validateCloud, validateEncrypted, replace, isPending}) {
    const $ = name=>document.getElementById(name);
    const status = text=>{$('sync-status').textContent=text;};
    let meta = {};
    try {meta=JSON.parse(workspace.storage.getItem(key))||{};} catch {}
    function save(values) {
      const next = {...meta,...values};
      const data=JSON.stringify(next);
      workspace.storage.setItem(key,data);
      if(workspace.storage.getItem(key)!==data)throw Error('Cloud sync status could not be saved on this device.');
      meta=next;
    }
    let conflict, request, active=false, timer, navigating=false;
    const notice = $('account-sync');
    function controls() {
      $('sync-toggle').textContent=meta.enabled?'Pause cloud sync':'Enable cloud sync';
      $('sync-now').hidden=!meta.enabled;
      $('sync-conflict').hidden=!conflict;
    }
    notice.hidden=false;
    $('lock-workspace').onclick=()=>{
      if(isPending()&&!confirm('Unsaved changes will be lost when this workspace locks. Lock anyway?'))return;
      workspace.closeOnDevice();
    };
    if (['localhost','127.0.0.1'].includes(location.hostname) &&
        new URLSearchParams(location.search).get('encrypted-sync-review')==='1') {
      $('sync-toggle').hidden=true;
      status('Opening local encrypted sync review…');
      const accountId=workspace.account;
      const current=id=>workspace.current()&&workspace.account===id;
      import('./infrastructure/encrypted-sync-installed.mjs')
        .then(module=>module.mountInstalledReview({notice,accountId,current,verifiedClient,snapshot,validateEncrypted,replace,isPending}))
        .then(()=>{if(current(accountId))status('Local encrypted sync review');})
        .catch(()=>{if(current(accountId))status('Encrypted sync is unavailable. Your records remain on this device.');});
      // Never schedule or enable the legacy writer in the encrypted review.
      return {beginDelete(){throw Error('Wait for the encrypted sync review to close before deleting records.');},cancelDelete(){}};
    }
    controls();
    if (meta.enabled) status('Saved on this device. Checking cloud sync…');
    const expiry=workspace.offlineUntil();
    if(expiry)status('Offline workspace access until '+new Intl.DateTimeFormat('en-US',{
      dateStyle:'medium',timeStyle:'short',timeZone:'America/Los_Angeles'
    }).format(expiry)+' Pacific. '+(meta.enabled?'Cloud sync will check when you reconnect.':'Cloud sync is off.'));
    async function verifiedClient() {
      request ??= (window.supabase?Promise.resolve():script('./vendor/supabase/supabase.js'))
        .then(()=>window.MarineBeta?undefined:script('./beta-client.js?v=3400')).then(()=>MarineBeta.connect())
        .catch(error=>{request=null;throw error;});
      const connection=await request;
      if(!connection){request=null;throw Error('The account service is unavailable.');}
      const {client}=connection;
      const account=await client.auth.getUser();
      if(account.error?.status===401||account.error?.status===403||(!account.error&&!account.data?.user)) {
        workspace.lock('expired',true);return null;
      }
      if(account.error) throw account.error;
      if(account.data.user.id!==workspace.account){workspace.lock('switched',true);return null;}
      const membership=MarineBeta.checked(await client.rpc('beta_membership'));
      if (!membership?.active) {workspace.lock('suspended',true);return null;}
      const session=MarineBeta.checked(await client.auth.getSession()).session;
      if (!workspace.current() || session?.user?.id!==workspace.account) {
        workspace.lock('expired',true);return null;
      }
      workspace.renew(session);
      return client;
    }
    function readCloud(client) {
      return client.from('fishing_backups').select('backup,revision').maybeSingle().then(MarineBeta.checked);
    }
    function checkedRevision(remote) {
      const revision=remote?.revision??0;
      if(!Number.isSafeInteger(revision)||revision<0)throw Error('Cloud revision unavailable.');
      if(remote)validateCloud(remote.backup);
      return revision;
    }
    async function run(choice) {
      if(active||navigating||!workspace.current()||(!meta.enabled&&choice))return;
      active=true;
      $('sync-toggle').disabled=true;$('sync-now').disabled=true;
      try {
        if (!navigator.onLine) throw Error('Offline');
        const client=await verifiedClient();
        if(!client||!meta.enabled)return;
        if(isPending()) {status('Cloud sync pending. Recover or save changes on this device first.');return;}
        const local=snapshot(), localHash=await hash(local);
        const remote=await readCloud(client), revision=checkedRevision(remote);
        const remoteHash=remote?await hash(remote.backup):null;
        if(isPending()||await hash(snapshot())!==localHash||!workspace.current()){
          schedule();return;
        }
        if(choice && (conflict?.revision!==revision||conflict?.localHash!==localHash)) {
          choice=null;
        }
        conflict=null;
        if (localHash===remoteHash || (revision===meta.revision && localHash===meta.hash)) {
          save({revision,hash:localHash});
          status('Synchronized. This device and the cloud have the same saved version.');
          return;
        }
        if (choice==='cloud'||(remote&&(
          (meta.revision===undefined && empty(local)) ||
          (revision!==meta.revision && localHash===meta.hash)
        ))) {
          replace(remote.backup);
          save({revision,hash:await hash(snapshot())});
          navigating=true;
          location.reload();
          return;
        }
        if ((!remote&&meta.revision===undefined)||revision===meta.revision||choice==='local') {
          const result=MarineBeta.checked(await client.rpc('beta_save_backup',{expected_revision:revision,snapshot:local}));
          if (!workspace.current()) return;
          if (!result) {status('Cloud changed during sync. Checking again…');schedule();return;}
          save({revision:result,hash:localHash});
          status('Synchronized. Changes were saved on this device and in the cloud.');
          if(isPending()||await hash(snapshot())!==localHash)schedule();
          return;
        }
        conflict={localHash,revision,backup:remote?.backup};
        status('Saved on this device. Cloud sync needs your review.');
      } catch {
        if (workspace.current() && meta.enabled) status('Saved on this device. Cloud sync pending or unavailable.');
      } finally {
        active=false;controls();
        $('sync-toggle').disabled=false;$('sync-now').disabled=false;
      }
    }
    function schedule() {clearTimeout(timer);timer=setTimeout(()=>void run(),1200);}
    $('sync-toggle').onclick=()=>{
      try {
        if(!meta.enabled&&!confirm('Store a copy of this private workspace in your MarineCast cloud account?'))return;
        save({enabled:!meta.enabled});
        conflict=null;
        controls();
        status(meta.enabled?'Saved on this device. Checking cloud sync…':'Saved on this device. Cloud sync is paused.');
        if(meta.enabled)schedule();
      } catch {status('Cloud sync settings could not be saved on this device.');}
    };
    $('sync-now').onclick=()=>void run();
    $('sync-export').onclick=()=>{
      if(!workspace.current()||!conflict?.backup)return;
      const url=URL.createObjectURL(new Blob([JSON.stringify(conflict.backup,null,2)],{type:'application/json'}));
      const link=document.createElement('a');
      link.href=url;link.download='marinecast-cloud-conflict.json';link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    };
    $('sync-keep').onclick=()=>{if(confirm('Replace the cloud copy with this device’s records?'))void run('local');};
    $('sync-restore').onclick=()=>{if(conflict?.backup&&confirm('Replace this device’s records with the cloud copy?'))void run('cloud');};
    window.addEventListener('marinecast-private-write',()=>{
      if(!meta.enabled)return;
      status('Cloud sync pending. Saving recent changes on this device.');
      schedule();
    });
    window.addEventListener('online',schedule);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)schedule();});
    setInterval(()=>{if(!document.hidden)void run();},60000);
    schedule();
    return {
      beginDelete() {
        if(active)throw Error('Wait for the current account check to finish, then retry.');
        navigating=true;
      },
      cancelDelete() {navigating=false;}
    };
  }
  return {install};
})();
