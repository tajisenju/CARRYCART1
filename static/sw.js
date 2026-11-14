/* CarryCart PWA shell. Never cache authenticated API calls, private media, or checkout data. */
const CACHE='carrycart-shell-v1';
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(['/static/styles.css','/static/app.js','/static/images/icon.svg']))));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k))))));
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);if(e.request.method!=='GET'||u.origin!==self.location.origin||!u.pathname.startsWith('/static/'))return;e.respondWith(fetch(e.request).catch(()=>caches.match(e.request)));});
