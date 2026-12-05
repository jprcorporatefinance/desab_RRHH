// Service worker mínimo: permite instalar la app en el celular. No guarda datos personales en caché.
self.addEventListener('install', (e) => self.skipWaiting())
self.addEventListener('activate', (e) => self.clients.claim())
self.addEventListener('fetch', () => {})
