import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createAccountHandler} from './cloudflare/_worker.js';

test('trusted browser stores encrypted refresh tokens, signs a 24-hour lease and revokes on logout',async()=>{
  const origin='https://beta.example.invalid';
  const userId='40000000-0000-4000-8000-000000000001';
  const authSession='50000000-0000-4000-8000-000000000001';
  const device='60000000-0000-4000-8000-000000000001';
  const keys=await crypto.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},true,['sign','verify']);
  const pub=await crypto.subtle.exportKey('jwk',keys.publicKey);
  const priv=await crypto.subtle.exportKey('jwk',keys.privateKey);
  const env={
    MARINECAST_ACCOUNT_ORIGIN:origin,MARINECAST_SUPABASE_URL:'https://db.example.invalid',
    MARINECAST_SUPABASE_PUBLIC_KEY:'sb_publishable_test',MARINECAST_SUPABASE_SERVICE_KEY:'sb_secret_test',
    MARINECAST_SESSION_KEY:Buffer.alloc(32,9).toString('base64url'),
    MARINECAST_LEASE_PRIVATE_JWK:JSON.stringify(priv),MARINECAST_LEASE_PUBLIC_JWK:JSON.stringify(pub)
  };
  let stored, enabled=true, owner=false, refreshes=0;
  const jwt=(expires)=>'header.'+Buffer.from(JSON.stringify({sub:userId,session_id:authSession,exp:expires})).toString('base64url')+'.signature';
  const provider=async(url,options)=>{
    const body=options.body?JSON.parse(options.body):{};
    if(url.includes('/auth/v1/token')){
      if(url.includes('refresh_token'))refreshes++;
      const exp=Math.floor(Date.now()/1000)+(refreshes?3600:70);
      return Response.json({access_token:jwt(exp),refresh_token:'synthetic-refresh-secret',user:{id:userId,email:'test@example.invalid'}});
    }
    if(url.endsWith('beta_membership'))return Response.json({active:enabled,owner});
    if(url.endsWith('beta_browser_store')){
      assert.equal(options.headers.apikey,'sb_secret_test');
      if(body.operation==='create'){
        assert.equal(body.payload.authSession,authSession);
        assert.equal(body.payload.sealed.includes('synthetic-refresh-secret'),false);
        stored={id:device,authSession,userId,cookie:body.cookie,sealed:body.payload.sealed,
          expiresAt:new Date(Date.now()+172800000).toISOString()};
      }
      if(stored?.cookie!==body.cookie)return Response.json(null);
      if(body.operation==='refresh')stored.sealed=body.payload.sealed;
      if(body.operation==='revoke'){stored=null;return Response.json({id:device});}
      return Response.json(stored);
    }
    throw Error(url);
  };
  const handler=createAccountHandler(env,provider);
  const run=(path,body={},cookie='',from=origin)=>handler(new Request(origin+'/api/marinecast-account/'+path,{
    method:'POST',headers:{Origin:from,'Content-Type':'application/json',Cookie:cookie},body:JSON.stringify(body)
  }));
  assert.equal((await run('login',{},'','https://other.example.invalid')).status,403);
  const login=await run('login',{email:'test@example.invalid',password:'synthetic-password'});
  assert.equal(login.status,200);
  const description=login.headers.get('Set-Cookie');
  for(const flag of ['__Host-marinecast-browser=','Secure','HttpOnly','SameSite=Strict','Path=/'])
    assert.ok(description.includes(flag));
  const cookie=description.split(';')[0];
  assert.equal('refresh_token' in (await login.json()).session,false);
  const restarted=await createAccountHandler(env,provider)(new Request(origin+'/api/marinecast-account/session',{
    method:'POST',headers:{Origin:origin,'Content-Type':'application/json',Cookie:cookie},body:'{}'
  }));
  assert.equal(restarted.status,200);
  assert.equal(refreshes,1);
  const lease=await (await run('lease',{},cookie)).json();
  const [payload,signature]=lease.token.split('.');
  assert.ok(await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},keys.publicKey,
    Buffer.from(signature,'base64url'),new TextEncoder().encode(payload)));
  const claims=JSON.parse(Buffer.from(payload,'base64url').toString());
  assert.equal(claims.sub,userId);
  assert.equal(claims.device,device);
  assert.equal(claims.aud,origin);
  assert.equal(claims.exp-claims.iat,86400);
  assert.equal('d' in lease.key,false);
  enabled=false;
  assert.equal((await run('session',{},cookie)).status,401);
  enabled=true;
  const logout=await run('logout',{},cookie);
  assert.match(logout.headers.get('Set-Cookie'),/Max-Age=0/);
  assert.equal((await run('session',{},cookie)).status,401);
  owner=true;
  assert.equal((await run('login',{email:'test@example.invalid',password:'synthetic-password'})).status,401);
});
