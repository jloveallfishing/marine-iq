(() => {
  const form=document.getElementById('offline-unlock');
  const device=document.getElementById('offline-device');
  const status=document.getElementById('offline-status');
  const workspace=MarineWorkspace;
  let running=false;
  function refresh(){
    let prepared=false;
    try {prepared=localStorage.getItem('marinecast-trusted-browser')==='active'&&Boolean(localStorage.getItem('marinecast-offline-lease'));}
    catch {}
    form.hidden=!prepared;
    device.hidden=!prepared||!workspace.offlineDeviceAvailable();
  }
  async function unlock(password){
    if(running)return;
    running=true;
    form.querySelector('button').disabled=true;
    device.disabled=true;
    status.textContent='Checking encrypted workspace…';
    try {
      await workspace.unlockOffline(password);
      form.reset();
      location.replace('./#overview');
    } catch(error) {
      status.textContent=error.name==='NotAllowedError'?'Device verification was canceled.':error.message;
    } finally {
      running=false;
      form.querySelector('button').disabled=false;
      device.disabled=false;
    }
  }
  form.addEventListener('submit',event=>{
    event.preventDefault();
    void unlock(new FormData(form).get('password'));
  });
  device.onclick=()=>void unlock(null);
  refresh();
})();
