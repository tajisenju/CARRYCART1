'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

// Load the same classic scripts, in the same order, as the actual page.
const directory=path.join(__dirname,'../static');
const scripts=Array.from(fs.readFileSync(path.join(directory,'index.html'),'utf8').matchAll(/<script[^>]+src="\/static\/([^"?]+)(?:\?[^\"]*)?"/g),match=>match[1]);
function deferred(){let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};}
function harness(){
 const effects={requests:[],listeners:{},timers:[]},elements=new Map(),storage=new Map();
 const app={innerHTML:''},toast={textContent:'',style:{},classList:{add(){},remove(){}}};
 elements.set('#app',app);elements.set('#toast',toast);
 const document={visibilityState:'visible',activeElement:null,body:{classList:{toggle(){}}},documentElement:{style:{setProperty(){}}},
  querySelector:selector=>elements.get(selector)||null,querySelectorAll:()=>[],getElementById:id=>elements.get('#'+id)||null,
  addEventListener:(type,handler)=>{(effects.listeners[type]??=[]).push(handler);}};
 class FormDataStub{constructor(form){this.values=form.values||{};}get(key){return this.values[key]??null;}has(key){return Object.hasOwn(this.values,key);}}
 const ctx={effects,document,console,URL,URLSearchParams,AbortController,structuredClone,FormData:FormDataStub,File:class{},
  navigator:{userAgent:'RPF UI integration test'},location:{protocol:'http:'},window:{addEventListener(){},scrollTo(){},location:{href:'https://rpf.example/',search:''}},
  localStorage:{getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,value)},sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},
  confirm:()=>true,setInterval:()=>1,clearInterval(){},setTimeout:fn=>{effects.timers.push(fn);return effects.timers.length;},clearTimeout(){},
  fetch:async()=>{throw Error('Unexpected live network request in UI test');}};
 vm.createContext(ctx);
 for(const name of scripts){const source=fs.readFileSync(path.join(directory,name),'utf8').replace(/\nstartApp\(\);\s*$/,'\n');vm.runInContext(source,ctx,{filename:name});}
 vm.runInContext(`api=async(url,options={})=>{effects.requests.push({url,options});return effects.reply?effects.reply(url,options):{};};
  globalThis.subject={S,render,handleAction,handleForm,cartQty,rpfShellAction,rpfExtraModal,rpfIcon,rpfInvalidateCouponPreview};`,ctx);
 const subject=ctx.subject;
 subject.S.user={id:5,name:'Test Customer',role:'customer'};subject.S.view='home';subject.S.cart={7:2};
 subject.S.products=[{id:7,title:'Actual meal',description:'Listed item',category:'Chicken',owner_label:'Actual Kitchen',price_jmd:1000,stock:5}];
 return {...subject,effects,elements,document,app,storage};
}
const couponSelector='form[data-form="checkout"] [name="coupon_code"]';
function checkout(h,code='SAVE10'){
 const field={value:code,isConnected:true,closest:()=>({dataset:{form:'checkout'}})},status={textContent:'',isConnected:true};
 h.elements.set(couponSelector,field);h.elements.set('#rpf-coupon-status',status);h.S.modal={type:'checkout'};
 return {field,status};
}
const apply=h=>h.rpfShellAction({dataset:{action:'rpf-apply-coupon'}});
const preview=(code='SAVE10',discount=200)=>({code,subtotal_jmd:2000,discount_jmd:discount});

test('all four page scripts render guest auth, live customer data and Owner workspace together',async()=>{
 for(const helper of ['rpf-shell.js','rpf-storefront.js','rpf-owner.js']){assert.ok(scripts.includes(helper));assert.ok(scripts.indexOf(helper)<scripts.indexOf('app.js'),'Page helpers must load before the app starts');}
 const h=harness();h.S.user=null;h.S.view='auth';h.S.authRole='owner';h.render();
 assert.match(h.app.innerHTML,/Owner Sign In/);assert.match(h.app.innerHTML,/name="code"/);assert.doesNotMatch(h.app.innerHTML,/name="email"|name="password"/);
 await h.handleAction({dataset:{action:'auth-role',role:'customer'}});assert.match(h.app.innerHTML,/name="email"/);assert.match(h.app.innerHTML,/name="password"/);
 await h.handleAction({dataset:{action:'signup'}});assert.match(h.app.innerHTML,/Create Customer Account/);assert.match(h.app.innerHTML,/name="name"/);
 h.S.user={id:5,name:'Test Customer',role:'customer'};h.S.view='home';h.S.modal=null;h.render();
 assert.match(h.app.innerHTML,/Actual Kitchen/);assert.match(h.app.innerHTML,/Actual meal/);assert.doesNotMatch(h.app.innerHTML,/2181 Lakeview|RPF Grill|20–35 min/);
 h.S.user={id:1,name:'Actual Owner',role:'owner'};h.S.view='studio';h.render();assert.match(h.app.innerHTML,/Owner Dashboard/);assert.match(h.app.innerHTML,/Actual Owner/);
});

test('original design logos replace the legacy square mark without deleting custom branding',()=>{
 const h=harness(),saved='/media/public/'+('e'.repeat(40))+'.png';h.S.settings.logo_url=saved;
 h.S.user=null;h.S.view='auth';h.render();assert.match(h.app.innerHTML,/rpf-auth-logo\.png/);assert.match(h.app.innerHTML,/rpf-auth-header-logo\.png/);
 h.S.user={id:5,role:'customer'};h.S.view='home';h.render();assert.match(h.app.innerHTML,/rpf-wordmark\.png/);
 h.S.user={id:1,name:'Owner',role:'owner'};h.S.view='studio';h.render();assert.match(h.app.innerHTML,/rpf-owner-logo\.png/);
 h.S.settings.use_original_design_logos=false;h.render();assert.ok(h.app.innerHTML.includes(saved));assert.equal(h.S.settings.logo_url,saved);
});

test('the live storefront shows published photo positions without publishing or changing an Owner draft',()=>{
 const h=harness(),first='/media/public/'+('a'.repeat(40))+'.png',second='/media/public/'+('b'.repeat(40))+'.jpg',draft='/media/public/'+('c'.repeat(40))+'.png';
 h.S.settings.photo_layout=[{url:first,x:12.5,y:18,w:35},{url:second,x:62,y:4,w:28}];
 h.S.photoDraft=[{url:draft,x:0,y:0,w:100}];const saved=JSON.stringify(h.S.settings.photo_layout),unsaved=JSON.stringify(h.S.photoDraft);
 h.render();assert.match(h.app.innerHTML,/class="rpf-hero-photo-layout"/);assert.ok(h.app.innerHTML.includes(first));assert.ok(h.app.innerHTML.includes(second));
 assert.match(h.app.innerHTML,/left:12\.5%;top:18%;width:35%/);assert.match(h.app.innerHTML,/left:62%;top:4%;width:28%/);assert.ok(!h.app.innerHTML.includes(draft));
 assert.equal(JSON.stringify(h.S.settings.photo_layout),saved);assert.equal(JSON.stringify(h.S.photoDraft),unsaved);
});

test('clearing the published collage restores the default hero and keeps a saved cover working',()=>{
 const h=harness(),photo='/media/public/'+('a'.repeat(40))+'.png',cover='/media/public/'+('d'.repeat(40))+'.jpg';
 h.S.settings.cover_url=cover;h.S.settings.photo_layout=[{url:photo,x:0,y:0,w:100}];h.render();assert.ok(h.app.innerHTML.includes(photo));
 h.S.settings.photo_layout=[];h.S.photoDraft=[{url:photo,x:0,y:0,w:100}];h.render();
 assert.doesNotMatch(h.app.innerHTML,/class="rpf-hero-photo-layout"/);assert.ok(!h.app.innerHTML.includes(photo));assert.ok(h.app.innerHTML.includes("--rpf-cover:url('"+cover+"')"));
 assert.match(h.app.innerHTML,/class="rpf-food-hero"/);assert.match(h.app.innerHTML,/Food You Love/);
});

test('password visibility changes only the field in the clicked form',async()=>{
 const h=harness(),background={type:'password'},field={type:'password'},labels=[];
 h.elements.set('#rpf-password',background);
 const button={dataset:{action:'rpf-password'},closest:()=>({querySelector:()=>field}),setAttribute:(name,value)=>labels.push([name,value])};
 await h.rpfShellAction(button);assert.equal(field.type,'text');assert.equal(background.type,'password');assert.equal(labels.at(-1)[1],'Hide password');
 await h.rpfShellAction(button);assert.equal(field.type,'password');assert.equal(labels.at(-1)[1],'Show password');
});

test('Owner contact navigation closes its dialog, including an already-open Settings page',async()=>{
 const h=harness();h.S.user={id:1,name:'Actual Owner',role:'owner'};h.S.view='studio';h.S.ownerTab='overview';h.S.modal={type:'rpf-contact'};
 await h.handleAction({dataset:{action:'owner-tab',tab:'settings'}});assert.equal(h.S.ownerTab,'settings');assert.equal(h.S.modal,null);
 h.S.modal={type:'rpf-contact'};h.S.ownerFormDirty=true;
 await h.handleAction({dataset:{action:'owner-tab',tab:'settings'}});assert.equal(h.S.modal,null);assert.equal(h.S.ownerFormDirty,true,'Closing a dialog on the same Settings page must keep its unsaved draft');
});

test('Apply previews the actual cart through the validation API and leaves order creation to checkout',async()=>{
 const h=harness(),{status}=checkout(h);h.effects.reply=()=>preview();await apply(h);
 assert.equal(h.S.couponPreview.discount_jmd,200);assert.match(status.textContent,/SAVE10 applied/);
 assert.equal(h.effects.requests.length,1);assert.equal(h.effects.requests[0].url,'/api/coupons/validate');
 assert.deepEqual(JSON.parse(JSON.stringify(h.effects.requests[0].options.data)),{code:'SAVE10',items:[{product_id:7,quantity:2}]});
});

test('a coupon reply after checkout closes cannot apply state or touch a removed status element',async()=>{
 const h=harness(),{field}=checkout(h),pending=deferred();h.effects.reply=()=>pending.promise;const operation=apply(h);
 field.isConnected=false;h.elements.delete(couponSelector);h.elements.delete('#rpf-coupon-status');h.S.modal=null;
 pending.resolve(preview());await operation;assert.equal(h.S.couponPreview,null);
});

test('changing the coupon code, cart or account while validation is pending rejects the stale reply',async()=>{
 const changes=[(h,field)=>{field.value='OTHER';},h=>{h.S.cart[7]=3;},h=>{h.S.user={id:6,role:'customer'};},h=>{h.S.user.demo=true;}];
 for(const change of changes){const h=harness(),{field}=checkout(h),pending=deferred();h.effects.reply=()=>pending.promise;const operation=apply(h);change(h,field);pending.resolve(preview());await operation;assert.equal(h.S.couponPreview,null);}
});

test('the newest coupon check wins when responses finish out of order',async()=>{
 const h=harness(),{field,status}=checkout(h),first=deferred(),second=deferred();let count=0;h.effects.reply=()=>++count===1?first.promise:second.promise;
 const oldOperation=apply(h);field.value='NEW20';const newOperation=apply(h);second.resolve(preview('NEW20',400));await newOperation;first.resolve(preview());await oldOperation;
 assert.equal(h.S.couponPreview.code,'NEW20');assert.match(status.textContent,/NEW20 applied/);assert.doesNotMatch(status.textContent,/SAVE10 applied/);
});

test('an obsolete coupon failure is silent after checkout is replaced',async()=>{
 const h=harness();checkout(h);const pending=deferred();h.effects.reply=()=>pending.promise;const operation=apply(h);
 checkout(h,'NEW20');pending.reject(Error('Old request failed'));await assert.doesNotReject(operation);assert.equal(h.S.couponPreview,null);
});

test('a current invalid coupon clears its preview and keeps the server error visible',async()=>{
 const h=harness(),{status}=checkout(h);h.S.couponPreview=preview('OLD');h.effects.reply=()=>{throw Error('This coupon is not available.');};
 await assert.rejects(apply(h),/not available/);assert.equal(h.S.couponPreview,null);assert.match(status.textContent,/not available/);
});

test('explicit invalidation cancels a pending check and clears an applied preview',async()=>{
 const h=harness(),{status}=checkout(h),pending=deferred();h.effects.reply=()=>pending.promise;const operation=apply(h);
 h.rpfInvalidateCouponPreview();pending.resolve(preview());await operation;assert.equal(h.S.couponPreview,null);assert.equal(status.textContent,'');
 h.effects.reply=()=>preview();await apply(h);assert.ok(h.S.couponPreview);h.rpfInvalidateCouponPreview();assert.equal(h.S.couponPreview,null);
});

test('cart changes and coupon typing invalidate previews through the integrated page handlers',async()=>{
 const h=harness(),{field,status}=checkout(h);h.effects.reply=()=>preview();await apply(h);assert.ok(h.S.couponPreview);
 h.cartQty(7,1);assert.equal(h.S.couponPreview,null);
 h.S.cart[7]=2;await apply(h);field.value='NEW20';field.id='rpf-checkout-coupon';field.name='coupon_code';field.dataset={};
 for(const listener of h.effects.listeners.input||[])listener({target:field});
 assert.equal(h.S.couponPreview,null);assert.doesNotMatch(status.textContent,/SAVE10 applied/);
});

test('contact links encode the address as mailto data and directional icons have real paths',()=>{
 const h=harness();h.S.settings.business_contact_email='person+orders@example.test';const contact=h.rpfExtraModal({type:'rpf-contact'});
 const href=contact.body.match(/href="mailto:([^\"]+)"/)[1];assert.equal(decodeURIComponent(href),'person+orders@example.test');assert.ok(href.includes('%2B'));
 assert.notEqual(h.rpfIcon('arrow-right'),h.rpfIcon('dashboard'));assert.notEqual(h.rpfIcon('chevron-down'),h.rpfIcon('dashboard'));
 assert.equal(h.rpfIcon('chevron-right'),h.rpfIcon('chevron'));assert.equal(h.rpfIcon('utensils'),h.rpfIcon('menu'));
});
