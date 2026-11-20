/* RPF EATS storefront: live catalog, account-scoped favorites and authorized tracking. */
'use strict';
const rpfFavoriteCache=new Map();
let rpfLastStorefrontAccount=null;

function rpfAccountScope(){return S.user?`${S.user.demo?'demo':'live'}:${S.user.id}`:'guest';}
function rpfEnsureStorefrontState(){
 const account=rpfAccountScope();
 if(rpfLastStorefrontAccount!==null&&account!==rpfLastStorefrontAccount){S.restaurant=null;S.favoritesOnly=false;S.showAllRestaurants=false;S.showAllMeals=false;}
 rpfLastStorefrontAccount=account;
}
function rpfFavoriteKey(){return S.user?'rpf-eats:favorite-restaurants:'+rpfAccountScope():null;}
function rpfFavoriteRestaurants(){
 const key=rpfFavoriteKey();if(!key)return new Set();
 if(rpfFavoriteCache.has(key))return new Set(rpfFavoriteCache.get(key));
 let names=[];
 try{const saved=JSON.parse(localStorage.getItem(key)||'[]');if(Array.isArray(saved))names=saved.filter(value=>typeof value==='string'&&value.length<=160).slice(0,500);}catch(e){}
 rpfFavoriteCache.set(key,names);return new Set(names);
}
function rpfSaveFavorites(names){
 const key=rpfFavoriteKey();if(!key)return false;const values=Array.from(names);
 rpfFavoriteCache.set(key,values);
 try{localStorage.setItem(key,JSON.stringify(values));return true;}catch(e){return false;}
}
function rpfRestaurantName(product){return String(product.owner_label||S.settings.business_name||'RPF EATS');}
function rpfCatalogProducts(){return Array.isArray(S.products)?S.products:[];}
function rpfFilteredProducts(){
 const query=String(S.query||'').trim().toLocaleLowerCase(),favorites=rpfFavoriteRestaurants();
 return rpfCatalogProducts().filter(product=>
  (!S.category||S.category==='All'||product.category===S.category)&&
  (!S.restaurant||rpfRestaurantName(product)===S.restaurant)&&
  (!S.favoritesOnly||favorites.has(rpfRestaurantName(product)))&&
  (!query||[product.title,product.description,product.category,rpfRestaurantName(product)].some(value=>String(value||'').toLocaleLowerCase().includes(query))));
}
function rpfRestaurantGroups(products){
 const groups=new Map();
 for(const product of products){const name=rpfRestaurantName(product);if(!groups.has(name))groups.set(name,[]);groups.get(name).push(product);}
 return Array.from(groups,([name,items])=>({name,items}));
}
function rpfCategorySymbol(category){
 const name=String(category).toLowerCase();
 if(name==='all')return rpfIcon('grid');
 for(const [pattern,symbol] of [[/jamaic|caribbean/,'🇯🇲'],[/chicken|poultry/,'🍗'],[/seafood|fish/,'🍤'],[/burger/,'🍔'],[/pizza/,'🍕'],[/breakfast|egg/,'🍳'],[/healthy|produce|veget|fruit/,'🥬'],[/drink|beverage|coffee/,'🥤'],[/dessert|cake|sweet/,'🍰'],[/bakery|bread/,'🥖']])if(pattern.test(name))return symbol;
 return rpfIcon('utensils');
}
function rpfRecentOrders(){return (Array.isArray(S.orders)?S.orders:[]).slice().sort((a,b)=>(Date.parse(b.created_at)||Number(b.id)||0)-(Date.parse(a.created_at)||Number(a.id)||0));}
function rpfOrderStatus(order){return String(order.status||'Pending').replace(/_/g,' ').replace(/\b\w/g,letter=>letter.toUpperCase());}
function rpfOrderPreview(order){
 const first=order.items?.[0],product=rpfCatalogProducts().find(item=>Number(item.id)===Number(first?.product_id));
 return `<button type="button" class="rpf-last-order" data-action="rpf-order" data-id="${Number(order.id)}"><img src="${img(product?.image_url)}" alt="" loading="lazy"><span><strong>${esc(first?.title||'Order #'+order.id)}</strong><small>Order #${Number(order.id)} · ${esc(rpfOrderStatus(order))}</small></span>${rpfIcon('chevron-right')}</button>`;
}
function rpfOrderTracker(){
 const latest=S.user?rpfRecentOrders()[0]:null;
 const label=S.user?.role==='owner'?'Latest Customer Order':S.user?.role==='driver'?'Latest Assigned Order':'Your Last Order';
 return `<aside class="rpf-track-card" aria-labelledby="rpf-track-heading"><h2 id="rpf-track-heading">${rpfIcon('truck')} Track Your Order</h2><form data-form="rpf-track" class="rpf-track-form"><label class="rpf-visually-hidden" for="rpf-order-number">Order number</label><input id="rpf-order-number" name="order_id" inputmode="numeric" maxlength="12" placeholder="Enter order number…" required><button class="btn" type="submit">Track</button></form><div class="rpf-track-last"><h3>${rpfIcon('bag')} ${label}</h3>${latest?rpfOrderPreview(latest):`<p class="rpf-empty-small">${S.user?'Available orders will appear here.':'Sign in to see and track your orders.'}</p>${!S.user?'<button class="rpf-text-button" data-action="login" data-role="customer">Sign in to your account</button>':''}`}</div></aside>`;
}
function rpfRestaurantCard(group){
 const favorites=rpfFavoriteRestaurants(),favorite=favorites.has(group.name),first=group.items[0];
 const initials=group.name.split(/\s+/).filter(Boolean).slice(0,2).map(word=>word[0]).join('').toUpperCase();
 const categories=Array.from(new Set(group.items.map(item=>item.category).filter(Boolean)));
 return `<article class="rpf-restaurant-card"><button type="button" class="rpf-restaurant-open" data-action="rpf-restaurant" data-restaurant="${esc(group.name)}" aria-label="Browse ${esc(group.name)}"><span class="rpf-restaurant-image"><img src="${img(first?.image_url)}" alt="" loading="lazy"><span class="rpf-restaurant-mark" aria-hidden="true">${esc(initials)}</span></span><span class="rpf-restaurant-info"><strong>${esc(group.name)}</strong><span>${esc(categories.slice(0,2).join(' · ')||'View menu')}<small>${group.items.length} listed ${group.items.length===1?'item':'items'}</small></span></span></button><button type="button" class="rpf-restaurant-favorite ${favorite?'is-favorite':''}" data-action="rpf-favorite" data-restaurant="${esc(group.name)}" aria-label="${favorite?'Remove':'Save'} ${esc(group.name)} ${favorite?'from':'to'} favorites" aria-pressed="${favorite}">${rpfIcon('heart')}</button></article>`;
}
function rpfHeroPhotoLayout(){
 // Only published settings belong on the live storefront; Owner drafts stay private.
 const photos=(Array.isArray(S.settings.photo_layout)?S.settings.photo_layout:[]).slice(0,12).filter(photo=>
  photo&&typeof photo.url==='string'&&photo.url.startsWith('/')&&!photo.url.startsWith('//')&&
  ['x','y','w'].every(key=>Number.isFinite(photo[key])&&photo[key]>=0&&photo[key]<=100)&&photo.w>=10&&photo.x+photo.w<=100);
 if(!photos.length)return '';
 return `<div class="rpf-hero-photo-layout" role="group" aria-label="Storefront photos">${photos.map((photo,index)=>`<img class="rpf-hero-layout-photo" src="${img(photo.url)}" alt="Storefront photo ${index+1}" style="left:${photo.x}%;top:${photo.y}%;width:${photo.w}%">`).join('')}</div>`;
}
function rpfStorefront(){
 rpfEnsureStorefrontState();
 const products=rpfFilteredProducts(),groups=rpfRestaurantGroups(products);
 const categories=Array.from(new Set(['All',...rpfCatalogProducts().map(product=>product.category).filter(Boolean)]));
 const restaurantCards=S.showAllRestaurants?groups:groups.slice(0,4),meals=S.showAllMeals?products:products.slice(0,5);
 const filtered=!!(S.query||S.restaurant||S.favoritesOnly||(S.category&&S.category!=='All'));
 const context=S.favoritesOnly?'Your favorite restaurants':S.restaurant?'Menu from '+S.restaurant:S.query?'Results for “'+S.query+'”':S.category&&S.category!=='All'?S.category+' selections':'';
 return `<main class="rpf-storefront shell cart-footer-space">
  <div class="rpf-shop-toolbar"><button type="button" class="rpf-delivery-address" data-action="rpf-address">${rpfIcon('pin')}<span>Deliver to: <strong>Set at checkout</strong></span>${rpfIcon('chevron-down')}</button><form class="rpf-food-search" data-form="rpf-search"><label class="rpf-visually-hidden" for="rpf-food-search">Search food, restaurants, or meals</label>${rpfIcon('search')}<input id="rpf-food-search" name="q" value="${esc(S.query||'')}" placeholder="Search for food, restaurants, or meals…" maxlength="100"><button type="submit" aria-label="Search menu">${rpfIcon('search')}</button></form></div>
  ${S.view==='shop'?'<div class="notice rpf-shop-notice">Shop for Me · Choose listed products for owner approval and driver delivery. Your shopping budget is confirmed at checkout.</div>':''}
  ${S.settings.delivery_enabled===false?'<p class="rpf-store-announcement">Delivery is temporarily paused. Pickup orders are available.</p>':''}${S.settings.store_message&&S.settings.store_message!=='Discover the good stuff right in your community.'?`<p class="rpf-store-announcement">${esc(S.settings.store_message)}</p>`:''}<div class="rpf-store-hero-grid"><section class="rpf-food-hero" ${S.settings.cover_url?`style="--rpf-cover:url('${img(S.settings.cover_url)}')"`:""}>${rpfHeroPhotoLayout()}<div class="rpf-food-hero-copy"><h1>Food You Love<br><span>Delivered Fast</span></h1><p>Order from your favorite restaurants<br>and get it delivered to your door.</p><button type="button" class="btn rpf-order-now" data-action="rpf-meals">Order Now ${rpfIcon('arrow-right')}</button></div></section>${rpfOrderTracker()}</div>
  <nav class="rpf-categories" aria-label="Meal categories">${categories.map(category=>`<button type="button" class="rpf-category ${(!S.category&&category==='All')||S.category===category?'is-active':''}" data-action="category" data-value="${esc(category)}" aria-pressed="${(!S.category&&category==='All')||S.category===category}"><span aria-hidden="true">${rpfCategorySymbol(category)}</span><strong>${esc(category)}</strong></button>`).join('')}</nav>
  ${context?`<div class="rpf-filter-summary"><p role="status">${esc(context)} · ${products.length} ${products.length===1?'item':'items'}</p><button type="button" class="rpf-text-button" data-action="rpf-clear-filters">Clear filters</button></div>`:''}
  <section id="rpf-restaurants" class="rpf-restaurants" aria-labelledby="rpf-restaurants-heading"><div class="rpf-section-heading"><h2 id="rpf-restaurants-heading">${S.favoritesOnly?'Favorite Restaurants':'Featured Restaurants'}</h2>${groups.length>4&&!S.showAllRestaurants?`<button type="button" class="rpf-text-button" data-action="rpf-restaurants" data-all="true">View All ${rpfIcon('arrow-right')}</button>`:''}</div>${groups.length?`<div class="rpf-restaurant-grid">${restaurantCards.map(rpfRestaurantCard).join('')}</div>`:`<div class="empty rpf-store-empty"><h3>${S.favoritesOnly?'No favorites to show':'No restaurants found'}</h3><p>${S.favoritesOnly?'Use the heart on a restaurant to save it for your account.':filtered?'Try another search or category.':'Restaurants will appear here when the owner lists available products.'}</p>${filtered?'<button type="button" class="btn alt" data-action="rpf-clear-filters">Browse all restaurants</button>':''}</div>`}</section>
  <section id="market" class="rpf-meals" aria-labelledby="rpf-meals-heading"><div class="rpf-section-heading"><h2 id="rpf-meals-heading">${S.restaurant?'Meals from '+esc(S.restaurant):S.query?'Matching Meals':'Popular Meals'}</h2>${products.length>5&&!S.showAllMeals?`<button type="button" class="rpf-text-button" data-action="rpf-meals" data-all="true">View All ${rpfIcon('arrow-right')}</button>`:''}</div>${products.length?`<div class="rpf-meal-grid product-grid">${meals.map(productCard).join('')}</div>`:`<div class="empty rpf-store-empty"><h3>${filtered?'No meals match your filters':'The menu is being prepared'}</h3><p>${filtered?'Clear your filters to see the available menu.':'Available meals and their current prices will appear here.'}</p>${filtered?'<button type="button" class="btn" data-action="rpf-clear-filters">Clear filters</button>':S.user?.role==='owner'?'<button type="button" class="btn" data-action="owner-tab" data-tab="products">Manage products</button>':''}</div>`}</section>
 </main>`;
}

function rpfScrollStorefront(id){document.getElementById(id)?.scrollIntoView({behavior:'smooth',block:'start'});}
function rpfMayNavigateStorefront(){return typeof leaveOwnerDraft!=='function'||leaveOwnerDraft();}
function rpfBrowseMode(){if(S.view!=='shop'){S.view='home';S.service='marketplace';}S.modal=null;S.menu=false;}
function rpfClearCatalogFilters(){S.query='';S.category='All';S.restaurant=null;S.favoritesOnly=false;S.showAllRestaurants=false;S.showAllMeals=false;}
async function rpfShowOrder(id){
 if(!S.user){open({type:'login',role:'customer'});toast('Sign in to track your own orders.');return;}
 if(!Number.isSafeInteger(id)||id<1)throw Error('Enter a valid order number.');
 const account=rpfAccountScope(),result=await api('/api/orders/'+id);
 if(account!==rpfAccountScope())throw Error('Your account changed. Sign in again to track this order.');
 if(!result?.order||Number(result.order.id)!==id)throw Error('The order details could not be loaded. Try again.');
 const index=S.orders.findIndex(order=>Number(order.id)===id);
 if(index<0)S.orders=[result.order,...S.orders];else S.orders=S.orders.map((order,i)=>i===index?result.order:order);
 open({type:'rpf-order',id});
}
async function rpfStorefrontAction(button){
 const action=button.dataset.action;
 if(action==='rpf-address'){open({type:'rpf-address'});return true;}
 if(action==='rpf-order'){await rpfShowOrder(Number(button.dataset.id));return true;}
 if(action==='rpf-track'){
  if(!S.user){open({type:'login',role:'customer'});toast('Sign in to track your own orders.');return true;}
  const orders=rpfRecentOrders(),active=orders.find(order=>!['delivered','collected','cancelled'].includes(order.status));
  if(active||orders[0])await rpfShowOrder(Number((active||orders[0]).id));else{if(!rpfMayNavigateStorefront())return true;S.view=S.user.role==='owner'?'studio':S.user.role==='driver'?'jobs':'orders';if(S.user.role==='owner')S.ownerTab='orders';S.modal=null;render();}
  return true;
 }
 if(action==='rpf-favorite'){
  if(!S.user){open({type:'login',role:'customer'});toast('Sign in to save your favorite restaurants.');return true;}
  const restaurant=button.dataset.restaurant;if(!rpfCatalogProducts().some(product=>rpfRestaurantName(product)===restaurant))throw Error('This restaurant is not currently listed.');
  const favorites=rpfFavoriteRestaurants(),removed=favorites.has(restaurant);if(removed)favorites.delete(restaurant);else favorites.add(restaurant);
  const saved=rpfSaveFavorites(favorites);render();toast(removed?'Restaurant removed from favorites.':saved?'Restaurant saved to favorites.':'Restaurant saved for this visit. Your browser could not save it permanently.');return true;
 }
 if(!['rpf-home','rpf-restaurants','rpf-meals','rpf-restaurant','rpf-favorites','rpf-clear-filters'].includes(action))return false;
 if(!rpfMayNavigateStorefront())return true;
 if(action==='rpf-favorites'&&!S.user){open({type:'login',role:'customer'});toast('Sign in to see your favorite restaurants.');return true;}
 rpfBrowseMode();
 if(action==='rpf-home'){rpfClearCatalogFilters();S.view='home';S.service='marketplace';render();window.scrollTo({top:0,behavior:'smooth'});return true;}
 if(action==='rpf-clear-filters')rpfClearCatalogFilters();
 if(action==='rpf-restaurants'&&button.dataset.all==='true'){rpfClearCatalogFilters();S.showAllRestaurants=true;}
 if(action==='rpf-meals'&&button.dataset.all==='true')S.showAllMeals=true;
 if(action==='rpf-restaurant'){const restaurant=button.dataset.restaurant;if(!rpfCatalogProducts().some(product=>rpfRestaurantName(product)===restaurant))throw Error('This restaurant is not currently listed.');rpfClearCatalogFilters();S.restaurant=restaurant;}
 if(action==='rpf-favorites'){rpfClearCatalogFilters();S.favoritesOnly=true;}
 render();rpfScrollStorefront(action==='rpf-restaurants'||action==='rpf-favorites'?'rpf-restaurants':'market');return true;
}
async function rpfStorefrontForm(form){
 const type=form.dataset.form;if(type!=='rpf-search'&&type!=='rpf-track')return false;
 const data=new FormData(form);
 if(type==='rpf-track'){const raw=String(data.get('order_id')||'').trim().replace(/^#/,'');if(!/^\d+$/.test(raw))throw Error('Enter a valid order number.');await rpfShowOrder(Number(raw));return true;}
 if(!rpfMayNavigateStorefront())return true;
 rpfBrowseMode();rpfClearCatalogFilters();S.query=String(data.get('q')||'').trim().slice(0,100);render();rpfScrollStorefront('market');return true;
}
