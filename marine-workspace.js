window.MarineWorkspace = (() => {
  const authKey = 'marinecast-beta-session';
  const flowKey = 'marinecast-beta-password-flow';
  const signal = 'marinecast-beta-session-change';
  const unlockKey = 'marinecast-private-unlock';
  const base = 'marinecast-private:';
  const trustedMarker = 'marinecast-trusted-browser';
  const offlineKey = 'marinecast-offline-lease';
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
    if(!validId(ticket?.id)||!Number.isFinite(ticket.until)||Date.now()>=ticket.until||
      !ticket.key||sessionStorage.getItem(flowKey))return false;
    if(session&&session.user?.id!==ticket.id)return false;
    if(ticket.offline && localStorage.getItem(trustedMarker)==='active'){
      return Date.now()>=ticket.earliest && readOfflineLease()?.token===ticket.offline;
    }
    return ticket.id===session?.user?.id &&
      Number.isFinite(session.expires_at)&&Date.now()<session.expires_at*1000;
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
    if(readWraps(id)?.legacy===false)throw Error('Use your account password or saved recovery code to unlock this workspace.');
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
  const wrapperName='workspace-key-v2';
  const marker='vault-check';
  let kdfScript;
  async function passwordKey(password, salt) {
    if(typeof password!=='string'||password.length<12||password.length>128) {
      throw Error('Use a MarineCast account password of at least 12 characters.');
    }
    kdfScript ??= new Promise((resolve,reject)=>{
      const script=document.createElement('script');
      script.src='./vendor/scrypt/scrypt.js';
      script.onload=resolve;
      script.onerror=()=>{script.remove();reject(Error('Password unlock could not load. Reconnect and retry.'));};
      document.head.append(script);
    }).catch(error=>{kdfScript=null;throw error;});
    await kdfScript;
    const pass=encoder.encode(password);
    let bytes;
    try {
      bytes=await window.scrypt.scrypt(pass,salt,65536,8,2,32);
      return await crypto.subtle.importKey('raw',bytes,'AES-GCM',false,['encrypt','decrypt']);
    } finally {pass.fill(0);bytes?.fill(0);}
  }
  function readWraps(id) {
    if(!validId(id)) throw Error('The account is unavailable.');
    const raw=localStorage.getItem(scoped(id,wrapperName));
    if(raw===null)return null;
    const item=JSON.parse(raw);
    if(item.version!==2||!item.password) throw Error('The saved unlock record is unavailable. Existing records were kept.');
    return item;
  }
  function checkAccount(id,expectedSignal) {
    const session=readSession();
    if(session?.user?.id!==id || !(session.expires_at*1000>Date.now()) ||
      localStorage.getItem(signal)!==expectedSignal || sessionStorage.getItem(flowKey)) {
      throw Error('The account session changed. Sign in again.');
    }
    return session;
  }
  function installTicket(id,key,expectedSignal) {
    const session=checkAccount(id,expectedSignal);
    sessionStorage.setItem(unlockKey,JSON.stringify({id,key:encode(key),until:lease(session.expires_at)}));
  }
  function metadata(id,kind) {
    return encoder.encode(JSON.stringify(['MarineCast',2,location.origin,id,kind]));
  }
  async function wrap(id,kind,wrappingKey,key) {
    const iv=nacl.randomBytes(12);
    const encrypted=await crypto.subtle.encrypt({
      name:'AES-GCM',iv,additionalData:metadata(id,kind)
    },wrappingKey,key);
    return {iv:encode(iv),data:encode(new Uint8Array(encrypted))};
  }
  async function unwrap(id,kind,wrappingKey,value) {
    try {
      const plain=await crypto.subtle.decrypt({
        name:'AES-GCM',iv:decode(value.iv),additionalData:metadata(id,kind)
      },wrappingKey,decode(value.data));
      const key=new Uint8Array(plain);
      if(key.length!==32)throw Error();
      return key;
    } catch {throw Error('This unlock method could not open the workspace. Existing records were kept.');}
  }
  function persistWraps(id,value,expected,expectedSignal) {
    checkAccount(id,expectedSignal);
    const name=scoped(id,wrapperName);
    if(localStorage.getItem(name)!==expected)throw Error('The workspace changed in another tab. Open Account again.');
    const raw=JSON.stringify(value);
    localStorage.setItem(name,raw);
    if(localStorage.getItem(name)!==raw)throw Error('The workspace unlock method could not be saved.');
  }
  function initialized(id,key) {
    try {return open(id,key).getItem(marker)==='marinecast';} catch {return false;}
  }
  function finishNew(id,key) {
    if(initialized(id,key)) return;
    const prefix=scoped(id,'');
    const allowed=new Set([scoped(id,wrapperName)]);
    if(Object.keys(localStorage).some(name=>name.startsWith(prefix)&&!allowed.has(name))) {
      throw Error('An existing workspace was found. Its records were kept. Restore access before trying again.');
    }
    open(id,key).setItem(marker,'marinecast');
    if(!initialized(id,key))throw Error('The workspace could not be saved.');
  }
  function blockOlderWorkspaceCreation(id) {
    // An older shell sees an existing vault and fails closed rather than replacing its sentinel.
    const name=scoped(id,'salt');
    if(localStorage.getItem(name)===null){
      const placeholder=encode(nacl.randomBytes(16));
      localStorage.setItem(name,placeholder);
      if(localStorage.getItem(name)!==placeholder)throw Error('The workspace protection marker could not be saved.');
    }
  }
  async function savePassword(id,key,password,base,expected,expectedSignal) {
    const salt=nacl.randomBytes(16);
    const wrappingKey=await passwordKey(password,salt);
    const passwordWrap={salt:encode(salt),...await wrap(id,'password',wrappingKey,key)};
    const verify=await unwrap(id,'password',wrappingKey,passwordWrap);
    try {if(!nacl.verify(key,verify))throw Error('The unlock method could not be verified.');}
    finally {verify.fill(0);}
    persistWraps(id,{...base,version:2,password:passwordWrap},expected,expectedSignal);
  }
  function serialized(id,action) {
    if(!validId(id))throw Error('The account is unavailable.');
    return navigator.locks?navigator.locks.request(scoped(id,'unlock'),action):action();
  }
  async function unlockWithPassword(id,password) {
    const expectedSignal=localStorage.getItem(signal);
    return serialized(id,async ()=>{
      checkAccount(id,expectedSignal);
      const value=readWraps(id);
      const hasLegacy=Boolean(localStorage.getItem(scoped(id,'salt')));
      if(!value&&hasLegacy)throw Error('Unlock your existing workspace before enabling account-password access.');
      let key;
      try {
        if(value) {
          const wrappingKey=await passwordKey(password,decode(value.password.salt));
          try {key=await unwrap(id,'password',wrappingKey,value.password);}
          catch {
            throw Error('This password cannot open the saved workspace. Use its recovery code or original passphrase, if available. Existing records were kept.');
          }
        } else {
          if(Object.keys(localStorage).some(name=>name.startsWith(scoped(id,'')))) {
            throw Error('Existing workspace records were found and have been kept.');
          }
          key=nacl.randomBytes(32);
          await savePassword(id,key,password,{legacy:false},null,expectedSignal);
        }
        checkAccount(id,expectedSignal);
        if(value?.legacy===false||!hasLegacy){
          finishNew(id,key);
          blockOlderWorkspaceCreation(id);
        }
        if(!initialized(id,key))throw Error('The existing workspace could not be verified. Its records were kept.');
        installTicket(id,key,expectedSignal);
      } finally {key?.fill(0);}
    });
  }
  async function reconnectPassword(id,password) {
    const expectedSignal=localStorage.getItem(signal);
    return serialized(id,async ()=>{
      const session=checkAccount(id,expectedSignal);
      const saved=readTicket();
      if(!valid(saved,session)||saved.id!==id)throw Error('Unlock the existing workspace first.');
      const expected=localStorage.getItem(scoped(id,wrapperName));
      const existing=readWraps(id);
      if(!existing && !localStorage.getItem(scoped(id,'salt')))throw Error('No saved workspace was found.');
      const key=decode(saved.key);
      try {
        if(!initialized(id,key))throw Error('The workspace could not be verified.');
        await savePassword(id,key,password,existing??{legacy:true},expected,expectedSignal);
      } finally {key.fill(0);}
    });
  }
  const canUseDevice=()=>Boolean(window.PublicKeyCredential&&navigator.credentials?.create&&navigator.credentials?.get);
  async function prfKey(credential) {
    const output=credential?.getClientExtensionResults()?.prf?.results?.first;
    if(!output||output.byteLength!==32)throw Error('This device did not provide a compatible unlock key. Use your account password.');
    const input=await crypto.subtle.importKey('raw',output,'HKDF',false,['deriveKey']);
    return crypto.subtle.deriveKey({
      name:'HKDF',hash:'SHA-256',salt:new Uint8Array(32),info:encoder.encode('MarineCast workspace PRF v2')
    },input,{name:'AES-GCM',length:256},false,['encrypt','decrypt']);
  }
  async function deviceKey(credentialId,salt) {
    const credential=await navigator.credentials.get({publicKey:{
      challenge:nacl.randomBytes(32),allowCredentials:[{type:'public-key',id:decode(credentialId)}],
      userVerification:'required',timeout:60000,extensions:{prf:{eval:{first:salt}}}
    }});
    if(!credential?.rawId||encode(new Uint8Array(credential.rawId))!==credentialId)throw Error('A different device credential was returned.');
    return prfKey(credential);
  }
  async function enableDevice(id,verifyOnline) {
    const expectedSignal=localStorage.getItem(signal);
    const session=checkAccount(id,expectedSignal);
    const saved=readTicket(), value=readWraps(id);
    if(!valid(saved,session)||saved.id!==id||!value||!canUseDevice())throw Error('Unlock the workspace before enabling device access.');
    const expected=localStorage.getItem(scoped(id,wrapperName));
    const salt=nacl.randomBytes(32);
    // Invoke the browser prompt directly from a button gesture, before awaiting network work.
    const credential=await navigator.credentials.create({publicKey:{
      challenge:nacl.randomBytes(32),
      rp:{name:'MarineCast'},
      user:{id:encoder.encode(id),name:session.user.email||id,displayName:'MarineCast workspace'},
      pubKeyCredParams:[{type:'public-key',alg:-7},{type:'public-key',alg:-257}],
      authenticatorSelection:{userVerification:'required',residentKey:'preferred'},
      timeout:60000,extensions:{prf:{eval:{first:salt}}}
    }});
    if(!credential?.rawId)throw Error('Device enrollment was canceled.');
    const credentialId=encode(new Uint8Array(credential.rawId));
    const wrappingKey=await deviceKey(credentialId,salt);
    await verifyOnline();
    const key=decode(saved.key);
    try {
      if(!initialized(id,key))throw Error('The workspace could not be verified.');
      const device={credentialId,salt:encode(salt),...await wrap(id,'device',wrappingKey,key)};
      const verify=await unwrap(id,'device',wrappingKey,device);
      try {if(!initialized(id,verify))throw Error('Device unlock could not be verified.');}
      finally {verify.fill(0);}
      persistWraps(id,{...value,device},expected,expectedSignal);
    } finally {key.fill(0);}
  }
  async function unlockWithDevice(id,verifyOnline) {
    const expectedSignal=localStorage.getItem(signal);
    checkAccount(id,expectedSignal);
    const entry=readWraps(id)?.device;
    if(!entry||!canUseDevice())throw Error('Device unlock is unavailable. Use your account password.');
    const key=await unwrap(id,'device',await deviceKey(entry.credentialId,decode(entry.salt)),entry);
    try {
      await verifyOnline();
      if(!initialized(id,key))throw Error('The workspace could not be verified.');
      installTicket(id,key,expectedSignal);
    } finally {key.fill(0);}
  }
  async function recoveryKey(code) {
    let bytes;
    try {
      bytes=decode(code.trim());
      if(bytes.length!==32)throw Error();
      return await crypto.subtle.importKey('raw',bytes,'AES-GCM',false,['encrypt','decrypt']);
    } catch {throw Error('Enter the full recovery code.');}
    finally {bytes?.fill(0);}
  }
  async function createRecoveryCode(id) {
    const expectedSignal=localStorage.getItem(signal);
    return serialized(id,async ()=>{
      const session=checkAccount(id,expectedSignal);
      const saved=readTicket(), value=readWraps(id);
      if(!valid(saved,session)||saved.id!==id||!value)throw Error('Unlock the workspace first.');
      const expected=localStorage.getItem(scoped(id,wrapperName));
      const random=nacl.randomBytes(32), key=decode(saved.key);
      try {
        const code=encode(random);
        const cipher=await recoveryKey(code);
        const recovery=await wrap(id,'recovery',cipher,key);
        const verify=await unwrap(id,'recovery',cipher,recovery);
        try {if(!initialized(id,verify))throw Error('Recovery could not be verified.');}
        finally {verify.fill(0);}
        persistWraps(id,{...value,recovery},expected,expectedSignal);
        return code;
      } finally {random.fill(0);key.fill(0);}
    });
  }
  async function recoverPassword(id,code,newPassword) {
    const expectedSignal=localStorage.getItem(signal);
    return serialized(id,async ()=>{
      checkAccount(id,expectedSignal);
      const value=readWraps(id);
      if(!value?.recovery)throw Error('No recovery code was enrolled on this browser.');
      const expected=localStorage.getItem(scoped(id,wrapperName));
      const wrappingKey=await recoveryKey(code);
      let key;
      try {key=await unwrap(id,'recovery',wrappingKey,value.recovery);}
      catch {throw Error('That recovery code could not open this workspace. Use the code saved from this browser.');}
      try {
        if(!initialized(id,key))throw Error('Recovery could not verify the saved workspace.');
        await savePassword(id,key,newPassword,value,expected,expectedSignal);
        installTicket(id,key,expectedSignal);
      } finally {key.fill(0);}
    });
  }
  function readOfflineLease() {
    try {return JSON.parse(localStorage.getItem(offlineKey));} catch {return null;}
  }
  const fromURL = value=>decode(value.replace(/-/g,'+').replace(/_/g,'/'));
  async function verifyOfflineLease(value) {
    try {
      if(!value || typeof value.token!=='string'||value.token.length>2048)throw Error();
      const parts=value.token.split('.');
      if(parts.length!==2)throw Error();
      const key=await crypto.subtle.importKey('jwk',value.key,{name:'ECDSA',namedCurve:'P-256'},false,['verify']);
      if(!await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},key,fromURL(parts[1]),encoder.encode(parts[0]))) throw Error();
      const data=JSON.parse(decoder.decode(fromURL(parts[0])));
      const now=Date.now();
      if(data.v!==1||data.aud!==location.origin||!validId(data.sub)||!validId(data.device)||
        !Number.isSafeInteger(data.iat)||!Number.isSafeInteger(data.exp)||
        data.exp<=data.iat||data.exp-data.iat>86400||now<data.iat*1000||now>=data.exp*1000||
        now<(value.lastSeen||0)-60000)throw Error();
      return data;
    } catch {throw Error('Offline access expired or could not be verified. Reconnect to sign in.');}
  }
  async function saveOfflineLease(value,device) {
    const scope=localStorage.getItem(signal);
    const data=await verifyOfflineLease(value);
    checkAccount(data.sub,scope);
    if(!device||device!==data.device||localStorage.getItem(trustedMarker)!=='active')throw Error('The trusted browser changed.');
    const raw=JSON.stringify({...value,lastSeen:Date.now()});
    localStorage.setItem(offlineKey,raw);
    if(localStorage.getItem(offlineKey)!==raw)throw Error('Offline access could not be saved.');
    const saved=readTicket();
    if(saved?.id===data.sub&&saved.key)installOfflineTicket(saved.id,decode(saved.key),value,data);
    return data.exp*1000;
  }
  function clearOfflineLease() {
    localStorage.removeItem(offlineKey);
    if(readTicket()?.offline)revoke();
  }
  function installOfflineTicket(id,key,value,data) {
    try {
      sessionStorage.setItem(unlockKey,JSON.stringify({
        id,key:encode(key),until:data.exp*1000,earliest:data.iat*1000,offline:value.token
      }));
    } finally {key.fill(0);}
  }
  async function unlockOffline(password) {
    if(localStorage.getItem(trustedMarker)!=='active')throw Error('Prepare this browser online before going offline.');
    const value=readOfflineLease();
    const data=await verifyOfflineLease(value);
    const existing=readSession();
    if(existing&&existing.user?.id!==data.sub)throw Error('The account changed. Reconnect to sign in.');
    const wrap=readWraps(data.sub);
    if(!wrap)throw Error('No encrypted workspace is available in this browser.');
    const key=password
      ? await unwrap(data.sub,'password',await passwordKey(password,decode(wrap.password.salt)),wrap.password)
      : wrap.device ? await unwrap(data.sub,'device',await deviceKey(wrap.device.credentialId,decode(wrap.device.salt)),wrap.device) : null;
    if(!key)throw Error('Use your account password to unlock offline.');
    try {
      const current=await verifyOfflineLease(value);
      if(!initialized(data.sub,key)||readOfflineLease()?.token!==value.token||
        localStorage.getItem(trustedMarker)!=='active'||current.sub!==data.sub) {
        throw Error('The offline workspace changed. Reconnect before opening it.');
      }
      localStorage.setItem(offlineKey,JSON.stringify({...value,lastSeen:Date.now()}));
      installOfflineTicket(data.sub,key,value,data);
    } finally {key.fill(0);}
  }
  const isApp = Boolean(document.querySelector('meta[name="marinecast-version"]'));
  let ticket = readTicket();
  const session = readSession();
  let privateStore = null;
  if (isApp && valid(ticket,session)) {
    try {privateStore=open(ticket.id,decode(ticket.key));} catch {}
  }
  let trustedBrowser=false;
  try {trustedBrowser=localStorage.getItem(trustedMarker)==='active';} catch {}
  const publicSafety=isApp&&new URLSearchParams(location.search).get('public-safety')==='1';
  if(publicSafety)privateStore=null;
  const guest = !isApp || publicSafety || (!session && !ticket && !trustedBrowser);
  let locking=false;
  function lock(reason,clearAuth=false) {
    if(locking)return;
    locking=true;
    if (isApp) document.documentElement.style.display='none';
    revoke();
    const expiry=readSession()?.expires_at;
    if(clearAuth&&['suspended','signed-out'].includes(reason))clearOfflineLease();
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
      const saved=readTicket();
      if(saved.offline)return;
      ticket = {...saved,until:lease(session.expires_at)};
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
    try {
      if(localStorage.getItem(trustedMarker)==='active'){
        localStorage.setItem(trustedMarker,'signed-out');
        if(navigator.onLine)void fetch('/api/marinecast-account/logout',{
          method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}',keepalive:true
        }).catch(()=>{});
      }
      clearOfflineLease();
      localStorage.setItem(signal,crypto.randomUUID());
    } catch {}
    lock('signed-out',true);
  }
  return {storage,guest,current,renew,lock,change,unlock,revoke,closeOnDevice,
    unlockWithPassword,reconnectPassword,canUseDevice,enableDevice,unlockWithDevice,createRecoveryCode,recoverPassword,
    saveOfflineLease,clearOfflineLease,unlockOffline,
    offlineDeviceAvailable:()=>{
      try {const lease=readOfflineLease();
        const claims=JSON.parse(decoder.decode(fromURL(lease.token.split('.')[0])));
        return Boolean(readWraps(claims.sub)?.device&&canUseDevice());
      } catch{return false;}
    },
    offlineUntil:()=>readTicket()?.offline?readTicket().until:null,
    hasRecovery:id=>Boolean(readWraps(id)?.recovery),
    usesPassword:id=>Boolean(readWraps(id)),
    hasLegacy:id=>{const wrap=readWraps(id);return wrap?wrap.legacy!==false:Boolean(localStorage.getItem(scoped(id,'salt')));},
    hasDevice:id=>Boolean(readWraps(id)?.device),
    canResume:id=>{try {const saved=readTicket();return saved?.id===id&&valid(saved);} catch {return false;}},
    exists:id=>validId(id)&&Boolean(localStorage.getItem(scoped(id,'salt'))),
    account:privateStore?ticket.id:null};
})();
