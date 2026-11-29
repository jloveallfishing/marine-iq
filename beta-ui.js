(async () => {
  const {checked,callback,broadcast,storageKey} = MarineBeta;
  const root = document.getElementById('content');
  const status = document.getElementById('status');
  const ownerPage = document.documentElement.dataset.betaPage === 'owner';
  const initialLink = new URL(location.href);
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
  let actionPending = false;
  async function run(control,action) {
    if (actionPending) return;
    actionPending = true;
    control.disabled = true;
    const previous = control.textContent;
    control.textContent = 'Working…';
    message('');
    try { await action(); }
    catch (error) { message(error.message || 'The request could not be completed.',true); }
    finally {
      control.textContent = previous;
      control.disabled = false;
      actionPending = false;
    }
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
  let client,config,trusted,baseAuth,baseClient;
  try {
    const connection = await MarineBeta.connect();
    if (!connection) throw new Error('Private beta account service is unavailable on this site.');
    ({client,config,trusted,baseAuth,baseClient} = connection);
  } catch {
    root.replaceChildren(card('Account service unavailable',
      item('p','Check your connection and try again. An already unlocked workspace can still open within its offline access window.'),
      button('Retry connection',()=>location.reload()),item('p',''),link('Open offline workspace','./beta-locked.html')));
    root.removeAttribute('aria-busy');
    return;
  }
  root.removeAttribute('aria-busy');
  let auth = client.auth;
  const restoredClient=Boolean(baseAuth);
  baseAuth ||= auth;
  baseClient ||= client;
  const simplified = !ownerPage && config.simplifiedAccessEnabled === true;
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
      sessionStorage.removeItem(storageKey+'-fallback');
      sessionStorage.removeItem(activationKey);
    } catch {}
  }
  // A change in another tab discards this tab's account state and pending views.
  window.addEventListener('storage',event => {
    if (event.key !== MarineBeta.signal) return;
    clearSession();
    if(!trusted)void auth.signOut({scope:'local'}).catch(() => {});
    signedOut();
  });
  window.addEventListener('pagehide',clear);
  window.addEventListener('pageshow',event => { if (event.persisted) void render(); });

  function signedOut() {
    root.removeAttribute('aria-busy');
    const password = field('Password','password',{type:'password',autocomplete:'current-password'});
    const email = () => field('Email address','email',{type:'email',autocomplete:'email',maxLength:254});
    const options=[email(),password];
    if(simplified&&trusted){
      const choice=item('label','Stay signed in on this browser');
      choice.prepend(item('input','',{name:'trust',type:'checkbox',style:'width:auto;min-height:auto'}));
      options.push(choice,item('p','Choose this only on a private browser. You can revoke it later.',{className:'note'}));
    }
    const login = form(options,'Sign in',async (data,element) => {
      MarineWorkspace.revoke();
      if(simplified&&trusted&&data.get('trust')){
        const session=await trusted.login(data.get('email'),data.get('password'),'Trusted browser');
        element.reset();
        broadcast();
        try {
          if (MarineWorkspace.usesPassword(session.user.id)||!MarineWorkspace.exists(session.user.id)) {
            await MarineWorkspace.unlockWithPassword(session.user.id,data.get('password'));
            try {await trusted.prepare();} catch {}
            location.assign('./#overview');
            return;
          }
        } catch(error) {
          location.replace('./beta-auth.html?workspace=password-recovery');
          return;
        }
        location.reload();
        return;
      }
      if(trusted?.remembered())await trusted.logout();
      const session = await baseAuth.signInWithPassword({email:data.get('email'),password:data.get('password')});
      if (session.error) {
        if (!navigator.onLine || session.error.name==='AuthRetryableFetchError' || session.error.status>=500) {
          throw Error('The sign-in service is unavailable. Check your connection and try again.');
        }
        if (session.error.status===429) throw Error('Too many sign-in attempts. Wait a moment and try again.');
        throw Error('Sign-in failed. Check your credentials or request a recovery link.');
      }
      element.reset();
      broadcast();
      if(!ownerPage) {
        const id=session.data?.session?.user?.id;
        if(id && (MarineWorkspace.usesPassword(id)||(simplified&&!MarineWorkspace.exists(id)))) {
          try {
            await verifyWorkspaceAccount(id);
            await MarineWorkspace.unlockWithPassword(id,data.get('password'));
            location.assign('./#overview');
            return;
          } catch(error) {
            await render();
            message(error.message,true);
            return;
          }
        }
      }
      if(restoredClient){
        sessionStorage.setItem(storageKey,JSON.stringify(session.data.session));
        location.reload();
      }
      else await render();
    });
    const recovery = item('details');
    recovery.append(item('summary','Forgot your password?'),recoveryForm());
    const section = card(ownerPage?'Owner sign-in':'Sign in',
      item('p',ownerPage?'Owner access requires a verified account and authenticator code.':'Accounts are available by invitation during private beta.',{className:'note'}),login,recovery,link('Official safety information','./?public-safety=1#alertsection'));
    section.classList.add('narrow');
    root.replaceChildren(section);
  }

  function recoveryForm() {
    return form([field('Email address','email',{type:'email',autocomplete:'email',maxLength:254})],
      'Request recovery link',async data => {
        if (!config.recoveryEnabled) throw Error('Recovery email is unavailable on this site.');
        const redirect = new URL(callback);
        redirect.searchParams.set('flow','recovery');
        const {error} = await baseAuth.resetPasswordForEmail(data.get('email').trim(),{redirectTo:redirect.href});
        if (error && (error.status===429 || error.code==='over_email_send_rate_limit')) {
          throw Error('Too many recovery requests. Wait before requesting another link.');
        }
        if (error && (!navigator.onLine || !error.status || error.status>=500)) {
          throw Error('Recovery email could not be requested. Check your connection and retry.');
        }
        message('If your account is eligible, you’ll receive a recovery link. Use the newest email.');
      });
  }

  function recoveryProblem() {
    root.replaceChildren(card('Recovery link unavailable',
      item('p','This link may have expired or already been used. Request a new link and use the newest email.'),
      recoveryForm(),button('Back to sign-in',signedOut,'secondary')));
  }

  async function saveAccountPassword(accountAuth,accountClient,password) {
    if(config.trustedAccessEnabled)checked(await accountClient.rpc('beta_revoke_all_browsers'));
    checked(await accountAuth.updateUser({password}));
    await accountAuth.signOut({scope:'local'}).catch(()=>{});
    await signOut();
    message('Password saved. Sign in with your new password. If your workspace stays locked, follow the recovery options on the Account page.');
  }

  async function signOut() {
    clear();
    message('Signing out…');
    MarineWorkspace.revoke();
    let result;
    if(trusted?.remembered()){
      try {await trusted.logout();result={error:null};} catch(error){result={error};}
    }else result=await baseAuth.signOut({scope:'local'}).catch(error=>({error}));
    clearSession();
    broadcast();
    signedOut();
    message('');
    if (result.error) message('Signed out on this tab. The server could not confirm session revocation.',true);
  }
  function passwordScreen() {
    const password = field('New password','password',{type:'password',minLength:12,maxLength:128,autocomplete:'new-password'});
    const confirm = field('Confirm password','confirm',{type:'password',minLength:12,maxLength:128,autocomplete:'new-password'});
    const section = card(passwordFlow.type==='invite'?'Activate your invitation':'Reset your password',
      item('p',passwordFlow.type==='invite'?'Use at least 12 characters. This password also unlocks your private workspace.':
        'Use at least 12 characters. To reopen an existing encrypted workspace on this device, keep its original passphrase or workspace recovery code. Synced backups stay with your account.'),
      form([password,confirm],'Save password',async data => {
        if (data.get('password')!==data.get('confirm')) throw new Error('Passwords do not match.');
        const user = checked(await auth.getUser()).user;
        if (user?.id !== passwordFlow?.userId || !passwordFlow) throw new Error('The activation or recovery session has changed.');
        await saveAccountPassword(auth,baseClient,data.get('password'));
      }),button('Cancel',signOut,'secondary'));
    section.classList.add('narrow');
    root.replaceChildren(section);
  }
  async function mfa(userId) {
    const current = generation;
    const list = async () => {
      const factors = checked(await auth.mfa.listFactors());
      return factors.all || factors.totp;
    };
    const verifiedTotp = factors => factors.find(factor=>factor.factor_type==='totp' && factor.status==='verified');
    const unfinished = factors => factors.filter(factor=>factor.factor_type==='totp' && factor.status==='unverified');
    const factors = await list();
    if (current !== generation) return;
    const controls = item('div');
    const serialize = action => navigator.locks
      ? navigator.locks.request('marinecast-totp-'+userId,action) : action();
    async function verifyCode(factor,code) {
      await serialize(async ()=>{
        if(current!==generation)return;
        const result=await auth.mfa.challengeAndVerify({factorId:factor.id,code});
        if (current!==generation)return;
        if (result.error) throw Error('Verification failed. Check your connection and enter the current code, or restart unfinished setup.');
        await render();
      });
    }
    function verify(factor, secret) {
      controls.replaceChildren();
      if (secret) controls.append(item('p','Add this setup key to your authenticator app, then enter the current code.'),
        item('p',secret));
      controls.append(form([field('Authenticator code','code',{
        inputMode:'numeric',autocomplete:'one-time-code',pattern:'[0-9]{6}',maxLength:6
      })],'Verify code',data=>verifyCode(factor,data.get('code'))));
      if (secret) controls.append(button('Restart authenticator setup',()=>setup(true),'secondary'));
    }
    async function start(replace) {
      if (current!==generation) return;
      let latest=await list();
      if (current!==generation) return;
      const existing=verifiedTotp(latest);
      if (existing) {verify(existing);return;}
      const pending=unfinished(latest);
      if (pending.length && !replace) {showPending(pending);return;}
      for (const factor of pending) {
        latest=await list();
        if (current!==generation) return;
        const nowVerified=verifiedTotp(latest);
        if (nowVerified) {verify(nowVerified);return;}
        if (!unfinished(latest).some(entry=>entry.id===factor.id)) continue;
        // GoTrue requires AAL2 to delete a verified factor. Only clean up at AAL1.
        const assurance=checked(await auth.mfa.getAuthenticatorAssuranceLevel());
        if (current!==generation) return;
        if (assurance.currentLevel!=='aal1') {
          await render();
          return;
        }
        const removed=await auth.mfa.unenroll({factorId:factor.id});
        if (current!==generation) return;
        if (removed.error) {
          await render();
          message('Setup changed or could not be reset. Review your authenticators and try again.',true);
          return;
        }
      }
      if (current!==generation) return;
      latest=await list();
      if (current!==generation) return;
      if (verifiedTotp(latest)) {verify(verifiedTotp(latest));return;}
      if (unfinished(latest).length) {showPending(unfinished(latest));return;}
      const result=await auth.mfa.enroll({factorType:'totp',issuer:'MarineCast'});
      if (current!==generation) return;
      if (result.error) {
        await render();
        message('Setup could not be completed. If an unfinished setup is shown, restart it to get a new key.',true);
        return;
      }
      verify(result.data,result.data.totp.secret);
    }
    function setup(replace) {
      if (replace && !confirm('Discard unfinished authenticator setup and create a new key?')) return;
      return serialize(()=>start(replace));
    }
    function showPending(pending) {
      controls.replaceChildren(
        item('p','An authenticator setup was interrupted. Enter a code if you already saved its setup key, or restart with a new key.'));
      const fields=[field('Authenticator code','code',{
        inputMode:'numeric',autocomplete:'one-time-code',pattern:'[0-9]{6}',maxLength:6
      })];
      if (pending.length===1) controls.append(form(fields,'Verify saved authenticator',
        data=>verifyCode(pending[0],data.get('code'))));
      else controls.append(item('p','Multiple unfinished setups were found. Restart to generate one new setup key.'));
      controls.append(button('Restart authenticator setup',()=>setup(true),'secondary'));
    }
    const factor=verifiedTotp(factors);
    if (factor) verify(factor);
    else if (unfinished(factors).length) showPending(unfinished(factors));
    else controls.append(button('Set up authenticator',()=>setup(false)));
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
    const invites = card('Invite a friend');
    if(config.invitationsEnabled && config.simplifiedAccessEnabled) {
      const membership = item('select','',{name:'membership'});
      for(const [value,label] of [['free','Free'],['lifetime','Complimentary Pro for life'],['dated','Complimentary Pro until a date']]) {
        membership.append(item('option',label,{value}));
      }
      const type = item('label','Invitation membership');
      type.append(membership);
      const expiry = field('Pro expiration date','expiry',{type:'date',required:false});
      expiry.hidden=true;
      membership.onchange = ()=>{
        const dated=membership.value==='dated';
        expiry.hidden=!dated;
        expiry.querySelector('input').required=dated;
      };
      async function sendInvitation(body) {
        const result=checked(await client.functions.invoke('beta-admin',{body}));
        const messages={
          submitted:'Invitation submitted to the email provider.',
          invitation_exists:'An invitation already exists. Review its status below before resending.',
          existing_account:'This address already belongs to an account that cannot be invited.',
          invitation_missing:'This invitation is no longer available.',
          rate_limited:'Invitation limit reached. Wait before trying again.',
          failed:'The provider rejected the invitation. Check its status before resending.',
          unknown:'The provider outcome could not be confirmed. Check status before resending.'
        };
        await render();
        message(messages[result.code]||'The invitation could not be processed.',result.code!=='submitted');
      }
      invites.append(form([field('Email address','email',{type:'email',maxLength:254}),type,expiry],
        'Send invitation',data=>sendInvitation({
          action:'send',email:data.get('email'),membership:data.get('membership'),
          expiration:data.get('membership')==='dated'?pacificEnd(data.get('expiry')):null
        })));
      try {
        const records=await rpc('beta_owner_invitations');
        invites.append(item('h3','Invitation status'),button('Refresh invitation status',render,'secondary'));
        if(!records.length)invites.append(item('p','No invitations sent.'));
        for(const invitation of records) {
          const entry=item('div','',{className:'record'});
          entry.append(item('strong',invitation.email),item('p',invitation.state+
            (invitation.state==='Pending'&&invitation.token_expires_at?' · Link expires '+dateLabel(invitation.token_expires_at):'')),
            item('p',invitation.membership==='lifetime'?'Complimentary Pro for life':
              invitation.membership==='dated'?'Complimentary Pro until '+dateLabel(invitation.membership_expires_at):'Free',
            {className:'note'}));
          if(['Pending','Expired','Failed','Unconfirmed'].includes(invitation.state)) {
            entry.append(button('Resend invitation',async ()=>{
              if(confirm('Send a fresh invitation to '+invitation.email+'?')) {
                await sendInvitation({action:'resend',email:invitation.email});
              }
            },'secondary'));
          }
          invites.append(entry);
        }
      } catch {
        invites.replaceChildren(item('h2','Invite a friend'),item('p','Invitation status is unavailable. Check staging configuration.'));
      }
    } else invites.append(item('p','Invitation delivery is disabled on this site.'));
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
    const snapshotResponse = await fetch('./fishing-rules.json?v=3400');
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

  async function verifyWorkspaceAccount(id) {
    const before=generation;
    const user=checked(await auth.getUser()).user;
    const membership=await rpc('beta_membership');
    const session=checked(await auth.getSession()).session;
    if(before!==generation||user?.id!==id||session?.user?.id!==id||!membership.active) {
      if(!membership.active)MarineWorkspace.revoke();
      throw Error('Sign in with an active account to unlock this workspace.');
    }
    return session;
  }
  async function confirmAccountPassword(user,password) {
    if(trusted?.remembered()&&restoredClient){
      await trusted.request('verify-password',{password});
      return verifyWorkspaceAccount(user.id);
    }
    const result=await baseAuth.signInWithPassword({email:user.email,password});
    if(result.error||result.data?.session?.user?.id!==user.id) {
      throw Error('Account password could not be verified. Your saved records were kept.');
    }
    return verifyWorkspaceAccount(user.id);
  }
  function workspaceControls(user) {
    const id=user.id;
    const controls=item('div');
    const newUnlock=MarineWorkspace.usesPassword(id);
    const existing=MarineWorkspace.hasLegacy(id);
    const resumable=MarineWorkspace.canResume(id);
    const pass=()=>field('Account password','password',{
      type:'password',maxLength:128,autocomplete:'current-password'
    });
    const open=async ()=>{
      if(trusted?.remembered()&&MarineWorkspace.usesPassword(id)) {
        try {await trusted.prepare();} catch {}
      }
      location.assign('./#overview');
    };

    if(simplified&&!newUnlock) {
      const upgrade=item('details');
      upgrade.dataset.passwordUpgrade='';
      const newPassword=(label,name)=>field(label,name,{
        type:'password',minLength:12,maxLength:128,autocomplete:'new-password'
      });
      upgrade.append(item('summary','Upgrade account password'),
        item('p','Use at least 12 characters for account-password unlock. Keep your original workspace passphrase until you have verified access with your new password.',{className:'note'}),
        form([pass(),newPassword('New password','newPassword'),newPassword('Confirm password','confirm')],'Save upgraded password',async data=>{
          if(data.get('newPassword')!==data.get('confirm'))throw Error('Passwords do not match.');
          await verifyWorkspaceAccount(id);
          const result=await baseAuth.signInWithPassword({email:user.email,password:data.get('password')});
          if(result.error||result.data?.session?.user?.id!==id)throw Error('The current password could not be verified.');
          await saveAccountPassword(baseAuth,baseClient,data.get('newPassword'));
        }));
      controls.append(upgrade);
    }

    if(resumable) {
      controls.append(item('p','Your private workspace is still unlocked in this tab.',{className:'note'}),
        link('Resume private workspace','./#overview'));
      if(newUnlock||(simplified&&existing)) {
        const reconnect = form([pass()],newUnlock?'Reconnect account password':'Enable account-password unlock',async (data,element)=>{
          if(data.get('password').length<12) {
            const upgrade=controls.querySelector('details[data-password-upgrade]');
            if(upgrade)upgrade.open=true;
            throw Error('Upgrade your account password below before enabling password unlock.');
          }
          await confirmAccountPassword(user,data.get('password'));
          await MarineWorkspace.reconnectPassword(id,data.get('password'));
          element.reset();
          await render();
          message(existing?'Account-password unlock is ready. Your original workspace passphrase still works.':
            'Account-password unlock is ready. Your saved records and recovery code were kept.');
        });
        if(newUnlock) {
          const changed=item('details');
          changed.dataset.passwordReconnect='';
          changed.append(item('summary','Changed or reset your password?'),
            item('p','Reconnect your new password to this already unlocked workspace. Your fishing records stay in place.'),reconnect);
          controls.append(changed);
        } else controls.append(reconnect);
      }
      if(simplified&&newUnlock&&MarineWorkspace.canUseDevice()&&!MarineWorkspace.hasDevice(id)) {
        controls.append(button('Enable device unlock',async ()=>{
          await MarineWorkspace.enableDevice(id,()=>verifyWorkspaceAccount(id));
          await render();
          message('Device unlock is ready in this browser.');
        },'secondary'));
      }
      if(newUnlock) {
        const shown=item('div');
        controls.append(button('Generate workspace recovery code',async ()=>{
          if(MarineWorkspace.hasRecovery(id)&&!confirm('Replace the previous recovery code? Save the new code before closing this page.'))return;
          await verifyWorkspaceAccount(id);
          const code=await MarineWorkspace.createRecoveryCode(id);
          if(!controls.isConnected)return;
          shown.replaceChildren(item('p','Save this code securely. It can unlock this browser’s existing records after a password reset.'),
            item('code',code,{className:'workspace-code'}));
        },'secondary'),shown);
      }
      if(newUnlock&&trusted?.remembered())controls.append(button('Prepare 24-hour offline access',async ()=>{
        await verifyWorkspaceAccount(id);
        const expiry=await trusted.prepare();
        message('Offline access is ready until '+dateLabel(new Date(expiry).toISOString())+'.');
      },'secondary'));
      return controls;
    }

    function addLegacy(parent=controls,recovering=false) {
      const fields=[field(existing?'Workspace passphrase':'Choose a workspace passphrase','passphrase',{
        type:'password',minLength:12,maxLength:128,autocomplete:existing?'current-password':'new-password'
      })];
      if(!existing)fields.push(field('Confirm workspace passphrase','confirm',{
        type:'password',minLength:12,maxLength:128,autocomplete:'new-password'
      }));
      parent.append(form(fields,recovering?'Unlock with original passphrase':
        existing?'Unlock private workspace':'Create private workspace',async data=>{
        if(!existing&&data.get('passphrase')!==data.get('confirm'))throw Error('Workspace passphrases do not match.');
        const before=generation;
        const session=await verifyWorkspaceAccount(id);
        await MarineWorkspace.unlock(session,data.get('passphrase'));
        if(before!==generation){MarineWorkspace.revoke();return;}
        if(recovering) {
          await render();
          document.querySelector('details[data-password-reconnect]')?.setAttribute('open','');
          message('Workspace unlocked. Enter your new account password to restore single-password access.');
        } else await open();
      }));
    }

    if(newUnlock||(simplified&&!existing)) {
      controls.append(item('p','Use your MarineCast account password to open the encrypted workspace.',{className:'note'}));
      if(newUnlock&&MarineWorkspace.hasDevice(id)&&MarineWorkspace.canUseDevice()) {
        controls.append(button('Unlock with this device',async ()=>{
          await MarineWorkspace.unlockWithDevice(id,()=>verifyWorkspaceAccount(id));
          await open();
        }));
      }
      controls.append(form([pass()],'Unlock with account password',async (data,element)=>{
        await confirmAccountPassword(user,data.get('password'));
        await MarineWorkspace.unlockWithPassword(id,data.get('password'));
        element.reset();
        await open();
      }));
      if(newUnlock) {
        const recovery=item('details');
        recovery.open=workspaceReason==='password-recovery';
        recovery.append(item('summary','Recover this workspace'),
          item('p','After a password reset, use a recovery code or the original workspace passphrase to reopen this browser’s encrypted records.'));
        if(MarineWorkspace.hasRecovery(id)) recovery.append(form([
          pass(),field('Workspace recovery code','recovery',{type:'password',maxLength:60,autocomplete:'off'})
        ],'Recover workspace',async (data,element)=>{
          await confirmAccountPassword(user,data.get('password'));
          await MarineWorkspace.recoverPassword(id,data.get('recovery'),data.get('password'));
          element.reset();
          await open();
        }));
        if(existing) {
          const fallback=item('details');
          fallback.append(item('summary','Use original workspace passphrase'));
          addLegacy(fallback,true);
          recovery.append(fallback);
        }
        if(!existing&&!MarineWorkspace.hasRecovery(id)) recovery.append(item('p',
          'If device unlock is available, use it and return here to reconnect your password. Otherwise use a synced cloud backup on a different browser. Keep this browser’s encrypted copy.'));
        controls.append(recovery);
      }
    } else {
      controls.append(item('p',existing?'Unlock your encrypted fishing records on this device.':
        'Keep this passphrase somewhere safe. Account password recovery cannot recover it.',{className:'note'}));
      addLegacy();
    }
    return controls;
  }
  function cloudRecovery(user) {
    const panel=item('details');
    panel.append(item('summary','Recover from a cloud backup'),
      item('p','If you previously enabled cloud sync, you can download the last saved copy. Keep this browser’s records. In a different browser or profile, sign in with your new password and open Settings → Data backup & restore. Choose the downloaded file and review the restore preview before saving.'),
      item('p','A backup file contains private fishing locations and trip history. Keep it somewhere private.',{className:'note'}),
      button('Download last synced backup',async ()=>{
        const current=generation;
        await verifyWorkspaceAccount(user.id);
        const row=checked(await client.from('fishing_backups').select('user_id,backup,revision')
          .eq('user_id',user.id).maybeSingle());
        await verifyWorkspaceAccount(user.id);
        if(current!==generation)return;
        if(!row)throw Error('No synced backup was found for this account. Keep this browser’s encrypted copy and check for a previous export.');
        if(row.user_id!==user.id||row.backup?.format!=='marinecast-backup'||row.backup.version!==2||
            !Number.isSafeInteger(row.revision)||row.revision<1)throw Error('This cloud backup could not be verified.');
        const url=URL.createObjectURL(new Blob([JSON.stringify(row.backup,null,2)],{type:'application/json'}));
        const download=link('',url);
        download.download='marinecast-recovery-backup.json';
        document.body.append(download);
        download.click();
        download.remove();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
        message('Cloud backup downloaded. The cloud copy and this browser’s records are unchanged.');
      },'secondary'));
    return panel;
  }
  function trustedControls(){
    const panel=card('Account security',
      item('p','Manage browser sessions. Revoking a browser blocks its online access immediately. An offline copy can remain accessible until its signed lease expires.',{className:'note'}));
    const list=item('div');
    panel.append(button('Show trusted browsers',async ()=>{
      const browsers=await rpc('beta_trusted_browsers');
      list.replaceChildren();
      for(const browser of browsers){
        const row=item('div','',{className:'record'});
        row.append(item('p',browser.label+(browser.id===trusted.device()?' · This browser':'')),
          item('p','Expires '+dateLabel(browser.expires_at),{className:'note'}),
          button('Revoke browser',async ()=>{
            if(!confirm('Revoke this browser’s access?'))return;
            if(!await rpc('beta_revoke_browser',{browser:browser.id}))throw Error('This browser could not be revoked.');
            if(browser.id===trusted.device())await signOut();
            else {row.remove();message('Browser revoked.');}
          },'secondary'));
        list.append(row);
      }
      if(!browsers.length)list.append(item('p','No active trusted browsers.'));
    },'secondary'),list);
    return panel;
  }
  async function render() {
    clear();
    const current = generation;
    root.setAttribute('aria-busy','true');
    root.append(item('p','Checking your account…'));
    try {
      const response = await auth.getSession();
      if(response.error?.status===401||response.error?.status===403) {
        if(current===generation){clearSession();signedOut();}
        return;
      }
      const session = checked(response).session;
      if (current !== generation) return;
      if (!session) {signedOut();return;}
      const account = await auth.getUser();
      if (current !== generation) return;
      if (account.error && (account.error.status===401||account.error.code==='session_not_found')) {
        clearSession();
        signedOut();
        message('Your session expired. Sign in again.');
        return;
      }
      const user = checked(account).user;
      if (passwordFlow?.userId === user.id) {
        root.replaceChildren();
        if (ownerPage) root.append(card('Finish setting your password',link('Continue to Account','./beta-auth.html')));
        else passwordScreen();
        return;
      }
      const membership = await rpc('beta_membership');
      if (current !== generation) return;
      root.replaceChildren();
      if (!membership.active || (ownerPage && !membership.owner)) {
        if (!membership.active) MarineWorkspace.revoke();
        root.append(card('Access unavailable',item('p',ownerPage?'This dashboard requires owner access.':'This account is suspended. Its private workspace is locked.'),
          button('Switch account',signOut,'secondary')));
      } else if (ownerPage) {
        if (membership.ownerMfa) await dashboard();
        else await mfa(user.id);
      } else {
        const account = card(user.email || 'Signed in',
          item('p',membership.pro?'Complimentary Pro'+(membership.expiresAt?' until '+dateLabel(membership.expiresAt):' · Lifetime'):'Active beta tester'),
          item('p','Anonymous records stay separate. You can review an import from Settings after unlocking.',{className:'note'}),
          workspaceControls(user),cloudRecovery(user),item('div','',{className:'actions'}));
        account.lastChild.append(button('Sign out',signOut,'secondary'),button('Switch account',signOut,'secondary'));
        if (membership.owner) account.lastChild.append(link('Owner dashboard','./beta-owner.html'));
        const category = item('select','',{name:'category'});
        for (const value of ['Bug','Suggestion','Incorrect data']) category.append(item('option',value));
        const type = item('label','Report type'); type.append(category);
        root.append(account);
        if(trusted)root.append(trustedControls());
        root.append(card('Send beta feedback',
          item('p','Leave out contact details and fishing coordinates.',{className:'note'}),
          form([type,field('What happened?','description',{rows:4,maxLength:1600})],'Send feedback',async (data,element) => {
            await rpc('beta_submit_feedback',{category:data.get('category'),description:data.get('description').trim()});
            element.reset();
            message('Feedback submitted.');
          })));
      }
    } catch {
      if (current === generation) root.replaceChildren(card('Account information unavailable',
        item('p','Reconnect and retry. Locally saved MarineCast data remains available.'),
        button('Retry',render),button('Sign out',signOut,'secondary')));
    } finally {
      if (current===generation) root.removeAttribute('aria-busy');
    }
  }

  async function processLink(url) {
    if (location.hash || location.search) history.replaceState(null,'',location.pathname);
    const fragment = new URLSearchParams(url.hash.slice(1));
    const query = url.searchParams;
    const value = name => fragment.get(name) ?? query.get(name);
    const flow = value('type') || query.get('flow');
    const token = flow==='invite'?fragment.get('token_hash'):value('token_hash');
    const access = fragment.get('access_token');
    const refresh = fragment.get('refresh_token');
    const code = value('code');
    const rejected = value('error') || value('error_code');
    if (ownerPage || (!rejected && !token && !access && !code && !['invite','recovery'].includes(flow))) {
      await render();
      return;
    }
    clear();
    const current = generation;
    passwordFlow = null;
    sessionStorage.removeItem(activationKey);
    async function verify() {
      try {
        if (rejected || !['invite','recovery'].includes(flow)) throw Error();
        let result;
        if (token) result = await baseAuth.verifyOtp({token_hash:token,type:flow});
        else if (access && refresh && fragment.get('type')==='recovery') {
          result = await baseAuth.setSession({access_token:access,refresh_token:refresh});
        } else if (code && flow==='recovery') result = await baseAuth.exchangeCodeForSession(code);
        else throw Error();
        const session = checked(result).session;
        const user = checked(await baseAuth.getUser()).user;
        if (current !== generation) return;
        if (!session?.user || user?.id!==session.user.id) throw Error();
        MarineWorkspace.revoke();
        auth=baseAuth;
        passwordFlow = {userId:user.id,type:flow};
        sessionStorage.setItem(activationKey,JSON.stringify(passwordFlow));
        broadcast();
        passwordScreen();
      } catch {
        if (current !== generation) return;
        if (flow==='invite') {
          signedOut();
          message('This invitation is invalid, expired, or already used. Sign in if you have a password, or ask the owner for a new invitation.',true);
        } else recoveryProblem();
      }
    }
    if(flow==='invite' && token && !rejected) {
      if(!config.invitationsEnabled || !simplified) {
        signedOut();
        message('Invitation activation is disabled on this site.',true);
        return;
      }
      root.replaceChildren(card('Activate your invitation',
        item('p','Continue to verify your invitation and choose a MarineCast password.'),
        button('Continue to password setup',verify),link('Back to sign-in','./beta-auth.html')));
      return;
    }
    await verify();
  }

  if(passwordFlow)auth=baseAuth;
  window.addEventListener('hashchange',() => {void processLink(new URL(location.href));});
  await processLink(initialLink);
  const lockMessages={
    'password-recovery':'Your account is signed in. If you reset your password, use the workspace recovery options below to reopen your saved records.',
    locked:'Your private workspace is locked. Reconnect and unlock it to continue.',
    expired:'Your session expired. Sign in again to access your private records.',
    switched:'The account changed in another tab. Sign in to reopen a private workspace.',
    suspended:'This account is suspended. Private records remain locked.',
    'signed-out':'The private workspace is locked on this device.'
  };
  if(Object.hasOwn(lockMessages,workspaceReason)) message(lockMessages[workspaceReason]);
})();
