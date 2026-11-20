/* RPF EATS PWA shell. Never cache authenticated API calls, private media, or checkout data. */
const CACHE='rpf-eats-shell-v6';
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(['/static/styles.css','/static/rpf-theme.css','/static/rpf-shell.js','/static/rpf-storefront.js','/static/rpf-owner.js','/static/app.js','/static/images/icon.svg']))));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('rpf-eats-shell-')&&k!==CACHE).map(k=>caches.delete(k))))));
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);if(e.request.method!=='GET'||u.origin!==self.location.origin||!u.pathname.startsWith('/static/')||u.pathname.endsWith('.apk')||u.pathname.endsWith('/android-update.json'))return;e.respondWith(fetch(e.request).catch(()=>caches.match(e.request)));});
