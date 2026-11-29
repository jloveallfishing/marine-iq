(() => {
  const sessionKey = 'marinecast-beta-session';
  const signal = 'marinecast-beta-session-change';
  let start, generation = 0, checkedAt = 0, expiration;
  function clear() {
    generation++;
    checkedAt = 0;
    clearTimeout(expiration);
    MarineRules.setManagedPhotos([]);
  }
  window.addEventListener(signal,clear);
  window.addEventListener('pagehide',clear);
  window.addEventListener('pageshow',event => {
    if (event.persisted && !document.getElementById('page-rules')?.hidden) {
      window.dispatchEvent(new Event('marinecast-rules-visible'));
    }
  });
  window.addEventListener('storage',event => {
    if (event.key !== signal) return;
    clear();
    try {
      sessionStorage.removeItem(sessionKey);
      sessionStorage.removeItem('marinecast-beta-password-flow');
    } catch {}
  });
  const script = src => new Promise((resolve,reject) => {
    const element = document.createElement('script');
    element.src = src;
    element.onload = resolve;
    element.onerror = reject;
    document.head.append(element);
  });
  window.addEventListener('marinecast-rules-visible',async () => {
    try {
      if (sessionStorage.getItem('marinecast-beta-password-flow') || !sessionStorage.getItem(sessionKey) || Date.now()-checkedAt < 45000) return;
      checkedAt = Date.now();
      const current = generation;
      start ??= window.MarineBeta ? Promise.resolve() :
        (window.supabase ? Promise.resolve() : script('./vendor/supabase/supabase.js'))
          .then(()=>window.MarineBeta ? undefined : script('./beta-client.js?v=3400'));
      await start;
      const connection = await MarineBeta.connect();
      if (!connection || current !== generation) return;
      const {client,config} = connection;
      if (!MarineBeta.checked(await client.auth.getUser()).user) return;
      const catalog = MarineBeta.checked(await client.rpc('beta_photo_catalog',{include_drafts:false}));
      const signed = catalog.length ? MarineBeta.checked(await client.storage.from('fish-photos')
        .createSignedUrls(catalog.map(photo=>photo.object_name),60)) : [];
      if (current !== generation || !MarineBeta.hasSession()) return;
      const urls = new Map(signed.filter(entry=>entry.signedUrl).map(entry=>[entry.path,entry.signedUrl]));
      const managed = [];
      for (const photo of catalog) {
        const target = urls.get(photo.object_name);
        if (!target || new URL(target).origin !== new URL(config.url).origin) continue;
        managed.push([photo.species,{url:target,setting:'out-of-water',credit:photo.photographer,
          source:photo.source_url,edits:photo.license}]);
      }
      MarineRules.setManagedPhotos(managed);
      clearTimeout(expiration);
      expiration = setTimeout(clear,59000);
    } catch {
      clear(); // Bundled identification photographs remain available.
    }
  });
})();
