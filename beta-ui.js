(async () => {
  const {checked,callback,broadcast,storageKey} = MarineBeta;
  const root = document.getElementById('content');
  const status = document.getElementById('status');
  const ownerPage = document.documentElement.dataset.betaPage === 'owner';
  const initialFragment = location.hash;
  const workspaceReason = new URLSearchParams(location.search).get('workspace');
  if (location.search || location.hash) history.replaceState(null,'',location.pathname);
  let theme;
  try { theme = localStorage.getItem('marinecastAppearance'); } catch {}
  if (theme) document.documentElement.dataset.theme = theme;
  const dark = theme === 'dark' || (!theme && matchMedia('(prefers-color-scheme:dark)').matches);
  document.getElementById('brand').src = dark ? './brand.jpg' : './brand-light.jpg';

  function item(tag,text,props={}) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    Object.assign(node,props);
    return node;
  }
  function message(text,error=false) {
    status.textContent = text;
    status.classList.toggle('error',error);
  }
  const card = (title,...children) => {
    const element = item('section','',{className:'card'});
    element.append(item('h2',title),...children);
    return element;
  };
  function field(label,name,attrs={}) {
    const wrapper = item('label',label);
    const input = item(attrs.rows?'textarea':'input','',{name,required:true,...attrs});
    wrapper.append(input);
    return wrapper;
  }
  function button(text,action,style='') {
    const control = item('button',text,{type:'button',className:style});
    control.onclick = () => run(control,action);
    return control;
  }
  async function run(control,action) {
    control.disabled = true;
    message('');
    try { await action(); }
    catch (error) { message(error.message || 'The request could not be completed.',true); }
    finally { control.disabled = false; }
  }
  function form(children,label,submit) {
    const element = item('form');
    const control = item('button',label,{type:'submit'});
    element.append(...children,control);
    element.onsubmit = event => {
      event.preventDefault();
      const data = new FormData(element);
      run(control,() => submit(data,element));
    };
    return element;
  }
  const link = (text,href) => item('a',text,{href});
  let client,config;
  try {
    const connection = await MarineBeta.connect();
    if (!connection) throw new Error('Private beta account service is unavailable on this site.');
    ({client,config} = connection);
  } catch {
    root.replaceChildren(card('Account service unavailable',item('p','Your saved fishing information is still available on this device.'),link('Open MarineCast offline data','./#overview')));
    root.removeAttribute('aria-busy');
    return;
  }
  root.removeAttribute('aria-busy');
  const auth = client.auth;
  const rpc = async (name,args) => checked(await client.rpc(name,args));
  const bucket = client.storage.from('fish-photos');
  let generation = 0;
  const activationKey = 'marinecast-beta-password-flow';
  let passwordFlow;
  try { passwordFlow = JSON.parse(sessionStorage.getItem(activationKey)); } catch {}
  const previews = new Set();
  function clear() {
    generation++;
    for (const url of previews) URL.revokeObjectURL(url);
    previews.clear();
    root.replaceChildren();
  }
  function clearSession() {
    clear();
    passwordFlow = null;
    MarineWorkspace.revoke();
    try {
      sessionStorage.removeItem(storageKey);
      sessionStorage.removeItem(activationKey);
    } catch {}
  }
  // A change in another tab discards this tab's account state and pending views.
  window.addEventListener('storage',event => {
    if (event.key !== MarineBeta.signal) return;
    clearSession();
    void auth.signOut({scope:'local'}).catch(() => {});
    signedOut();
  });
  window.addEventListener('pagehide',clear);
  window.addEventListener('pageshow',event => { if (event.persisted) void render(); });

  function signedOut() {
    const password = field('Password','password',{type:'password',autocomplete:'current-password'});
    const email = () => field('Email address','email',{type:'email',autocomplete:'email',maxLength:254});
    const login = form([email(),password],'Sign in',async data => {
      MarineWorkspace.revoke();
      const session = await auth.signInWithPassword({email:data.get('email'),password:data.get('password')});
      if (session.error) throw new Error('Sign-in failed. Check your credentials or request a recovery link.');
      broadcast();
      await render();
    });
    const recovery = item('details');
    recovery.append(item('summary','Forgot your password?'),form([email()],'Request recovery link',async data => {
      if (!config.recoveryEnabled) throw new Error('Recovery email is unavailable on this site.');
      await auth.resetPasswordForEmail(data.get('email'),{redirectTo:callback});
      message('If your account is eligible, you’ll receive a recovery link.');
    }));
    const section = card(ownerPage?'Owner sign-in':'Sign in',
      item('p',ownerPage?'Owner access requires a verified account and authenticator code.':'Accounts are available by invitation during private beta.',{className:'note'}),login,recovery);
    section.classList.add('narrow');
    root.replaceChildren(section);
  }

  async function signOut() {
    clear();
    MarineWorkspace.revoke();
    const result = await auth.signOut({scope:'local'}).catch(error=>({error}));
    clearSession();
    broadcast();
    signedOut();
    if (result.error) message('Signed out on this tab. The server could not confirm session revocation.',true);
  }
  function passwordScreen() {
    const password = field('New password','password',{type:'password',minLength:12,maxLength:128,autocomplete:'new-password'});
    const confirm = field('Confirm password','confirm',{type:'password',minLength:12,maxLength:128,autocomplete:'new-password'});
    const section = card(passwordFlow.type==='invite'?'Activate your invitation':'Reset your password',
      item('p','Use at least 12 characters.'),
      form([password,confirm],'Save password',async data => {
        if (data.get('password')!==data.get('confirm')) throw new Error('Passwords do not match.');
        const user = checked(await auth.getUser()).user;
        if (user.id !== passwordFlow?.userId) throw new Error('The activation or recovery session has changed.');
        checked(await auth.updateUser({password:data.get('password')}));
        await signOut();
        message('Password saved. Sign in with your new password.');
      }),button('Cancel',signOut,'secondary'));
    section.classList.add('narrow');
    root.replaceChildren(section);
  }
  async function mfa() {
    const current = generation;
    const factors = checked(await auth.mfa.listFactors()).totp;
    if (current !== generation) return;
    let factor = factors.find(value => value.status === 'verified');
    const controls = item('div');
    const verify = () => {
      controls.append(form([field('Authenticator code','code',{
        inputMode:'numeric',autocomplete:'one-time-code',pattern:'[0-9]{6}',maxLength:6
      })],'Verify code',async data => {
        const before = generation;
        checked(await auth.mfa.challengeAndVerify({factorId:factor.id,code:data.get('code')}));
        if (before === generation) await render();
      }));
    };
    if (factor) verify();
    else controls.append(button('Set up authenticator',async () => {
      const before = generation;
      const enrolled = checked(await auth.mfa.enroll({factorType:'totp',issuer:'MarineCast'}));
      if (before !== generation) return;
      factor = enrolled;
      controls.replaceChildren(item('p','Add this setup key to your authenticator app, then enter the current code.'),
        item('p',enrolled.totp.secret));
      verify();
    }));
    root.append(card('Verify owner access',controls,button('Sign out',signOut,'secondary')));
  }

  async function dashboard() {
    const current = generation;
    const [summary,rows,feedback,audit,photos] = await Promise.all([
      rpc('beta_owner_summary'),rpc('beta_owner_directory'),rpc('beta_owner_feedback'),
      rpc('beta_owner_audit'),rpc('beta_photo_catalog',{include_drafts:true})
    ]);
    if (current !== generation) return;
    const metrics = item('div','',{className:'metrics'});
    for (const [label,value] of [
      ['Customer accounts',summary.accounts],['Active beta testers',summary.testers],
      ['Pending invitations',summary.pending],['Complimentary Pro',summary.pro],['Paid memberships','Inactive']
    ]) {
      const metric = item('div','',{className:'card'});
      metric.append(item('strong',String(value)),item('span',label));
      metrics.append(metric);
    }
    const change = async (action,target,expiration=null) => {
      await rpc('beta_owner_change',{action,target,expiration});
      await render();
      message('Account updated.');
    };
    const invites = card('Invite a friend',config.invitationsEnabled
      ? form([field('Email address','email',{type:'email',maxLength:254})],'Send invitation',async data => {
        checked(await client.functions.invoke('beta-admin',{body:{email:data.get('email')}}));
        await render();
        message('Invitation request accepted.');
      })
      : item('p','Invitation delivery is disabled on this site.'));
    const accounts = card('Manage accounts');
    if (!rows.length) accounts.append(item('p','No participant accounts.'));
    for (const row of rows) {
      const record = item('div','',{className:'record'});
      const actions = item('div','',{className:'actions'});
      const email = row.email || row.user_id;
      record.append(item('h3',email),item('p',row.state+(row.pro_granted
        ? ' · Complimentary Pro '+(row.expires_at?'until '+dateLabel(row.expires_at):'for life'):''),
      {className:'note'}));
      actions.append(button(row.state==='Suspended'?'Reactivate':'Suspend',async () => {
        if (confirm((row.state==='Suspended'?'Reactivate ':'Suspend ')+email+'?')) {
          await change(row.state==='Suspended'?'reinstate':'suspend',row.user_id);
        }
      },'secondary'));
      if (row.pro_granted) actions.append(button('Revoke Pro',async () => {
        if (confirm('Revoke complimentary Pro for '+email+'?')) await change('revoke-pro',row.user_id);
      },'secondary'));
      const grant = item('details');
      grant.append(item('summary','Grant complimentary Pro'),
        item('p','Leave the date blank for lifetime access. A dated grant expires at the end of that day Pacific time.',{className:'note'}),
        form([field('Expiration date','expiry',{type:'date',required:false})],'Grant Pro',data =>
          change('grant-pro',row.user_id,pacificEnd(data.get('expiry')))));
      record.append(actions,grant);
      accounts.append(record);
    }
    const reports = card('Beta feedback');
    if (!feedback.length) reports.append(item('p','No reports received.'));
    for (const report of feedback) {
      const record = item('div','',{className:'record'});
      record.append(item('strong',report.category+' · '+dateLabel(report.created_at)),item('p',report.description));
      reports.append(record);
    }
    const history = card('Administrative audit');
    if (!audit.length) history.append(item('p','No administrative actions yet.'));
    for (const event of audit) history.append(item('p',
      [dateLabel(event.created_at),event.action,event.target,event.actor].filter(Boolean).join(' · '),{className:'record'}));
    const lists = item('div','',{className:'columns'});
    lists.append(reports,history);
    const photographPanel = await gallery(photos,audit);
    if (current === generation) root.append(button('Sign out',signOut,'secondary'),metrics,invites,accounts,photographPanel,lists);
  }
  function dateLabel(date) {
    return new Intl.DateTimeFormat('en-US',{dateStyle:'medium',timeStyle:'short',timeZone:'America/Los_Angeles'}).format(new Date(date))+' PT';
  }
  function pacificEnd(date) {
    if (!date) return null;
    const at = Date.parse(date+'T23:59:59Z');
    const offset = new Intl.DateTimeFormat('en-US',{timeZone:'America/Los_Angeles',timeZoneName:'longOffset'})
      .formatToParts(at).find(part=>part.type==='timeZoneName').value.slice(3);
    return new Date(date+'T23:59:59'+offset).toISOString();
  }
  async function gallery(photos,audit) {
    const snapshotResponse = await fetch('./fishing-rules.json?v=3310');
    if (!snapshotResponse.ok) throw new Error('The species catalog is unavailable.');
    const snapshot = await snapshotResponse.json();
    const names = new Set(snapshot.species.filter(row=>row.id!=='rockfish').map(row=>row.name));
    const groups = {
      'Vermilion and sunset rockfish':['Vermilion rockfish','Sunset rockfish'],
      'Kelp and rock greenlings':['Kelp greenling','Rock greenling']
    };
    for (const row of [...snapshot.groundfish.limits,...snapshot.groundfish.prohibited])
      for (const name of groups[row.name] || [row.name]) names.add(name);
    for (const label of Object.keys(snapshot.comparisons.species))
      if (!label.includes('/')) names.add(label+' rockfish');
    const select = item('select','',{name:'species',required:true});
    select.setAttribute('aria-label','Species');
    select.append(item('option','Choose a species',{value:''}));
    for (const name of [...names].filter(Boolean).sort()) select.append(item('option',name,{value:name}));
    const species = item('label','Species'); species.append(select);
    const file = field('Fish photograph','photo',{type:'file',accept:'image/jpeg,image/webp'});
    const preview = item('img','',{className:'photo-preview',alt:'Preview of selected photograph',hidden:true});
    const review = item('label',' I verified the species, out-of-water photo, privacy metadata and commercial reuse.');
    review.prepend(item('input','',{type:'checkbox',name:'reviewed',required:true,style:'width:auto;min-height:auto'}));
    file.lastChild.onchange = () => {
      if (preview.src.startsWith('blob:')) {
        URL.revokeObjectURL(preview.src);
        previews.delete(preview.src);
      }
      const selected = file.lastChild.files[0];
      preview.hidden = !selected;
      if (selected) {
        preview.src = URL.createObjectURL(selected);
        previews.add(preview.src);
      }
    };
    const panel = card('Fish photographs',item('p','Upload an approved revision. Publishing leaves the bundled identification photos available.',{className:'note'}),form([
      species,file,preview,
      field('Photographer credit','photographer',{maxLength:150}),
      field('Source URL','source',{type:'url',pattern:'https://.+',maxLength:1000}),
      field('License','license',{maxLength:120}),
      field('Commercial reuse evidence','evidence',{rows:2,maxLength:1600}),review
    ],'Upload draft',async data => {
      const image = data.get('photo');
      const extension = {'image/jpeg':'jpg','image/webp':'webp'}[image.type];
      if (!extension || !image.size || image.size>8000000) throw new Error('Choose a JPEG or WebP image up to 8 MB.');
      const name = crypto.randomUUID()+'.'+extension;
      checked(await bucket.upload(name,image,{contentType:image.type,upsert:false,cacheControl:'0'}));
      await rpc('beta_photo_stage',{species:data.get('species'),object_name:name,source_url:data.get('source'),
        photographer:data.get('photographer'),license:data.get('license'),reuse_evidence:data.get('evidence')});
      await render();
      message('Photo draft saved.');
    }));
    const prior = new Set(audit.filter(event=>event.action==='publish-photo').map(event=>event.target));
    for (const photo of photos) {
      const record = item('div','',{className:'record'});
      const image = item('img','',{alt:photo.species,className:'photo-preview',hidden:true,referrerPolicy:'no-referrer'});
      const action = prior.has(photo.id)?'revert-photo':'publish-photo';
      record.append(item('h3',photo.species),item('p',
        (photo.published?'Published':prior.has(photo.id)?'Previous version':'Draft')+' · '+photo.photographer+' · '+photo.license),
      image,button('Preview',async () => {
        const signed = checked(await bucket.createSignedUrl(photo.object_name,60));
        image.src = signed.signedUrl;
        image.hidden = false;
      },'secondary'));
      if (!photo.published) record.append(' ',button(action==='revert-photo'?'Restore this version':'Publish',async () => {
        if (!confirm((action==='revert-photo'?'Restore':'Publish')+' this photo for '+photo.species+'?')) return;
        await rpc('beta_photo_publish',{photo:photo.id,action});
        await render();
        message('Photo catalog updated.');
      }));
      panel.append(record);
    }
    return panel;
  }

  async function render() {
    clear();
    const current = generation;
    try {
      const session = checked(await auth.getSession()).session;
      if (current !== generation) return;
      if (!session) {signedOut();return;}
      const user = checked(await auth.getUser()).user;
      if (current !== generation) return;
      if (passwordFlow?.userId === user.id) {
        if (ownerPage) root.append(card('Finish setting your password',link('Continue to Account','./beta-auth.html')));
        else passwordScreen();
        return;
      }
      const membership = await rpc('beta_membership');
      if (current !== generation) return;
      if (!membership.active || (ownerPage && !membership.owner)) {
        root.append(card('Access unavailable',item('p',ownerPage?'This dashboard requires owner access.':'This account is suspended. Local device data remains available.'),
          button('Switch account',signOut,'secondary')));
      } else if (ownerPage) {
        if (membership.ownerMfa) await dashboard();
        else await mfa();
      } else {
        const existing=MarineWorkspace.exists(user.id);
        const phrase=field(existing?'Workspace passphrase':'Choose a workspace passphrase','passphrase',{
          type:'password',minLength:12,maxLength:128,autocomplete:existing?'current-password':'new-password'
        });
        const fields=existing?[phrase]:[phrase,field('Confirm workspace passphrase','confirm',{type:'password',
          minLength:12,maxLength:128,autocomplete:'new-password'})];
        const unlock=form(fields,existing?'Unlock private workspace':'Create private workspace',async data=>{
          if(!existing&&data.get('passphrase')!==data.get('confirm'))throw Error('Workspace passphrases do not match.');
          const before=generation;
          const verified=checked(await auth.getUser()).user;
          const active=await rpc('beta_membership');
          const currentSession=checked(await auth.getSession()).session;
          if(before!==generation||!active.active||verified.id!==user.id||currentSession?.user?.id!==user.id) {
            throw Error('Sign in with an active account to unlock this workspace.');
          }
          await MarineWorkspace.unlock(currentSession,data.get('passphrase'));
          if(before!==generation){MarineWorkspace.revoke();return;}
          location.assign('./#overview');
        });
        const account = card(user.email || 'Signed in',
          item('p',membership.pro?'Complimentary Pro'+(membership.expiresAt?' until '+dateLabel(membership.expiresAt):' · Lifetime'):'Active beta tester'),
          item('p',existing?'Unlock your encrypted fishing records on this device.':'Use at least 12 characters. Keep this passphrase somewhere safe. Account password recovery cannot recover it.',{className:'note'}),
          item('p','Anonymous records stay separate. You can review an import from Settings after unlocking.',{className:'note'}),
          unlock,item('div','',{className:'actions'}));
        account.lastChild.append(button('Sign out',signOut,'secondary'),button('Switch account',signOut,'secondary'));
        if (membership.owner) account.lastChild.append(link('Owner dashboard','./beta-owner.html'));
        const category = item('select','',{name:'category'});
        for (const value of ['Bug','Suggestion','Incorrect data']) category.append(item('option',value));
        const type = item('label','Report type'); type.append(category);
        root.append(account,card('Send beta feedback',
          item('p','Leave out contact details and fishing coordinates.',{className:'note'}),
          form([type,field('What happened?','description',{rows:4,maxLength:1600})],'Send feedback',async (data,element) => {
            await rpc('beta_submit_feedback',{category:data.get('category'),description:data.get('description').trim()});
            element.reset();
            message('Feedback submitted.');
          })));
      }
    } catch {
      if (current === generation) root.append(card('Account information unavailable',
        item('p','Reconnect and retry. Locally saved MarineCast data remains available.'),
        button('Retry',render),button('Sign out',signOut,'secondary')));
    }
  }

  async function processLink(fragment) {
    if (location.hash || location.search) history.replaceState(null,'',location.pathname);
    const params = new URLSearchParams(fragment.slice(1));
    const flow = params.get('type');
    const token = params.get('token_hash');
    if (ownerPage || !token || !['invite','recovery'].includes(flow)) {
      await render();
      return;
    }
    clear();
    const current = generation;
    try {
      const session = checked(await auth.verifyOtp({token_hash:token,type:flow})).session;
      if (current !== generation) return;
      if (!session?.user) throw new Error();
      passwordFlow = {userId:session.user.id,type:flow};
      sessionStorage.setItem(activationKey,JSON.stringify(passwordFlow));
      broadcast();
      passwordScreen();
    } catch {
      if (current !== generation) return;
      await render();
      message('This link is invalid or expired. Ask the owner for a new invitation or request recovery.',true);
    }
  }

  window.addEventListener('hashchange',() => {void processLink(location.hash);});
  await processLink(initialFragment);
  const lockMessages={
    locked:'Your private workspace is locked. Reconnect and unlock it to continue.',
    expired:'Your session expired. Sign in again to access your private records.',
    switched:'The account changed in another tab. Sign in to reopen a private workspace.',
    suspended:'This account is suspended. Private records remain locked.',
    'signed-out':'The private workspace is locked on this device.'
  };
  if(Object.hasOwn(lockMessages,workspaceReason)) message(lockMessages[workspaceReason]);
})();
