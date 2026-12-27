const CACHE = 'presidentielle-2027-v188';
const IMG = 'nous-votons-images';
const FILES = ['./', 'index.html', 'manifest.json', 'icon-180.png', 'icon-192.png', 'icon-512.png', 'icon-maskable-512.png', 'logo-header.svg', 'logo-appli.svg', 'favicon-32.png'];
self.addEventListener('install', (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(FILES.map((f) => new Request(f, { cache: 'reload' }))))); self.skipWaiting(); });
self.addEventListener('activate', (e) => { e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE && k !== IMG && k !== 'nv-pastille').map((k) => caches.delete(k))))); self.clients.claim(); });
self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  const u = new URL(e.request.url);
  if (u.origin !== location.origin) return;
  // Seuls les fichiers de Nous votons passent par ici : tout autre dossier du dépôt (pages perso) est ignoré
  const rel = u.pathname.slice(new URL(self.registration.scope).pathname.length);
  if (rel.includes('/') && !/^(data|fonts)\//.test(rel)) return;
  // Photos et logos : affichés tout de suite depuis le téléphone, rafraîchis en arrière-plan
  if (/\/data\/(portraits|partis)\/.+\.(jpe?g|png|svg|webp)$/i.test(u.pathname)) {
    e.respondWith(caches.open(IMG).then((c) => c.match(e.request).then((hit) => {
      const net = fetch(e.request).then((r) => { if (r.ok) c.put(e.request, r.clone()); return r; }).catch(() => hit);
      if (hit) { e.waitUntil(net); return hit; }
      return net;
    })));
    return;
  }
  e.respondWith(fetch(e.request.url, { cache: 'no-cache' }).then((r) => { const cp = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, cp)); return r; }).catch(() => caches.match(e.request, { ignoreSearch: true })));
});
// Alertes : affichage d'une notification reçue, et ouverture de l'appli au toucher
// Anti-doublon : si la même alerte (même titre, même texte) arrive deux fois, on remplace la première au lieu d'en empiler deux.
// On affiche toujours une notification (règle d'Apple), mais une seule reste visible et la pastille ne compte qu'une fois.
self.addEventListener('push', (e) => {
  let d = {}; try { d = e.data ? e.data.json() : {}; } catch (er) { d = { title: 'Nous votons', body: e.data ? e.data.text() : '' }; }
  const titre = d.title || 'Nous votons', corps = d.body || '';
  const cle = titre + '|' + corps;
  e.waitUntil((async () => {
    let doublon = false;
    try {
      const deja = await self.registration.getNotifications();
      for (const n of deja) if ((n.data && n.data.cle) === cle || (n.title === titre && n.body === corps)) { doublon = true; n.close(); }
    } catch (er) {}
    try {
      const c = await caches.open('nv-pastille'); const r = await c.match('vu'); const vu = r ? JSON.parse(await r.text()) : {};
      const t = Date.now(); for (const k in vu) if (t - vu[k] > 10 * 60 * 1000) delete vu[k];
      if (vu[cle]) doublon = true; vu[cle] = t; await c.put('vu', new Response(JSON.stringify(vu)));
    } catch (er) {}
    await self.registration.showNotification(titre, { body: corps, tag: d.tag || 'nv', renotify: false, icon: 'icon-192.png', badge: 'icon-192.png', data: { url: d.url || './', cle } });
    if (!doublon) await pastille(1);
  })());
});
// Pastille rouge sur l'icône de l'appli : nombre d'alertes reçues depuis la dernière ouverture
async function pastille(plus) {
  try {
    const c = await caches.open('nv-pastille');
    const r = await c.match('n'); let n = r ? parseInt(await r.text(), 10) || 0 : 0;
    n = plus ? n + plus : 0;
    await c.put('n', new Response(String(n)));
    if (self.navigator.setAppBadge) { if (n) await self.navigator.setAppBadge(n); else await self.navigator.clearAppBadge(); }
  } catch (er) {}
}
self.addEventListener('message', (e) => { if (e.data === 'pastille-zero') e.waitUntil(pastille(0)); });
self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || './', self.registration.scope).href;
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((cs) => {
    const c = cs.find((x) => x.url.startsWith(self.registration.scope));
    if (c) { c.focus(); return c.navigate ? c.navigate(url) : null; }
    return self.clients.openWindow(url);
  }));
});
