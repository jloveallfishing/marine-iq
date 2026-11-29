const encoder = new TextEncoder();
const decoder = new TextDecoder();
const cookieName = '__Host-marinecast-browser';
const lifetime = 30 * 86400;
const encode = bytes => btoa(String.fromCharCode(...bytes)).replace(/=/g,'').replace(/\+/g,'-').replace(/\//g,'_');
const decode = text => Uint8Array.from(atob(text.replace(/-/g,'+').replace(/_/g,'/')),ch=>ch.charCodeAt(0));
const random = n => crypto.getRandomValues(new Uint8Array(n));
const uuid = /^[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}$/i;

function reply(data,status=200,cookie) {
  const headers = {'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'};
  if(cookie!==undefined) headers['Set-Cookie']=
    cookieName+'='+cookie+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age='+(cookie?lifetime:0);
  return Response.json(data,{status,headers});
}
function sessionClaims(session) {
  const claims=JSON.parse(decoder.decode(decode(session.access_token.split('.')[1])));
  if(!uuid.test(claims.session_id)||!uuid.test(claims.sub)||claims.sub!==session.user?.id ||
    !Number.isFinite(claims.exp)||claims.exp<=Date.now()/1000)throw Error('Invalid auth session');
  return claims;
}
export function createAccountHandler(env, call=fetch) {
  const origin = env.MARINECAST_ACCOUNT_ORIGIN;
  const supabase = env.MARINECAST_SUPABASE_URL;
  const publicKey = env.MARINECAST_SUPABASE_PUBLIC_KEY;
  const serviceKey = env.MARINECAST_SUPABASE_SERVICE_KEY;
  const ready=()=>Boolean(origin&&supabase&&publicKey&&serviceKey&&env.MARINECAST_SESSION_KEY&&
    env.MARINECAST_LEASE_PRIVATE_JWK&&env.MARINECAST_LEASE_PUBLIC_JWK);
  async function api(path,body,token=publicKey,key=publicKey) {
    const headers={apikey:key,'Content-Type':'application/json'};
    if(token!==publicKey&&!token.startsWith('sb_secret_'))headers.Authorization='Bearer '+token;
    const response=await call(supabase+path,{
      method:'POST',headers,
      body:JSON.stringify(body)
    });
    if(!response.ok) {
      const error=Error('Account provider rejected request');
      error.status=response.status;
      throw error;
    }
    return response.json();
  }
  const store=(operation,cookie,payload={})=>api('/rest/v1/rpc/beta_browser_store',
    {operation,cookie,payload},serviceKey,serviceKey);
  const hash=async cookie=>encode(new Uint8Array(await crypto.subtle.digest('SHA-256',encoder.encode(cookie))));
  async function key() {
    const bytes=decode(env.MARINECAST_SESSION_KEY);
    if(bytes.length!==32)throw Error('Invalid session key');
    return crypto.subtle.importKey('raw',bytes,'AES-GCM',false,['encrypt','decrypt']);
  }
  async function seal(value,binding) {
    const iv=random(12);
    const bytes=encoder.encode(JSON.stringify({...access(value),refresh_token:value.refresh_token}));
    // Chunk encoding below is only used for ciphertext, never for browser access.
    const cipher=new Uint8Array(await crypto.subtle.encrypt({
      name:'AES-GCM',iv,additionalData:encoder.encode(binding)
    },await key(),bytes));
    return encode(iv)+'.'+encode(cipher);
  }
  async function unseal(value,binding) {
    const [iv,cipher]=value.split('.');
    const bytes=await crypto.subtle.decrypt({
      name:'AES-GCM',iv:decode(iv),additionalData:encoder.encode(binding)
    },await key(),decode(cipher));
    return JSON.parse(decoder.decode(bytes));
  }
  async function checkedSession(session) {
    const claims=sessionClaims(session);
    session.expires_at=claims.exp;
    const member=await api('/rest/v1/rpc/beta_membership',{},session.access_token);
    if(!member.active||member.owner) {
      const error=Error('This account cannot use a trusted browser');
      error.status=403;
      throw error;
    }
    return claims;
  }
  async function current(binding) {
    let row=await store('read',binding);
    if(!row)return null;
    let session=await unseal(row.sealed,binding);
    if(!Number.isFinite(session.expires_at)||session.expires_at*1000<=Date.now()+90000) {
      const fresh=await api('/auth/v1/token?grant_type=refresh_token',{refresh_token:session.refresh_token});
      const claims=await checkedSession(fresh);
      if(claims.session_id!==row.authSession||claims.sub!==row.userId)throw Error('Account changed');
      const updated=await store('refresh',binding,{previous:row.sealed,sealed:await seal(fresh,binding)});
      row=updated||await store('read',binding);
      if(!row)return null;
      session=updated?fresh:await unseal(row.sealed,binding);
    }
    const claims=await checkedSession(session);
    if(claims.session_id!==row.authSession||claims.sub!==row.userId)throw Error('Account changed');
    return {row,session};
  }
  function access(session) {
    return {access_token:session.access_token,expires_at:session.expires_at,user:{id:session.user.id,email:session.user.email}};
  }
  async function issueLease(row) {
    const iat=Math.floor(Date.now()/1000);
    const exp=iat+86400;
    if(exp>Math.floor(Date.parse(row.expiresAt)/1000)) {
      const error=Error('Trust this browser again before preparing a full 24-hour trip.');
      error.status=409;
      throw error;
    }
    const message=encode(encoder.encode(JSON.stringify({v:1,sub:row.userId,device:row.id,aud:origin,iat,exp})));
    const privateKey=await crypto.subtle.importKey('jwk',JSON.parse(env.MARINECAST_LEASE_PRIVATE_JWK),
      {name:'ECDSA',namedCurve:'P-256'},false,['sign']);
    const signature=await crypto.subtle.sign({name:'ECDSA',hash:'SHA-256'},privateKey,encoder.encode(message));
    const {kty,crv,x,y}=JSON.parse(env.MARINECAST_LEASE_PUBLIC_JWK);
    return {token:message+'.'+encode(new Uint8Array(signature)),key:{kty,crv,x,y}};
  }

  return async request=>{
    const url=new URL(request.url);
    if(!ready())return reply({error:'Trusted browsers are unavailable.'},503);
    if(request.method!=='POST'||url.origin!==origin||request.headers.get('Origin')!==origin||
      !request.headers.get('Content-Type')?.startsWith('application/json')) return reply({error:'Request denied.'},403);
    const presented=(request.headers.get('Cookie')||'').split(';').map(part=>part.trim())
      .find(part=>part.startsWith(cookieName+'='))?.slice(cookieName.length+1);
    const binding=presented&&/^[\w-]{43}$/.test(presented)?await hash(presented):null;
    try {
      const action=url.pathname.split('/').at(-1);
      if(action==='login') {
        const length=Number(request.headers.get('Content-Length')||0);
        if(length>4096)return reply({error:'Invalid sign-in request.'},400);
        const raw=await request.text();
        if(raw.length>4096)return reply({error:'Invalid sign-in request.'},400);
        const {email,password,label}=JSON.parse(raw);
        if(typeof email!=='string'||email.length>254||typeof password!=='string'||password.length>128) {
          return reply({error:'Invalid sign-in request.'},400);
        }
        const session=await api('/auth/v1/token?grant_type=password',{email,password});
        const claims=await checkedSession(session);
        const cookie=encode(random(32));
        const identity=await hash(cookie);
        const row=await store('create',identity,{userId:claims.sub,authSession:claims.session_id,
          sealed:await seal(session,identity),label:typeof label==='string'&&label.trim()?label.trim().slice(0,80):'Trusted browser'});
        if(!row)return reply({error:'This account cannot use a trusted browser.'},403);
        if(binding) try {await store('revoke',binding);} catch {await store('revoke',identity);throw Error('Browser change failed');}
        return reply({session:access(session),device:row.id},200,cookie);
      }
      if(action==='logout'){
        if(binding)await store('revoke',binding);
        return reply({signedOut:true},200,'');
      }
      if(!['session','lease','verify-password'].includes(action))return reply({error:'Not found.'},404);
      if(!binding)return reply({error:'Sign in again.'},401,'');
      const selected=await current(binding);
      if(!selected)return reply({error:'Sign in again.'},401,'');
      const {row,session}=selected;
      if(action==='lease')return reply(await issueLease(row));
      if(action==='verify-password') {
        const raw=await request.text();
        if(raw.length>4096)return reply({error:'Invalid password request.'},400);
        const {password}=JSON.parse(raw);
        if(typeof password!=='string'||password.length>128)return reply({error:'Invalid password request.'},400);
        const verified=await api('/auth/v1/token?grant_type=password',{email:session.user.email,password});
        const claims=sessionClaims(verified);
        const closed=await call(supabase+'/auth/v1/logout?scope=local',{
          method:'POST',headers:{apikey:publicKey,Authorization:'Bearer '+verified.access_token}
        });
        if(!closed.ok||claims.sub!==row.userId)return reply({error:'Password could not be verified.'},401);
        return reply({verified:true});
      }
      return reply({session:access(session),device:row.id});
    } catch(error) {
      if(error.status===409)return reply({error:error.message},409);
      if(error.status===429)return reply({error:'Too many requests. Try again shortly.'},429);
      if([400,401,403].includes(error.status))return reply({error:'Access could not be verified. Sign in again.'},401);
      return reply({error:'Account service unavailable. Try again.'},503);
    }
  };
}

export default {
  fetch(request,env) {
    const url=new URL(request.url);
    if(url.pathname.startsWith('/api/marinecast-account/')) return createAccountHandler(env)(request);
    return env.ASSETS.fetch(request);
  }
};
