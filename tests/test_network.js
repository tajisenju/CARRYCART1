'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../static/app.js'),'utf8').split('function img(p)')[0];
function harness(fetch,userAgent=''){
 const saved=new Map();let destination=null;
 const ctx={fetch,AbortController,URL,Date,console,navigator:{userAgent},document:{querySelector:()=>null},render:()=>{},confirm:()=>true,window:{location:{href:'https://example.test/?owner=1',replace:v=>{destination=v;}}},sessionStorage:{setItem:(k,v)=>saved.set(k,v)},setTimeout:(f,n)=>{if(n<2000)queueMicrotask(f);return 1;},clearTimeout:()=>{}};
 vm.createContext(ctx);vm.runInContext(source+'\nglobalThis.subject={api,S,appUpdate,checkAppUpdates,refreshAppScreens,appUpdatesPanel};',ctx);
 return {...ctx.subject,saved,destination:()=>destination};
}
const json=(body,status=200)=>new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json'}});
test('temporary GET connection loss retries with first-party credentials and fresh requests',async()=>{
 let calls=0;const h=harness(async(path,opts)=>{calls++;assert.equal(opts.credentials,'same-origin');assert.equal(opts.cache,'no-store');if(calls<3)throw TypeError('Failed to fetch');return json({ok:true});});
 assert.equal((await h.api('/api/me')).ok,true);assert.equal(calls,3);
});
test('interrupted writes are never retried and explain uncertain outcome',async()=>{
 let calls=0;const h=harness(async(path,opts)=>{calls++;assert.equal(opts.headers['X-CSRF-Token'],'secret');throw TypeError('Lost response');});h.S.csrf='secret';
 await assert.rejects(h.api('/api/orders',{method:'POST',data:{items:[]}}),/may have been saved/);assert.equal(calls,1);
});
test('proxy failures retry only reads; API authorization and CSRF errors retain their message',async()=>{
 let calls=0;const h=harness(async()=>++calls<3?new Response('Proxy unavailable',{status:503}):json({ok:true}));assert.equal((await h.api('/api/config')).ok,true);assert.equal(calls,3);
 calls=0;const denied=harness(async()=>{calls++;return json({error:'Please refresh and try again.'},403);});await assert.rejects(denied.api('/api/orders',{method:'POST',data:{}}),/Please refresh/);assert.equal(calls,1);
});
test('captive portal HTML and timeouts produce useful errors',async()=>{
 const h=harness(async()=>new Response('<html>Wi-Fi sign in</html>',{headers:{'Content-Type':'text/html'}}));await assert.rejects(h.api('/api/me'),/Wi-Fi needs a sign-in/);
 const t=harness(async()=>{const e=Error('aborted');e.name='AbortError';throw e;});await assert.rejects(t.api('/api/me'),/took too long/);
});
test('body read interruptions recover for GET and never duplicate POST',async()=>{
 let calls=0;const h=harness(async()=>{calls++;return calls===1?{ok:true,headers:new Headers({'content-type':'application/json'}),json:async()=>{throw TypeError('body interrupted');}}:json({ok:true});});assert.equal((await h.api('/api/me')).ok,true);assert.equal(calls,2);
});
const meta={version_code:4,version_name:'1.3.0',apk_url:'/static/RPF-EATS-Android-Test.apk',sha256:'a'.repeat(64)};
test('Settings detects native updates and rejects redirected or malformed metadata',async()=>{
 const old=harness(async()=>json(meta),'Mozilla RpfEatsAndroid/1.2.0 (3)');await old.checkAppUpdates();assert.match(old.appUpdatesPanel(),/Install Android update/);assert.match(old.appUpdatesPanel(),/\.apk\?v=4&amp;build=aaaaaaaaaaaa/);
 const current=harness(async()=>json(meta),'Mozilla RpfEatsAndroid/1.3.0 (4)');await current.checkAppUpdates();assert.match(current.appUpdate.message,/up to date/);assert.doesNotMatch(current.appUpdatesPanel(),/Install Android update/);
 const bad=harness(async()=>json({...meta,apk_url:'https://evil.test/app.apk'}));await bad.checkAppUpdates();assert.equal(bad.appUpdate.meta,null);assert.match(bad.appUpdate.message,/unavailable/);
});
test('screen update preserves the user basket and owner URL without clearing cookies',async()=>{
 const h=harness(async()=>json({}));h.S.user={id:7};h.S.cart={3:2};await h.refreshAppScreens();assert.equal(JSON.parse(h.saved.get('rpf-refresh-cart')).cart['3'],2);assert.match(h.destination(),/owner=1/);assert.match(h.destination(),/app_update=/);
});
