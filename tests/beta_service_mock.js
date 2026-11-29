(() => {
  const key = 'marinecast-beta-session';
  const ok = data => ({data,error:null});
  const fail = message => ({data:null,error:{message}});
  const read = () => JSON.parse(sessionStorage.getItem(key) || 'null');
  const set = (email,aal='aal1') => {
    const user = {id:email,email};
    const session = {user,aal,expires_at:Math.floor(Date.now()/1000)+3600};
    sessionStorage.setItem(key,JSON.stringify(session));
    return session;
  };
  const rows = [
    {user_id:'tester',email:'tester@example.invalid',state:'Active',pro_granted:false,expires_at:null},
    {user_id:'pending',email:'pending@example.invalid',state:'Pending',pro_granted:false,expires_at:null}
  ];
  const invitations = [];
  const photos = [
    {id:'old-photo',species:'blue rockfish',photographer:'Synthetic photographer',license:'CC0',object_name:'old.jpg',published:false},
    {id:'current-photo',species:'blue rockfish',photographer:'Synthetic photographer',license:'CC0',object_name:'current.jpg',source_url:'https://example.invalid/photo',published:true}
  ];
  const audit = [{id:1,actor:'owner',action:'publish-photo',target:'old-photo',created_at:'2026-11-28T12:00Z'}];
  const feedback = [{category:'Suggestion',description:'Synthetic feedback about forecast readability.',created_at:'2026-11-28T12:00Z'}];
  const current = () => {
    const session = read();
    const owner = session?.user.email === 'owner@example.invalid';
    return {session,owner,ownerMfa:owner && session.aal==='aal2'};
  };
  const factors = () => JSON.parse(sessionStorage.getItem('test-factors') ||
    '[{"id":"totp","factor_type":"totp","status":"verified"}]');
  const saveFactors = value => sessionStorage.setItem('test-factors',JSON.stringify(value));
  window.syntheticCalls = [];
  window.supabase = {createClient: () => ({
    auth:{
      getSession:async () => ok({session:read()}),
      getUser:async () => ok({user:read()?.user}),
      signInWithPassword:async ({email,password}) => password === (sessionStorage.getItem('synthetic-signin-password')||'synthetic-password') ? ok({session:set(email)}) : fail('Denied'),
      signOut:async () => {sessionStorage.removeItem(key);return ok(null);},
      verifyOtp:async ({token_hash,type}) => {
        window.syntheticCalls.push(type);
        if(type==='invite'&&token_hash==='synthetic-valid') {
          if(sessionStorage.getItem('synthetic-invite-used'))return fail('Expired');
          sessionStorage.setItem('synthetic-invite-used','yes');
        }
        return token_hash==='synthetic-valid' ? ok({session:set(sessionStorage.getItem('synthetic-recovery-account')||'invited@example.invalid')}) : fail('Expired');
      },
      resetPasswordForEmail:async (_email,{redirectTo}) => {
        window.syntheticCalls.push('recovery-request',redirectTo);
        return ok(null);
      },
      setSession:async ({access_token,refresh_token}) => access_token==='synthetic-access' &&
        refresh_token==='synthetic-refresh' ? ok({session:set('invited@example.invalid')}) : fail('Expired'),
      updateUser:async ({password}) => {
        window.syntheticCalls.push('password-save');
        sessionStorage.setItem('synthetic-signin-password',password);
        return ok({user:read().user});
      },
      mfa:{
        listFactors:async () => ok({all:factors(),totp:factors().filter(factor=>factor.status==='verified')}),
        getAuthenticatorAssuranceLevel:async () => ok({currentLevel:read().aal}),
        enroll:async () => {
          const factor={id:'replacement',factor_type:'totp',status:'unverified'};
          saveFactors([...factors(),factor]);
          return ok({...factor,totp:{secret:'SYNTHETIC-SETUP-KEY'}});
        },
        unenroll:async ({factorId}) => {
          if (factors().find(factor=>factor.id===factorId)?.status==='verified') throw Error('Verified factor deletion attempted');
          window.syntheticCalls.push('unenroll:'+factorId);
          saveFactors(factors().filter(factor=>factor.id!==factorId));
          return ok({});
        },
        challengeAndVerify:async ({code,factorId}) => {
          if (code!=='123456'||!factors().some(factor=>factor.id===factorId)) return fail('Code invalid');
          saveFactors(factors().map(factor=>factor.id===factorId?{...factor,status:'verified'}:factor));
          return ok(set(read().user.email,'aal2'));
        }
      }
    },
    rpc:async (name,args={}) => {
      window.syntheticCalls.push(name);
      const {session,owner,ownerMfa} = current();
      if (name==='beta_save_backup') return ok(await window.syntheticBackup?.('save',session.user.id,args));
      if (name==='beta_membership') return ok({active:Boolean(session)&&sessionStorage.getItem('test-suspended')!=='yes',pro:session?.user.email==='pro@example.invalid',owner,ownerMfa});
      if (name==='beta_submit_feedback') return session?ok(null):fail('Access denied');
      if (name==='beta_photo_catalog' && !args.include_drafts) return ok(photos.filter(photo=>photo.published));
      if (!ownerMfa) return fail('Owner MFA required');
      if (name==='beta_owner_invitations') return ok(invitations);
      if (name==='beta_owner_summary') return ok({accounts:1,testers:1,pending:1,pro:rows.filter(row=>row.pro_granted).length});
      if (name==='beta_owner_directory') return ok(rows);
      if (name==='beta_owner_feedback') return ok(feedback);
      if (name==='beta_owner_audit') return ok(audit);
      if (name==='beta_photo_catalog') return ok(photos);
      if (name==='beta_owner_change') {
        const row = rows.find(row=>row.user_id===args.target);
        if (args.action==='grant-pro') {row.pro_granted=true;row.expires_at=args.expiration;}
        if (args.action==='revoke-pro') row.pro_granted=false;
        if (args.action==='suspend') row.state='Suspended';
        if (args.action==='reinstate') row.state='Active';
      } else if (name==='beta_photo_stage') {
        photos.push({id:'new-photo',species:args.species,photographer:args.photographer,license:args.license,object_name:args.object_name,published:false});
      } else if (name==='beta_photo_publish') {
        const selected = photos.find(photo=>photo.id===args.photo);
        for (const photo of photos.filter(photo=>photo.species.toLowerCase()===selected.species.toLowerCase())) photo.published=photo===selected;
        audit.push({actor:'owner',action:args.action,target:args.photo,created_at:'2026-11-28T13:00Z'});
      }
      return ok(null);
    },
    from:()=>({select:()=>{
      const maybeSingle=async()=>ok((await window.syntheticBackup?.('read',read().user.id,{}))??null);
      return {maybeSingle,eq:(_column,id)=>({maybeSingle:async()=>{
        if(read()?.user.id!==id) return fail('Access denied');
        const result=await maybeSingle();
        if(result.data)result.data={user_id:id,...result.data};
        return result;
      }})};
    }}),
    storage:{from:()=>({
      upload:async () => current().ownerMfa ? ok(null):fail('Forbidden'),
      createSignedUrl:async () => ok({signedUrl:'https://supabase.example.invalid/sample.jpg'}),
      createSignedUrls:async paths => ok(paths.map(path=>({path,signedUrl:'https://supabase.example.invalid/sample.jpg'})))
    })},
    functions:{invoke:async (_name,{body}) => {
      if(!current().ownerMfa)return fail('Owner MFA required');
      window.syntheticCalls.push(body);
      if(body.action==='send')invitations.push({email:body.email,state:'Pending',membership:body.membership,membership_expires_at:body.expiration});
      return ok({code:'submitted'});
    }}
  })};
})();
