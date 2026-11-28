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
    return {config, client:window.supabase.createClient(url.origin,config.publicKey,{
      auth:{storage:sessionStorage, storageKey, detectSessionInUrl:false}
    })};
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
