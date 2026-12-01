window.MarineForecastCache = (() => {
  const key = 'marinecastPublicForecastSnapshots';
  const maxAge = 48 * 3600000;
  const publicKey = /^(?:[A-Z]{3}\/\d+,\d+\/\d{4}-\d\d-\d\d|PZZ\d{3})$/;
  function entries(now) {
    try {
      const rows = JSON.parse(localStorage.getItem(key) || '[]');
      return rows.filter(row => publicKey.test(row?.id) && Number.isFinite(row.savedAt) &&
        row.savedAt <= now && now - row.savedAt <= maxAge);
    } catch { return []; }
  }
  function read(id,now=Date.now()) {
    return entries(now).find(row => row.id===id) ?? null;
  }
  function write(id,data,now=Date.now()) {
    if(!publicKey.test(id))return;
    try {
      localStorage.setItem(key,JSON.stringify([{id,data,savedAt:now},...entries(now).filter(row=>row.id!==id)].slice(0,12)));
    } catch { /* Forecast caching is optional; record storage remains independent. */ }
  }
  return Object.freeze({read,write});
})();
