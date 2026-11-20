'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const source=fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8').replace(/\nstartApp\(\);\s*$/,'\n');

function harness(){
 const effects={renders:0,toasts:[],requests:[],reloads:0,cleared:[],timers:[],listeners:{},geoError:null};
 const elements=new Map();
 const document={visibilityState:'visible',activeElement:null,querySelector:selector=>elements.get(selector)||effects.querySelector?.(selector)||null,querySelectorAll:()=>[],getElementById:id=>elements.get('#'+id)||null,addEventListener:(type,handler)=>{(effects.listeners[type]??=[]).push(handler);}};
 class FormDataStub{
  constructor(form){this.values=form.values||{};}
  get(key){return Object.hasOwn(this.values,key)?this.values[key]:null;}
  has(key){return Object.hasOwn(this.values,key);}
 }
 const ctx={effects,document,FormData:FormDataStub,File:class{},URL,URLSearchParams,AbortController,structuredClone,console,
  navigator:{userAgent:'UI-test',geolocation:{watchPosition:(success,error)=>{effects.geoError=error;return 77;},clearWatch:id=>effects.cleared.push(id)}},
  location:{protocol:'http:'},window:{addEventListener:()=>{},scrollTo:()=>{},location:{href:'https://shop.example/',search:''}},
  sessionStorage:{getItem:()=>null,setItem:()=>{},removeItem:()=>{}},confirm:()=>true,
  setInterval:()=>1,clearInterval:()=>{},setTimeout:callback=>{effects.timers.push(callback);return effects.timers.length;},clearTimeout:()=>{},fetch:async()=>{throw Error('Unexpected browser request');}};
 vm.createContext(ctx);
 vm.runInContext(source+`
  render=()=>{effects.renders++;};
  toast=(message,bad=false)=>effects.toasts.push({message,bad});
  after=async(message)=>effects.toasts.push({message,bad:false});
  reloadData=async()=>{effects.reloads++;};
  api=async(path,options={})=>{effects.requests.push({path,options});return effects.reply?effects.reply(path,options):{};};
  globalThis.subject={S,cartQty,handleAction,handleForm,gpsToggle,productCard,shopBanner,open,close,
  markOwnerFormDirty:(target)=>markOwnerFormDirty(target),focusModal:()=>focusModal(),trapModalFocus:(event)=>trapModalFocus(event),
   pollOwnerOverview:()=>pollOwnerOverview(),pollOrders:()=>pollOrders()};
 `,ctx);
 return {...ctx.subject,effects,document,elements,flushTimers:()=>{for(const callback of effects.timers.splice(0))callback();}};
}

const product={id:7,title:'Market Mango',description:'Fresh local fruit',category:'Produce',owner_label:'Local seller',price_jmd:150,stock:3,active:1,image_url:''};

test('basket reports stock and per-product limits without inventing an addition',()=>{
 const h=harness();h.S.products=[{...product}];
 let result=h.cartQty(7,1);assert.equal(result.changed,true);assert.equal(h.S.cart[7],1);
 h.S.cart[7]=3;result=h.cartQty(7,1);assert.equal(result.changed,false);assert.equal(h.S.cart[7],3);assert.match(result.message,/stock|available|limit|maximum/i);
 h.S.products[0].stock=100;h.S.cart[7]=25;result=h.cartQty(7,1);assert.equal(result.changed,false);assert.equal(h.S.cart[7],25);assert.match(result.message,/25|limit|maximum/i);
});

test('basket removal and unavailable products preserve unrelated items',()=>{
 const h=harness();h.S.products=[{...product}];h.S.cart={7:1,9:2};
 assert.equal(h.cartQty(7,-1).changed,true);assert.equal(h.S.cart[7],undefined);assert.equal(h.S.cart[9],2);
 const missing=h.cartQty(44,1);assert.equal(missing.changed,false);assert.equal(h.S.cart[44],undefined);assert.equal(h.S.cart[9],2);
});

test('add button tells the customer when the basket cannot grow',async()=>{
 const h=harness();h.S.user={id:2,role:'customer'};h.S.products=[{...product}];h.S.cart[7]=3;
 await h.handleAction({dataset:{action:'add',id:'7'}});
 assert.equal(h.S.cart[7],3);assert.equal(h.effects.toasts.length,1);assert.doesNotMatch(h.effects.toasts[0].message,/^Added to basket\.?$/i);
});

test('editing an archived product retains its archived visibility',async()=>{
 const h=harness();h.S.user={id:1,role:'owner'};h.S.ownerProducts=[{...product,active:0}];
 await h.handleForm({dataset:{form:'product'},values:{id:'7',title:'Renamed Mango',description:'Fresh local fruit',category:'Produce',owner_label:'Local seller',price_jmd:'175',stock:'3',image_url:''}});
 const write=h.effects.requests.find(request=>request.path==='/api/owner/products/7');assert.ok(write);assert.equal(write.options.method,'PATCH');assert.equal(Number(write.options.data.active??0),0);assert.equal(write.options.data.title,'Renamed Mango');
});

test('a denied GPS watch is cleared and the sharing state resets',async()=>{
 const h=harness();h.S.user={id:3,role:'driver'};
 await h.gpsToggle(11);assert.equal(h.S.locWatch,77);assert.equal(h.S.locOrder,11);
 h.effects.geoError({message:'Location permission denied'});
 assert.deepEqual(h.effects.cleared,[77]);assert.equal(h.S.locWatch,null);assert.equal(h.S.locOrder,null);assert.match(h.effects.toasts.at(-1).message,/stopped|denied/i);
});

test('owner form edits are marked dirty without flagging unrelated controls',()=>{
 for(const formType of ['settings','appearance','branding']){
  const h=harness();h.S.user={id:1,role:'owner'};h.S.view='studio';
  h.markOwnerFormDirty({closest:selector=>selector.includes('form')?{dataset:{form:formType}}:null});assert.equal(h.S.ownerFormDirty,true,formType);
 }
 const h=harness();h.S.user={id:1,role:'owner'};h.S.view='studio';h.markOwnerFormDirty({closest:()=>null});assert.notEqual(h.S.ownerFormDirty,true);
});

test('background owner polling never replaces a form containing unsaved edits',async()=>{
 const h=harness();h.S.user={id:1,role:'owner'};h.S.view='studio';h.S.modal=null;h.S.ownerFormDirty=true;h.S.ownerOverview={customers:1,orders:1,shop_for_me_review:0};h.S.orders=[{id:5,status:'awaiting_approval'}];
 h.effects.reply=path=>path==='/api/owner/overview'?{customers:2,orders:2,shop_for_me_review:1}:{orders:[{id:5,status:'delivered'}]};
 await h.pollOwnerOverview();await h.pollOrders();assert.equal(h.effects.renders,0);assert.equal(h.S.ownerFormDirty,true);
});

test('background owner polling can refresh changed data when there are no unsaved edits',async()=>{
 const h=harness();h.S.user={id:1,role:'owner'};h.S.view='studio';h.S.modal=null;h.S.ownerFormDirty=false;h.S.ownerOverview={customers:1,orders:1,shop_for_me_review:0};
 h.effects.reply=()=>({customers:2,orders:2,shop_for_me_review:1});await h.pollOwnerOverview();assert.ok(h.effects.renders>0);assert.equal(h.effects.reloads,1);
});

test('product and Shop for Me controls respect account roles',()=>{
 const owner=harness();owner.S.user={id:1,role:'owner'};owner.S.settings.shop_for_me_enabled=true;
 assert.doesNotMatch(owner.productCard(product),/data-action="add"/);assert.doesNotMatch(owner.shopBanner(),/data-action="shop"/);
 const driver=harness();driver.S.user={id:3,role:'driver'};driver.S.settings.shop_for_me_enabled=true;
 assert.doesNotMatch(driver.productCard(product),/data-action="add"/);assert.doesNotMatch(driver.shopBanner(),/data-action="shop"/);
 const customer=harness();customer.S.user={id:2,role:'customer'};customer.S.settings.shop_for_me_enabled=true;
 assert.match(customer.productCard(product),/data-action="add"/);assert.match(customer.shopBanner(),/data-action="shop"/);
});

test('opening a dialog focuses its first field and Tab stays inside the dialog',()=>{
 const h=harness();h.S.modal={type:'owner-code'};
 function control(tag){return {tagName:tag,disabled:false,hidden:false,tabIndex:0,offsetParent:{},getClientRects:()=>[{}],getAttribute:()=>null,hasAttribute:()=>false,matches:selector=>tag==='INPUT'&&selector.includes('input'),focus(){h.document.activeElement=this;}};}
 const close=control('BUTTON'),input=control('INPUT'),submit=control('BUTTON');
 const controls=[close,input,submit];
 const dialog={querySelector:selector=>/input|textarea|select/.test(selector)?input:close,querySelectorAll:()=>controls,contains:element=>controls.includes(element)};
 h.effects.querySelector=selector=>selector.includes('overlay')||selector.includes('role="dialog"')?dialog:null;
 h.focusModal();assert.equal(h.document.activeElement,input);
 let prevented=false;h.document.activeElement=submit;h.trapModalFocus({key:'Tab',shiftKey:false,preventDefault:()=>{prevented=true;}});assert.equal(prevented,true);assert.equal(h.document.activeElement,close);
 prevented=false;h.document.activeElement=close;h.trapModalFocus({key:'Tab',shiftKey:true,preventDefault:()=>{prevented=true;}});assert.equal(prevented,true);assert.equal(h.document.activeElement,submit);
});
