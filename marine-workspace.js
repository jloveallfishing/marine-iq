window.MarineWorkspace = (() => {
  const authKey = 'marinecast-beta-session';
  const flowKey = 'marinecast-beta-password-flow';
  const signal = 'marinecast-beta-session-change';
  const unlockKey = 'marinecast-private-unlock';
  const base = 'marinecast-private:';
  const encoder = new TextEncoder(), decoder = new TextDecoder();
  const encode = bytes => {
    let value = '';
    for (let i=0;i<bytes.length;i+=8192) value += String.fromCharCode(...bytes.subarray(i,i+8192));
    return btoa(value);
  };
  const decode = value => Uint8Array.from(atob(value), c=>c.charCodeAt(0));
  const validId = id => typeof id==='string' && /^[a-zA-Z0-9@_.-]{1,254}$/.test(id);
  const scoped = (id,key) => base+id+':'+key;
  function readSession() {
    try {return JSON.parse(sessionStorage.getItem(authKey));} catch {return null;}
  }
  function readTicket() {
    try {return JSON.parse(sessionStorage.getItem(unlockKey));} catch {return null;}
  }
  function valid(ticket,session=readSession()) {
    return validId(ticket?.id) && ticket.id===session?.user?.id &&
      Number.isFinite(ticket.until) && Date.now()<ticket.until &&
      Number.isFinite(session.expires_at) && Date.now()<session.expires_at*1000 &&
      !!ticket.key && !sessionStorage.getItem(flowKey);
  }
  function open(id,key) {
    const path = name => scoped(id,name);
    return {
      path,
      unseal(name,sealed) {
        if (sealed===null) return null;
        const bytes = decode(sealed);
        const payload = nacl.secretbox.open(bytes.subarray(24),bytes.subarray(0,24),key);
        const prefix = path(name)+'\0';
        const plain = payload && decoder.decode(payload);
        if (!plain || !plain.startsWith(prefix)) throw Error('Private records could not be decrypted.');
        return plain.slice(prefix.length);
      },
      getItem(name) { return this.unseal(name,localStorage.getItem(path(name))); },
      setItem(name,value) {
        const nonce = nacl.randomBytes(24);
        const cipher = nacl.secretbox(encoder.encode(path(name)+'\0'+value),nonce,key);
        const sealed = new Uint8Array(nonce.length+cipher.length);
        sealed.set(nonce);sealed.set(cipher,nonce.length);
        localStorage.setItem(path(name),encode(sealed));
      },
      removeItem(name) {localStorage.removeItem(path(name));}
    };
  }
  function revoke() {
    try {sessionStorage.removeItem(unlockKey);} catch {}
  }
  const lease = expiry => Math.min(Date.now()+30*60*1000,expiry*1000);
  async function unlock(session,passphrase) {
    if (!validId(session?.user?.id) || !Number.isFinite(session.expires_at) ||
        session.expires_at*1000<=Date.now() || passphrase.length<12) throw Error('Sign in and enter a workspace passphrase of at least 12 characters.');
    const id = session.user.id, saltKey = scoped(id,'salt'), sentinel = 'vault-check';
    const existing = localStorage.getItem(saltKey);
    const salt = existing?decode(existing):nacl.randomBytes(16);
    const input = await crypto.subtle.importKey('raw',encoder.encode(passphrase),'PBKDF2',false,['deriveBits']);
    const key = new Uint8Array(await crypto.subtle.deriveBits({
      name:'PBKDF2',salt,iterations:600000,hash:'SHA-256'
    },input,256));
    if (readSession()?.user?.id!==id) throw Error('The active account changed. Sign in again.');
    const store = open(id,key);
    if (existing) {
      try {
        if (store.getItem(sentinel)!=='marinecast') throw Error();
      } catch {throw Error('That passphrase could not unlock this workspace. Existing records were kept.');}
    } else {
      if (localStorage.getItem(saltKey)) throw Error('This workspace was created in another tab. Try again.');
      // Store the salt last. A failed write leaves no initialized workspace.
      store.setItem(sentinel,'marinecast');
      if (store.getItem(sentinel)!=='marinecast') throw Error('The workspace could not be saved.');
      localStorage.setItem(saltKey,encode(salt));
      if (localStorage.getItem(saltKey)!==encode(salt)) throw Error('The workspace could not be saved.');
    }
    sessionStorage.setItem(unlockKey,JSON.stringify({id,key:encode(key),until:lease(session.expires_at)}));
  }
  const isApp = Boolean(document.querySelector('meta[name="marinecast-version"]'));
  let ticket = readTicket();
  const session = readSession();
  let privateStore = null;
  if (isApp && session && valid(ticket,session)) {
    try {privateStore=open(ticket.id,decode(ticket.key));} catch {}
  }
  const guest = !isApp || (!session && !ticket);
  let locking=false;
  function lock(reason,clearAuth=false) {
    if(locking)return;
    locking=true;
    if (isApp) document.documentElement.style.display='none';
    revoke();
    const expiry=readSession()?.expires_at;
    if (clearAuth || (Number.isFinite(expiry) && expiry*1000<=Date.now())) {
      try {sessionStorage.removeItem(authKey);sessionStorage.removeItem(flowKey);} catch {}
    }
    if (isApp) location.replace(navigator.onLine?'./beta-auth.html?workspace='+encodeURIComponent(reason):'./beta-locked.html');
  }
  if (isApp && !guest && !privateStore) lock('locked');
  function current() {
    try {return Boolean(privateStore && valid(readTicket()) && readTicket()?.id===ticket?.id);} catch {return false;}
  }
  function guard() {
    if (!current()) {lock('locked');throw Error('The private workspace is locked.');}
    return privateStore;
  }
  const storage = guest ? localStorage : {
    getItem:key=>guard().getItem(key),
    setItem:(key,value)=>guard().setItem(key,value),
    removeItem:key=>guard().removeItem(key)
  };
  function change(event) {
    if (guest) return event;
    if (!current() || !event.key?.startsWith(scoped(ticket.id,''))) return {};
    const key = event.key.slice(scoped(ticket.id,'').length);
    try {return {key,newValue:privateStore.unseal(key,event.newValue)};} catch {return {};}
  }
  function renew(session) {
    if (privateStore && session?.user?.id===ticket.id && current() &&
        Number.isFinite(session.expires_at) && session.expires_at*1000>Date.now()) {
      ticket = {...ticket,until:lease(session.expires_at)};
      sessionStorage.setItem(unlockKey,JSON.stringify(ticket));
    }
  }
  if (isApp) {
    const check = () => {
      if (guest || current()) return;
      const expired = (readSession()?.expires_at??0)*1000<=Date.now();
      lock(expired?'expired':'locked',expired);
    };
    window.addEventListener('storage',event=>{
      if (event.key===signal && !guest) lock('switched',true);
      // A guest tab can stay on the anonymous workspace after another tab signs in.
    });
    if (!guest) {
      window.addEventListener('pagehide',()=>{document.documentElement.style.display='none';});
      window.addEventListener('pageshow',event=>{
        if (!event.persisted) return;
        if (current() && localStorage.getItem(signal)===initialSignal) document.documentElement.style.display='';
        else lock('locked',true);
      });
      document.addEventListener('visibilitychange',check);
      setInterval(check,1000);
    }
  }
  const initialSignal = (()=>{try{return localStorage.getItem(signal);}catch{return null;}})();
  function closeOnDevice() {
    try {localStorage.setItem(signal,crypto.randomUUID());} catch {}
    lock('signed-out',true);
  }
  return {storage,guest,current,renew,lock,change,unlock,revoke,closeOnDevice,
    canResume:id=>{try {const saved=readTicket();return saved?.id===id&&valid(saved);} catch {return false;}},
    exists:id=>validId(id)&&Boolean(localStorage.getItem(scoped(id,'salt'))),
    account:privateStore?ticket.id:null};
})();
