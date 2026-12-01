window.MarineData = (() => {
  const store = MarineWorkspace.storage;
  const keys = {
    locations:'marinecastCustomSpots', locationFavorites:'marineIQfavorites',
    speciesFavorites:'marinecastFavoriteSpecies', log:'marinecastFishingLog',
    draft:'marinecastCatchTrip', last:'marinecastLastSpot', recent:'marinecastRecentPlaces'
  };
  const journalKey = 'marinecastDataRestoreJournal';
  const syncKey = 'sync-state';
  const text = (v,max=1000) => typeof v==='string' && v.length<=max;
  const id = v => typeof v==='string' && /^[a-zA-Z0-9][a-zA-Z0-9:_.-]{0,127}$/.test(v);
  const date = v => typeof v==='string' && /^\d{4}-\d{2}-\d{2}$/.test(v) &&
    Number.isFinite(Date.parse(v)) && new Date(v).toISOString().startsWith(v);
  const coords = (lat,lon) => Number.isFinite(lat)&&Math.abs(lat)<=90&&Number.isFinite(lon)&&Math.abs(lon)<=180;
  const locationArray = v => Array.isArray(v)&&text(v[0],1000)&&coords(v[1],v[2]);
  const obj = v => v!==null&&typeof v==='object'&&!Array.isArray(v);
  const count = v => Number.isSafeInteger(v)&&v>=0;
  const regions = ['','bay','delta','inland','north','mendocino','sf','central','south'];
  const preferenceChecks = {
    marinecastAppearance: v => ['dark','light'].includes(v),
    marinecastRulesRegion: v => regions.includes(v),
    marinecastHeatOpacity: v => typeof v==='string' && /^(?:[0-9]{1,2}|100)$/.test(v),
    marinecastWindFlow: toggle,
    marinecastCurrentFlow: toggle,
    marinecastWindLabels: toggle,
    marinecastWindHeat: v => {
      try {
        const map=JSON.parse(v);
        return obj(map) && Object.entries(map).every(([k,value])=>['Wind','Wind heatmap'].includes(k)&&typeof value==='boolean');
      } catch { return false; }
    }
  };
  const dashboardKey = 'marinecastHomeDashboard';
  const dashboardLayouts = ['Bay','Delta','Ocean'];
  function validDashboard(value) {
    return obj(value) && Object.keys(value).every(key=>['layout','layouts','zones'].includes(key)) &&
      dashboardLayouts.includes(value.layout) && obj(value.layouts) &&
      Object.entries(value.layouts).every(([layout,config])=>dashboardLayouts.includes(layout) && obj(config) &&
        Object.entries(config).every(([key,flag])=>['waterFirst','tides','currents'].includes(key) && typeof flag==='boolean')) &&
      Array.isArray(value.zones) && value.zones.length<=29 &&
      new Set(value.zones).size===value.zones.length && value.zones.every(zone=>typeof zone==='string'&&/^PZZ\d{3}$/.test(zone));
  }
  const personalKeys = [...Object.values(keys),...Object.keys(preferenceChecks),dashboardKey];
  function toggle(v) { return v==='true'||v==='false'; }
  const pending=new Map(), remembered=new Map(), unreadable=new Set();
  let recoveryPending=false;
  function readSaved(key) {
    try {
      const value=store.getItem(key);
      remembered.set(key,value);
      unreadable.delete(key);
      return value;
    } catch {
      unreadable.add(key);
      return remembered.get(key)??null;
    }
  }
  function getValue(key) {
    return pending.has(key)?pending.get(key).value:readSaved(key);
  }
  function read(key,fallback,get=getValue) {
    const raw=get(key);
    return raw===null?fallback:JSON.parse(raw);
  }
  function verifiedWrite(key,value) {
    if(value===null)store.removeItem(key);
    else store.setItem(key,value);
    if(store.getItem(key)!==value)throw Error('Storage write could not be verified.');
  }
  function warning() {
    const banner=document.getElementById('storage-warning');
    if(!banner)return;
    banner.hidden=!pending.size&&!recoveryPending;
    const conflicts=[...pending.values()].some(item=>item.conflict);
    document.getElementById('storage-warning-message').textContent=recoveryPending
      ? 'Storage recovery is pending. Retry before closing this tab.'
      : conflicts?'Saved data changed in another tab. Export both copies before closing this tab.'
      : 'Changes could not be saved. They are in this tab only. Retry or export a recovery backup before closing.';
    document.getElementById('storage-export-saved').hidden=!conflicts;
  }
  function write(key,value) {
    const item=pending.get(key)||{previous:remembered.get(key)};
    item.value=value;
    try {
      if(recoveryPending||store.getItem(journalKey))throw Error('Recovery pending.');
      const current=store.getItem(key);
      if(!pending.has(key))item.previous=current;
      item.conflict=current!==value&&current!==item.previous&&
        !(item.previous===undefined&&current===null);
      if(item.conflict)throw Error('Storage changed in another tab.');
      if(current!==value){
        verifiedWrite(key,value);
        if(!MarineWorkspace.guest)window.dispatchEvent(new Event('marinecast-private-write'));
      }
      remembered.set(key,value);
      unreadable.delete(key);
      pending.delete(key);
      warning();
      return true;
    } catch {
      pending.set(key,item);
      warning();
      if(!MarineWorkspace.guest && MarineWorkspace.current())window.dispatchEvent(new Event('marinecast-private-write'));
      return false;
    }
  }
  const pointKey = (lat,lon) => lat+','+lon;
  const arrayKey = row => pointKey(row[1],row[2]);
  const presetId = row => 'preset:'+arrayKey(row);
  function identifySpot(row) {
    if (!id(row[4])) row[4]=crypto.randomUUID();
    return row;
  }
  function identifyLog(row) {
    if (!id(row.id)) row.id=id(row.tripId)?row.tripId:crypto.randomUUID();
    return row;
  }
  function identifyLegacyLogs(rows) {
    const used=new Set(rows.map(row=>row.id).filter(id));
    for(const row of rows) {
      if(id(row.id))continue;
      if(id(row.tripId)){identifyLog(row);continue;}
      let hash=0xcbf29ce484222325n;
      for(const char of JSON.stringify(canonical(row))) {
        hash=BigInt.asUintN(64,(hash^BigInt(char.codePointAt(0)))*0x100000001b3n);
      }
      const prefix='legacy-'+hash.toString(16);
      let occurrence=1;
      while(used.has(prefix+'-'+occurrence))occurrence++;
      row.id=prefix+'-'+occurrence;
      used.add(row.id);
    }
    return rows;
  }
  function validate(value,condition,message) {
    if (!condition(value)) throw Error(message);
    return value;
  }
  const catchesValid = v => Array.isArray(v)&&v.every(c=>obj(c)&&id(c.id)&&text(c.name,300)&&count(c.retained)&&count(c.released)&&
    (c.groundfish===undefined||text(c.groundfish,300))&&(c.prohibited===undefined||typeof c.prohibited==='boolean')&&
    (c.group===undefined||text(c.group,100))) && new Set(v.map(c=>c.id)).size===v.length;
  const logValid = row => obj(row)&&date(row.date)&&text(row.location,1000)&&text(row.species,10000)&&count(row.count)&&
    (row.id===undefined||id(row.id))&&(row.tripId===undefined||id(row.tripId))&&
    (row.catches===undefined||(id(row.tripId)&&catchesValid(row.catches)&&
      row.count===row.catches.reduce((total,c)=>total+c.retained+c.released,0)))&&['bait','notes','catchTime'].every(k=>row[k]===undefined||text(row[k],10000));
  const draftValid = v => v===null||(obj(v)&&v.version===1&&id(v.id)&&['active','complete'].includes(v.state)&&
    date(v.date)&&obj(v.location)&&text(v.location.name,1000)&&coords(v.location.latitude,v.location.longitude)&&
    (v.location.suggested===undefined||regions.includes(v.location.suggested))&&regions.includes(v.region)&&
    ['','shore','boat','dive'].includes(v.method)&&catchesValid(v.catches));

  function statistics(entries) {
    const species = new Map(), trips = new Set();
    let fish=0;
    for (const row of entries) {
      fish+=row.count;
      trips.add(row.date+'|'+row.location);
      for (const c of row.catches||[{name:row.species,retained:row.count,released:0}]) {
        const name=c.name.trim().toLowerCase();
        species.set(name,(species.get(name)||0)+c.retained+c.released);
      }
    }
    return {loggedEntries:entries.length,fishRecorded:fish,distinctDateAreas:trips.size,
      topSpecies:[...species].sort((a,b)=>b[1]-a[1])[0]?.[0]??null};
  }

  // A journal is written before any changes. Recovery also runs before the app reads its state.
  function recover() {
    const raw=store.getItem(journalKey);
    if (!raw) return;
    const previous=JSON.parse(raw);
    const changed=[...personalKeys,...(MarineWorkspace.guest?[]:[syncKey])].filter(key=>Object.hasOwn(previous,key)&&store.getItem(key)!==previous[key]);
    // Clear only partial writes to make quota available before restoring earlier values.
    for(const key of changed)verifiedWrite(key,null);
    for(const key of changed)if(previous[key]!==null)verifiedWrite(key,previous[key]);
    verifiedWrite(journalKey,null);
    recoveryPending=false;
  }

  function commit(patch) {
    if(store.getItem(journalKey))throw Error('Recovery pending.');
    const previous={};
    for (const [key,value] of Object.entries(patch)) {
      const raw=store.getItem(key);
      if (raw===value) delete patch[key];
      else previous[key]=raw;
    }
    if (!Object.keys(patch).length) return;
    try {
      verifiedWrite(journalKey,JSON.stringify(previous));
      for(const [key,value] of Object.entries(patch))verifiedWrite(key,value);
      verifiedWrite(journalKey,null);
    } catch (error) {
      try {recover();} catch {recoveryPending=true;warning();}
      throw error;
    }
  }

  function exportData(presets,release,get=getValue) {
    const spots=read(keys.locations,[],get).map(identifySpot);
    const entries=identifyLegacyLogs(read(keys.log,[],get));
    const dashboard=read(dashboardKey,null,get);
    return {
      ...(validDashboard(dashboard)?{dashboard}:{}),
      format:'marinecast-backup',version:2,release,exportedAt:new Date().toISOString(),
      locations:spots.map(([name,latitude,longitude,,id])=>({id,name,latitude,longitude})),
      favorites:{
        locations:read(keys.locationFavorites,[],get).map(i=>i<presets.length?presetId(presets[i]):spots[i-presets.length]?.[4]).filter(Boolean),
        species:read(keys.speciesFavorites,[],get)
      },
      entries,statistics:statistics(entries),activeTrip:read(keys.draft,null,get),
      lastLocation:read(keys.last,null,get),recentPlaces:read(keys.recent,[],get),
      preferences:Object.fromEntries(Object.keys(preferenceChecks).map(key=>[key,get(key)])
        .filter(([key,value])=>value!==null&&preferenceChecks[key](value)))
    };
  }

  function parse(data,presets) {
    const invalidLog='Invalid fishing log.';
    if(Array.isArray(data)) return {entries:validate(data,v=>v.every(logValid),invalidLog)};
    if(!obj(data)) throw Error('Invalid backup file.');
    const entries=validate(data.entries,v=>Array.isArray(v)&&v.every(logValid),invalidLog);
    if(data.version===1) {
      const spots=validate(data.custom,v=>Array.isArray(v)&&v.every(locationArray),'Invalid saved locations.');
      const favorites=validate(data.fav,v=>Array.isArray(v)&&v.every(i=>count(i)&&i<presets.length+spots.length),'Invalid favorite locations.');
      const locations=spots.map(row=>identifySpot([row[0],row[1],row[2],'']));
      return {entries,locations,favoriteLocations:favorites.map(i=>i<presets.length?presetId(presets[i]):locations[i-presets.length][4])};
    }
    if(data.format!=='marinecast-backup'||data.version!==2) throw Error('Unsupported backup version.');
    const locations=validate(data.locations,v=>Array.isArray(v)&&v.every(row=>obj(row)&&id(row.id)&&
      text(row.name,1000)&&coords(row.latitude,row.longitude))&&new Set(v.map(row=>row.id)).size===v.length,'Invalid saved locations.')
      .map(row=>[row.name,row.latitude,row.longitude,'',row.id]);
    const validLocationIds=new Set([...presets.map(presetId),...locations.map(row=>row[4])]);
    const favorites=validate(data.favorites,v=>obj(v)&&Array.isArray(v.locations)&&v.locations.every(key=>validLocationIds.has(key))&&
      Array.isArray(v.species)&&v.species.every(id),'Invalid favorites.');
    const preferences=validate(data.preferences,v=>obj(v)&&Object.entries(v).every(([key,value])=>Object.hasOwn(preferenceChecks,key)&&
      typeof value==='string'&&preferenceChecks[key](value)),'Invalid preferences.');
    if(data.dashboard!==undefined)validate(data.dashboard,validDashboard,'Invalid dashboard settings.');
    return {entries,locations,favoriteLocations:favorites.locations,speciesFavorites:favorites.species,preferences,dashboard:data.dashboard,
      activeTrip:validate(data.activeTrip,draftValid,'Invalid active trip.'),
      lastLocation:validate(data.lastLocation,v=>v===null||locationArray(v),'Invalid selected location.'),
      recentPlaces:validate(data.recentPlaces,v=>Array.isArray(v)&&v.every(locationArray),'Invalid recent places.')};
  }

  function canonical(value) {
    if (Array.isArray(value)) return value.map(canonical);
    if (obj(value)) return Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonical(value[key])]));
    return value;
  }
  function merge(data,presets,{applyPreferences=false,replaceDraft=false,readKey=getValue}={}) {
    const fromWorkspace=(key,fallback)=>read(key,fallback,readKey);
    const patch = {}, preview={logs:0,duplicateLogs:0,places:0,duplicatePlaces:0,conflictingLogs:0,conflictingPlaces:0,favorites:0,species:0,
      preferences:Object.keys(data.preferences||{}).length+Number(!!data.dashboard),draft:'No trip in backup',conflict:false};
    const current=identifyLegacyLogs(fromWorkspace(keys.log,[]));
    const identity=row=>row.tripId||row.id;
    const fingerprint=({id,tripId,...row})=>JSON.stringify(canonical(row));
    const ids=new Map(current.map(row=>[identity(row),row])), legacy=new Set(current.filter(row=>!row.tripId).map(fingerprint));
    const added=[];
    for(const row of data.entries) {
      const match=ids.get(identity(row));
      if(match) {
        preview[fingerprint(match)===fingerprint(row)?'duplicateLogs':'conflictingLogs']++;
        continue;
      }
      if(!identity(row)&&legacy.has(fingerprint(row))) {preview.duplicateLogs++;continue;}
      const item=identifyLegacyLogs([{...row}])[0];
      ids.set(identity(item),item);
      if(!item.tripId) legacy.add(fingerprint(item));
      added.push(item);
    }
    if(data.entries.length) patch[keys.log]=JSON.stringify([...current,...added]);
    preview.logs=added.length;

    if(data.locations) {
      const spots=fromWorkspace(keys.locations,[]).map(identifySpot), all=[...presets,...spots];
      const existing=new Map(all.map((row,i)=>[arrayKey(row),i]));
      const usedIds=new Map(spots.map((row,i)=>[row[4],presets.length+i]));
      const indexById=new Map(presets.map((row,i)=>[presetId(row),i]));
      for(const row of data.locations) {
        const sameId=usedIds.get(row[4]);
        let index=sameId ?? existing.get(arrayKey(row));
        if(index===undefined) {
          index=all.length;
          const copy=[...row];
          usedIds.set(copy[4],index);
          all.push(copy);spots.push(copy);existing.set(arrayKey(copy),index);
          preview.places++;
        } else if(sameId!==undefined&&(arrayKey(all[index])!==arrayKey(row)||all[index][0]!==row[0]))preview.conflictingPlaces++;
        else preview.duplicatePlaces++;
        indexById.set(row[4],index);
      }
      const favorites=fromWorkspace(keys.locationFavorites,[]);
      const merged=[...new Set([...favorites,...data.favoriteLocations.map(key=>indexById.get(key))])];
      preview.favorites=merged.length-new Set(favorites).size;
      patch[keys.locations]=JSON.stringify(spots);
      patch[keys.locationFavorites]=JSON.stringify(merged);
      if(data.lastLocation&&!fromWorkspace(keys.last,null)) {
        const index=existing.get(arrayKey(data.lastLocation));
        if(index!==undefined)patch[keys.last]=JSON.stringify(all[index].slice(0,3));
      }
    }
    if(data.speciesFavorites) {
      const current=fromWorkspace(keys.speciesFavorites,[]), merged=[...new Set([...current,...data.speciesFavorites])];
      preview.species=merged.length-new Set(current).size;
      patch[keys.speciesFavorites]=JSON.stringify(merged);
    }
    if(data.recentPlaces?.length) {
      const recent=new Map();
      for(const row of [...fromWorkspace(keys.recent,[]),...data.recentPlaces]) {
        if(!recent.has(arrayKey(row)))recent.set(arrayKey(row),row.slice(0,3));
      }
      patch[keys.recent]=JSON.stringify([...recent.values()].slice(0,8));
    }
    const localDraft=fromWorkspace(keys.draft,null);
    if(data.activeTrip) {
      if(ids.has(data.activeTrip.id))preview.draft='Trip already saved in the fishing log';
      else if(localDraft&&JSON.stringify(canonical(localDraft))===JSON.stringify(canonical(data.activeTrip)))preview.draft='Trip already present';
      else if(localDraft) {
        preview.conflict=true;
        preview.draft=replaceDraft?'Replace the current trip with the backup trip':'Keep the current trip';
        if(replaceDraft)patch[keys.draft]=JSON.stringify(data.activeTrip);
      } else {
        preview.draft='Restore the backup trip';
        patch[keys.draft]=JSON.stringify(data.activeTrip);
      }
    }
    if(applyPreferences&&data.preferences)Object.assign(patch,data.preferences);
    if(applyPreferences&&data.dashboard)patch[dashboardKey]=JSON.stringify(data.dashboard);
    return {patch,preview};
  }

  function install({presets,release}) {
    const el=id=>document.getElementById(id);
    const importGuest=el('import-anonymous');
    const input=el('restore'), pane=el('restore-preview'), message=el('backup-status');
    const prefs=el('restore-preferences'), draft=el('restore-trip'), summary=el('restore-summary');
    let incoming, reviewed, selection=0, syncController;
    function reset() {
      selection++;
      input.value='';
      incoming=reviewed=null;
      pane.hidden=true;
      prefs.checked=false;
      draft.checked=false;
    }
    function show() {
      const plan=merge(incoming,presets,{applyPreferences:prefs.checked,replaceDraft:draft.checked});
      const p=plan.preview;
      summary.textContent=[
        p.logs+' fishing log entries to add · '+p.duplicateLogs+' already present or repeated',
        p.places+' saved locations to add · '+p.duplicatePlaces+' already present or repeated',
        p.favorites+' favorite locations · '+p.species+' favorite species to add',
        p.preferences+' preferences in this backup'+(prefs.checked?' · apply to this device':''),
        (p.conflictingLogs||p.conflictingPlaces)?p.conflictingLogs+' conflicting log entries · '+p.conflictingPlaces+' conflicting locations. Existing records will be kept.':'',
        p.draft
      ].filter(Boolean).join('\n');
      el('restore-preferences-option').hidden=!p.preferences;
      el('restore-trip-option').hidden=!p.conflict;
      pane.hidden=false;
      reviewed={preview:plan.preview,live:JSON.stringify(personalKeys.map(key=>store.getItem(key)))};
    }
    if(!MarineWorkspace.guest) {
      importGuest.hidden=false;
      importGuest.onclick=()=>{
        try {
          const backup=exportData(presets,release,key=>localStorage.getItem(key));
          reset();
          incoming=parse(backup,presets);
          show();
          message.textContent='Review a copy of this browser’s anonymous records. Nothing moves until you approve. The anonymous records stay in place.';
        } catch {reset();message.textContent='Anonymous records could not be read.';}
      };
      syncController=window.MarineAccountSync?.install({
        snapshot:()=>exportData(presets,release),
        validateCloud:backup=>parse(backup,presets),
        replace:backup=>{
          if(pending.size||unreadable.size||recoveryPending)throw Error('Resolve pending local storage changes first.');
          const plan=merge(parse(backup,presets),presets,{applyPreferences:true,replaceDraft:true,readKey:()=>null});
          commit({...Object.fromEntries(personalKeys.map(key=>[key,null])),...plan.patch});
        },
        isPending:()=>pending.size||unreadable.size||recoveryPending
      });
    }
    function download(savedOnly=false) {
      try {
        const data=exportData(presets,release,savedOnly?readSaved:getValue);
        const recovery=!savedOnly&&(pending.size||unreadable.size||recoveryPending);
        if(recovery) data.recovery={unsavedKeys:[...pending.keys()],unreadableKeys:[...unreadable],rollbackPending:recoveryPending};
        const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
        const link=document.createElement('a');
        link.href=url;
        link.download=recovery?'marinecast-recovery.json':savedOnly?'marinecast-saved-copy.json':'marinecast-backup.json';
        link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
        const exported=unreadable.size?'Best-effort backup exported. Some saved data could not be read.':
          recovery?'Recovery backup exported with changes from this tab.':
          savedOnly?'Saved copy exported.':'Complete backup exported.';
        message.textContent=exported;
        if(recovery||savedOnly)document.getElementById('storage-recovery-result').textContent=exported;
      } catch {message.textContent='Backup could not be exported. Keep this tab open and try again.';}
    }
    el('backup').onclick=()=>download();
    el('storage-export').onclick=()=>download();
    el('storage-export-saved').onclick=()=>download(true);
    el('storage-retry').onclick=()=>{
      try {
        if(recoveryPending||store.getItem(journalKey)) {
          recover();
          recoveryPending=false;
          // Read the recovered on-disk state again before any further editing.
          if(!pending.size){location.reload();return;}
        }
      } catch {recoveryPending=true;warning();return;}
      const saved=[];
      for(const [key,item] of pending)if(write(key,item.value))saved.push(key);
      if(saved.length)window.dispatchEvent(new CustomEvent('marinecast-storage-retried',{detail:saved}));
      warning();
      if(!pending.size)message.textContent='All pending changes were saved.';
    };
    warning();
    window.addEventListener('storage',event=>{
      const change=MarineWorkspace.change(event);
      const item=pending.get(change.key);
      if(!item)return;
      item.conflict=change.newValue!==item.previous&&change.newValue!==item.value;
      warning();
    });
    window.addEventListener('beforeunload',event=>{
      if(!pending.size)return;
      event.preventDefault();
      event.returnValue='';
    });
    input.onchange=async()=>{
      const file=input.files[0];
      reset();
      message.textContent='';
      if(!file)return;
      const reading=selection;
      try {
        if(file.size>10_000_000)throw Error('Backup exceeds 10 MB.');
        const body=await file.text();
        if(reading!==selection)return;
        incoming=parse(JSON.parse(body),presets);
        show();
      } catch(error) {
        if(reading!==selection)return;
        reset();message.textContent='Backup could not be read. '+error.message;
      }
    };
    prefs.onchange=draft.onchange=show;
    el('restore-cancel').onclick=()=>{reset();message.textContent='Restore canceled.';};
    el('restore-apply').onclick=()=>{
      if(pending.size||recoveryPending){
        message.textContent='Resolve unsaved changes before restoring. Retry saving or export a recovery backup.';
        return;
      }
      try {
        const plan=merge(incoming,presets,{applyPreferences:prefs.checked,replaceDraft:draft.checked});
        // New IDs for legacy rows can vary before the first write. Compare the visible impact and live inputs.
        const live=personalKeys.map(key=>store.getItem(key));
        if(JSON.stringify(live)!==reviewed.live||JSON.stringify(plan.preview)!==JSON.stringify(reviewed.preview)) {
          show();
          message.textContent='Local data changed. Review this updated preview before restoring.';
          return;
        }
        commit(plan.patch);
        location.replace(location.pathname+'?data-update=restored#backups');
      } catch {
        message.textContent='Restore could not be saved. Reload to finish any pending recovery before trying again.';
      }
    };
    el('delete-local-data').onclick=()=>{
      const extra=MarineWorkspace.guest?'':' Cloud sync will pause and any cloud copy will be kept.';
      if(!confirm('Delete all MarineCast fishing logs, trips, saved places, favorites and settings from this browser? Export a backup first if you want to keep them.'+extra))return;
      try {
        syncController?.beginDelete();
        const selected=MarineWorkspace.guest?personalKeys:[...personalKeys,syncKey];
        commit(Object.fromEntries(selected.map(key=>[key,null])));
        pending.clear();
        location.replace(location.pathname+'?data-update=deleted#backups');
      } catch(error) {
        syncController?.cancelDelete();
        message.textContent=error.message.startsWith('Wait for')?error.message:'Data could not be deleted. Export a backup and try again.';
      }
    };
    const result=new URL(location.href).searchParams.get('data-update');
    if(result==='restored'||result==='deleted'){
      message.textContent=result==='restored'?'Backup merged into this device.':'Personal data removed from this browser.';
      history.replaceState(history.state,'',location.pathname+location.hash);
    }
  }

  // A failed recovery should not prevent reading the rest of the app.
  try {recover();} catch {recoveryPending=true;}
  return {install,identifySpot,identifyLog,identifyLegacyLogs,getValue,write,hasPending:key=>pending.has(key),hasUnsaved:()=>pending.size>0||recoveryPending};
})();
