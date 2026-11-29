window.MarineBeta = (() => {
  const storageKey = 'marinecast-beta-session';
  const signal = 'marinecast-beta-session-change';
  let connection;
  const checked = result => {
    if (result.error) throw new Error(result.error.message || 'The account service could not complete this request.');
    return result.data;
  };
  const callback = new URL('./beta-auth.html', document.baseURI).href;
  async function configure() {
    const response = await fetch('./beta-config.json', {cache:'no-store'});
    if (!response.ok) return null;
    const config = await response.json();
    if (!config.url || !config.publicKey?.startsWith('sb_publishable_') || !window.supabase) return null;
    const url = new URL(config.url);
    const loopback = ['localhost','127.0.0.1'].includes(url.hostname);
    if (url.protocol !== 'https:' && !(loopback && url.protocol === 'http:')) return null;
    const client=window.supabase.createClient(url.origin,config.publicKey,{
      auth:{storage:sessionStorage,storageKey:config.trustedAccessEnabled&&
        localStorage.getItem('marinecast-trusted-browser')==='active'?storageKey+'-fallback':storageKey,
        autoRefreshToken:!config.trustedAccessEnabled,detectSessionInUrl:false}
    });
    if(!config.trustedAccessEnabled)return {config,client};
    let state, trustedClient, pending;
    const marker='marinecast-trusted-browser';
    const accountPage=document.documentElement.dataset.betaPage;
    async function request(action,body={}) {
      const response=await fetch('/api/marinecast-account/'+action,{
        method:'POST',credentials:'same-origin',cache:'no-store',
        headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
      });
      const result=await response.json();
      if(!response.ok) {
        const error=Error(result.error||'The trusted browser service is unavailable.');
        error.status=response.status;
        throw error;
      }
      return result;
    }
    function accept(result) {
      state=result;
      localStorage.setItem(marker,'active');
      sessionStorage.setItem(storageKey,JSON.stringify(result.session));
      return {data:{session:result.session},error:null};
    }
    function forget() {
      state=null;
      sessionStorage.removeItem(storageKey);
      localStorage.removeItem(marker);
      MarineWorkspace.clearOfflineLease();
    }
    async function load() {
      try {
        return accept(await request('session'));
      } catch(error) {
        if(error.status===401||error.status===403)forget();
        return {data:{session:null},error};
      }
    }
    const trusted={
      request,
      remembered:()=>localStorage.getItem(marker)==='active',
      device:()=>state?.device,
      login:async(email,password,label)=>{
        const result=await request('login',{email,password,label});
        accept(result);
        return result.session;
      },
      logout:async()=>{
        try {await request('logout');forget();}
        catch(error){
          forget();
          localStorage.setItem(marker,'signed-out');
          throw error;
        }
      },
      prepare:async()=>MarineWorkspace.saveOfflineLease(await request('lease'),state?.device)
    };
    if(accountPage==='owner')return {config,client};
    if(localStorage.getItem(marker)==='signed-out'&&navigator.onLine) await trusted.logout();
    if(!trusted.remembered())return {config,client,trusted};
    trustedClient=window.supabase.createClient(url.origin,config.publicKey,{
      accessToken:async()=>{
        if(!state||state.session.expires_at*1000<=Date.now()+90000) {
          const result=await resume();
          if(result.error)throw result.error;
        }
        return state?.session.access_token||null;
      }
    });
    async function resume() {
      if(!pending)pending=load().finally(()=>{pending=null;});
      return pending;
    }
    // A restored customer session has no browser refresh token and no owner auth methods.
    const verifiedAuth={
      getSession:resume,
      async getUser(){
        const {data,error}=await resume();
        return {data:{user:data?.session?.user||null},error};
      },
      signOut:async()=>{
        try {await trusted.logout();return {error:null};}
        catch(error){return {error};}
      }
    };
    return {config,trusted,baseClient:client,baseAuth:client.auth,client:{
      auth:verifiedAuth,
      rpc:trustedClient.rpc.bind(trustedClient),
      from:trustedClient.from.bind(trustedClient),
      storage:trustedClient.storage
    }};
  }
  const connect = () => connection ??= configure().then(value=>{
    if(!value)connection=null;
    return value;
  },error=>{connection=null;throw error;});
  const hasSession = () => {
    try { return Boolean(sessionStorage.getItem(storageKey)); } catch { return false; }
  };
  function broadcast() {
    try { localStorage.setItem(signal, crypto.randomUUID()); } catch {}
    window.dispatchEvent(new Event(signal));
  }
  function onSwitch(callback) {
    window.addEventListener(signal,callback);
    window.addEventListener('storage',event => { if (event.key === signal) callback(); });
  }
  return {connect, checked, callback, hasSession, onSwitch, broadcast, storageKey, signal};
})();
