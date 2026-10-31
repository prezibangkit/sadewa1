// SADEWA Service Worker for Background & Desktop Notifications
const CACHE_NAME = 'sadewa-sw-v1';

self.addEventListener('install', (event) => {
    self.skipWaiting();
});

self.addEventListener('activate', (event) => {
    event.waitUntil(self.clients.claim());
});

// Terima pesan postMessage dari tab untuk menampilkan notifikasi desktop
self.addEventListener('message', (event) => {
    if (event.data && event.data.type === 'SHOW_NOTIFICATION') {
        const title = event.data.title || 'Notifikasi SADEWA';
        const options = {
            body: event.data.message || '',
            icon: '/static/image/logo1.png',
            badge: '/static/image/logo1.png',
            tag: event.data.tag || 'sadewa-notif-' + Date.now(),
            data: { url: event.data.link_url || '/' },
            requireInteraction: true,
            silent: false,
            vibrate: [250, 100, 250]
        };
        event.waitUntil(self.registration.showNotification(title, options));
    }
});

// Listener klik notifikasi Windows Desktop
self.addEventListener('notificationclick', (event) => {
    event.notification.close();
    const targetUrl = (event.notification.data && event.notification.data.url) ? event.notification.data.url : '/';

    event.waitUntil(
        clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
            for (const client of clientList) {
                if (client.url && 'focus' in client) {
                    client.navigate(targetUrl);
                    return client.focus();
                }
            }
            if (clients.openWindow) {
                return clients.openWindow(targetUrl);
            }
        })
    );
});
