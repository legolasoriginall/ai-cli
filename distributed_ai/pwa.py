"""
Progressive Web App (PWA) for Distributed AI Network

Provides a mobile-friendly, installable web app with offline support,
push notifications, and background sync for the distributed AI network.
"""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from aiohttp import web
import hashlib

logger = logging.getLogger(__name__)


@dataclass
class PWAConfig:
    """PWA configuration"""
    name: str = "Distributed AI"
    short_name: str = "DistAI"
    description: str = "Decentralized AI Inference Network"
    start_url: str = "/"
    display: str = "standalone"  # standalone, minimal-ui, fullscreen
    background_color: str = "#0d1117"
    theme_color: str = "#58a6ff"
    orientation: str = "portrait-primary"
    scope: str = "/"
    icons: list[dict[str, Any]] = field(default_factory=lambda: [
        {"src": "/icons/icon-72.png", "sizes": "72x72", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icons/icon-96.png", "sizes": "96x96", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icons/icon-128.png", "sizes": "128x128", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icons/icon-144.png", "sizes": "144x144", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icons/icon-152.png", "sizes": "152x152", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icons/icon-384.png", "sizes": "384x384", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ])
    categories: list[str] = field(default_factory=lambda: ["productivity", "utilities", "developer-tools"])
    screenshots: list[dict[str, Any]] = field(default_factory=list)
    shortcuts: list[dict[str, Any]] = field(default_factory=lambda: [
        {
            "name": "New Chat",
            "short_name": "Chat",
            "description": "Start a new AI chat",
            "url": "/chat",
            "icons": [{"src": "/icons/chat.png", "sizes": "192x192"}]
        },
        {
            "name": "Models",
            "short_name": "Models",
            "description": "Browse available models",
            "url": "/models",
            "icons": [{"src": "/icons/models.png", "sizes": "192x192"}]
        },
        {
            "name": "Network",
            "short_name": "Network",
            "description": "View network status",
            "url": "/network",
            "icons": [{"src": "/icons/network.png", "sizes": "192x192"}]
        }
    ])


class PWAManager:
    """
    Manages PWA assets and service worker for offline support.
    """

    def __init__(self, config: PWAConfig | None = None, static_dir: str = "./pwa_assets"):
        self.config = config or PWAConfig()
        self.static_dir = Path(static_dir)
        self.static_dir.mkdir(parents=True, exist_ok=True)

    def generate_manifest(self) -> str:
        """Generate web app manifest"""
        manifest = {
            "name": self.config.name,
            "short_name": self.config.short_name,
            "description": self.config.description,
            "start_url": self.config.start_url,
            "display": self.config.display,
            "background_color": self.config.background_color,
            "theme_color": self.config.theme_color,
            "orientation": self.config.orientation,
            "scope": self.config.scope,
            "icons": self.config.icons,
            "categories": self.config.categories,
            "screenshots": self.config.screenshots,
            "shortcuts": self.config.shortcuts,
            "prefer_related_applications": False
        }
        return json.dumps(manifest, indent=2)

    def generate_service_worker(self) -> str:
        """Generate service worker for offline support"""
        return f"""
// Distributed AI Service Worker
// Version: {__import__('distributed_ai').__version__}

const CACHE_NAME = 'distributed-ai-v{__import__('distributed_ai').__version__.replace('.', '-')}';
const STATIC_CACHE = 'distributed-ai-static-v{__import__('distributed_ai').__version__.replace('.', '-')}';
const DYNAMIC_CACHE = 'distributed-ai-dynamic-v{__import__('distributed_ai').__version__.replace('.', '-')}';
const API_CACHE = 'distributed-ai-api-v{__import__('distributed_ai').__version__.replace('.', '-')}';

// Files to cache immediately
const STATIC_ASSETS = [
    '/',
    '/index.html',
    '/manifest.json',
    '/offline.html',
    '/css/main.css',
    '/js/main.js',
    '/js/webrtc-client.js',
    '/js/store.js',
    '/icons/icon-192.png',
    '/icons/icon-512.png'
];

// Install event - cache static assets
self.addEventListener('install', (event) => {{
    event.waitUntil(
        caches.open(STATIC_CACHE)
            .then((cache) => {{
                console.log('[SW] Caching static assets');
                return cache.addAll(STATIC_ASSETS);
            }})
            .then(() => self.skipWaiting())
    );
}});

// Activate event - clean old caches
self.addEventListener('activate', (event) => {{
    event.waitUntil(
        caches.keys().then((cacheNames) => {{
            return Promise.all(
                cacheNames
                    .filter((name) => name !== STATIC_CACHE && name !== DYNAMIC_CACHE && name !== API_CACHE)
                    .map((name) => caches.delete(name))
            );
        }}).then(() => self.clients.claim())
    );
}});

// Fetch event - serve from cache, fallback to network
self.addEventListener('fetch', (event) => {{
    const {{ request }} = event;
    const url = new URL(request.url);

    // Skip non-GET requests
    if (request.method !== 'GET') return;

    // Skip chrome-extension and other non-http(s) schemes
    if (!url.protocol.startsWith('http')) return;

    // API requests - network first, cache fallback
    if (url.pathname.startsWith('/api/')) {{
        event.respondWith(networkFirstThenCache(event.request));
        return;
    }}

    // Static assets - cache first
    if (isStaticAsset(request.url)) {{
        event.respondWith(cacheFirst(event.request));
        return;
    }}

    // HTML pages - network first with offline fallback
    if (request.headers.get('accept').includes('text/html')) {{
        event.respondWith(networkFirstThenOffline(event.request));
        return;
    }}

    // Default - network first
    event.respondWith(networkFirstThenCache(event.request));
}});

// Cache first strategy - for static assets
async function cacheFirst(request) {{
    const cache = await caches.open(STATIC_CACHE);
    const cached = await cache.match(request);
    
    if (cached) {{
        // Update cache in background
        fetch(request).then(response => {{
            if (response.ok) {{
                cache.put(request, response.clone());
            }}
        }}).catch(() => {{}});
        
        return cached;
    }}

    try {{
        const response = await fetch(request);
        if (response.ok) {{
            cache.put(request, response.clone());
        }}
        return response;
    }} catch (error) {{
        // Return offline page for HTML requests
        if (request.headers.get('accept').includes('text/html')) {{
            return caches.match('/offline.html');
        }}
        throw error;
    }}
}}

// Network first, then cache
async function networkFirstThenCache(request) {{
    const cache = await caches.open(DYNAMIC_CACHE);
    
    try {{
        const response = await fetch(request);
        
        if (response.ok) {{
            cache.put(request, response.clone());
        }}
        
        return response;
    }} catch (error) {{
        const cached = await cache.match(request);
        if (cached) {{
            return cached;
        }}
        throw error;
    }}
}}

// Network first with offline fallback
async function networkFirstThenOffline(request) {{
    try {{
        const response = await fetch(request);
        
        // Cache successful responses
        if (response.ok) {{
            const cache = await caches.open(DYNAMIC_CACHE);
            cache.put(request, response.clone());
        }}
        
        return response;
    }} catch (error) {{
        // Try cache
        const cache = await caches.open(DYNAMIC_CACHE);
        const cached = await cache.match(request);
        
        if (cached) {{
            return cached;
        }}
        
        // Return offline page
        return caches.match('/offline.html');
    }}
}}

// Check if URL is a static asset
function isStaticAsset(url) {{
    return url.includes('/icons/') ||
           url.includes('/css/') ||
           url.includes('/js/') ||
           url.endsWith('.png') ||
           url.endsWith('.jpg') ||
           url.endsWith('.svg') ||
           url.endsWith('.css') ||
           url.endsWith('.js') ||
           url.endsWith('.woff2');
}}

// Background sync for offline actions
self.addEventListener('sync', (event) => {{
    if (event.tag === 'sync-inference') {{
        event.waitUntil(syncPendingInferences());
    }} else if (event.tag === 'sync-models') {{
        event.waitUntil(syncModelDownloads());
    }}
}});

// Push notifications
self.addEventListener('push', (event) => {{
    const data = event.data ? event.data.json() : {{}};
    
    const options = {{
        body: data.body || 'New inference completed',
        icon: '/icons/icon-192.png',
        badge: '/icons/badge-72.png',
        vibrate: [100, 50, 100],
        data: data.data || {{}},
        actions: [
            {{ action: 'view', title: 'View Result' }},
            {{ action: 'dismiss', title: 'Dismiss' }}
        ],
        requireInteraction: true
    }};
    
    event.waitUntil(
        self.registration.showNotification(data.title || 'Distributed AI', options)
    );
}});

// Notification click
self.addEventListener('notificationclick', (event) => {{
    event.notification.close();
    
    if (event.action === 'view') {{
        event.waitUntil(
            clients.openWindow(event.notification.data.url || '/')
        );
    }}
}});

// Sync pending inferences
async function syncPendingInferences() {{
    const db = await openDB();
    const tx = db.transaction('pendingInferences', 'readwrite');
    const store = tx.objectStore('pendingInferences');
    const requests = await store.getAll();
    
    for (const request of requests) {{
        try {{
            const response = await fetch('/api/inference', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json' }},
                body: JSON.stringify(request)
            }});
            
            const result = await response.json();
            
            // Notify client via broadcast channel
            const channel = new BroadcastChannel('inference-results');
            channel.postMessage({{ requestId: request.id, result }});
            
            // Remove from pending
            await store.delete(request.id);
        }} catch (error) {{
            console.error('Failed to sync inference:', error);
        }}
    }}
    
    await tx.done;
}}

// Sync model downloads
async function syncModelDownloads() {{
    // Implementation for syncing model downloads
    console.log('Syncing model downloads...');
}}

// IndexedDB helper
function openDB() {{
    return new Promise((resolve, reject) => {{
        const request = indexedDB.open('DistributedAI', 1);
        
        request.onupgradeneeded = (event) => {{
            const db = event.target.result;
            
            if (!db.objectStoreNames.contains('pendingInferences')) {{
                db.createObjectStore('pendingInferences', {{ keyPath: 'id' }});
            }}
            
            if (!db.objectStoreNames.contains('modelCache')) {{
                db.createObjectStore('modelCache', {{ keyPath: 'modelId' }});
            }}
            
            if (!db.objectStoreNames.contains('offlineActions')) {{
                db.createObjectStore('offlineActions', {{ keyPath: 'id', autoIncrement: true }});
            }}
        }};
        
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
    }});
}}

console.log('[SW] Service worker loaded');
"""

    def generate_offline_page(self) -> str:
        """Generate offline fallback page"""
        return f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Offline - Distributed AI</title>
    <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{ 
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; 
            background: #0d1117; 
            color: #c9d1d9; 
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }}
        .container {{ 
            text-align: center; 
            max-width: 400px; 
        }}
        .icon {{ 
            font-size: 80px; 
            margin-bottom: 24px; 
        }}
        h1 {{ 
            font-size: 1.75rem; 
            margin-bottom: 12px; 
            color: #f0f6fc;
        }}
        p {{ 
            color: #8b949e; 
            margin-bottom: 24px; 
            line-height: 1.6;
        }}
        .retry-btn {{ 
            background: #238636; 
            color: white; 
            border: none; 
            padding: 12px 24px; 
            border-radius: 6px; 
            font-size: 1rem; 
            font-weight: 600; 
            cursor: pointer;
        }}
        .retry-btn:hover {{ background: #2ea043; }}
        .features {{ 
            margin-top: 40px; 
            text-align: left; 
            color: #8b949e; 
            font-size: 0.9rem;
        }}
        .feature {{ 
            display: flex; 
            align-items: center; 
            gap: 12px; 
            margin: 12px 0; 
        }}
        .feature-icon {{ 
            background: #21262d; 
            padding: 8px; 
            border-radius: 8px; 
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="icon">🌐</div>
        <h1>You're Offline</h1>
        <p>You're not connected to the internet right now. Some features may be unavailable.</p>
        <button class="retry-btn" onclick="window.location.reload()">Try Again</button>
        
        <div class="features">
            <div class="feature">
                <span class="feature-icon">💬</span>
                <span>Chats are saved locally</span>
            </div>
            <div class="feature">
                <span class="feature-icon">🤖</span>
                <span>Models cached for offline use</span>
            </div>
            <div class="feature">
                <span class="feature-icon">🔄</span>
                <span>Auto-sync when online</span>
            </div>
        </div>
    </div>
    <script>
        // Auto-retry when online
        window.addEventListener('online', () => {{
            window.location.reload();
        }});
    </script>
</body>
</html>
        """

    def generate_icons_svg(self, size: int = 192) -> str:
        """Generate SVG icon for the PWA"""
        return f"""
<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}" xmlns="http://www.w3.org/2000/svg">
    <defs>
        <linearGradient id="grad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" style="stop-color:#58a6ff;stop-opacity:1" />
            <stop offset="100%" style="stop-color:#a371f7;stop-opacity:1" />
        </defs>
    </defs>
    <rect width="{size}" height="{size}" rx="{size//8}" fill="url(#grad)"/>
    <circle cx="{size//2}" cy="{size//2 - size//16}" r="{size//4}" fill="none" stroke="white" stroke-width="{size//32}" stroke-dasharray="{size//4} {size//4}" stroke-dashoffset="{size//8}">
        <animate attributeName="stroke-dashoffset" from="{size//4}" to="0" dur="2s" repeatCount="indefinite"/>
    </circle>
    <text x="{size//2}" y="{size//2 + size//16}" text-anchor="middle" fill="white" font-size="{size//3}" font-family="system-ui, sans-serif" font-weight="bold">AI</text>
</svg>
        """


class PWAServer:
    """
    Serves PWA assets and handles service worker registration.
    """

    def __init__(self, pwa_manager: PWAManager):
        self.pwa_manager = pwa_manager

    def setup_routes(self, app: web.Application) -> None:
        """Setup PWA routes"""
        app.router.add_get('/manifest.json', self.manifest)
        app.router.add_get('/sw.js', self.service_worker)
        app.router.add_get('/offline.html', self.offline_page)
        app.router.add_get('/icons/icon-{size}.png', self.icon)
        app.router.add_post('/api/push/subscribe', self.subscribe_push)
        app.router.add_post('/api/push/unsubscribe', self.unsubscribe_push)
        app.router.add_post('/api/push/send', self.send_push)

    async def manifest(self, request: web.Request) -> web.Response:
        """Serve web app manifest"""
        return web.Response(
            text=self.pwa_manager.generate_manifest(),
            content_type='application/manifest+json'
        )

    async def service_worker(self, request: web.Request) -> web.Response:
        """Serve service worker"""
        return web.Response(
            text=self.pwa_manager.generate_service_worker(),
            content_type='application/javascript'
        )

    async def offline_page(self, request: web.Request) -> web.Response:
        """Serve offline page"""
        return web.Response(
            text=self.pwa_manager.generate_offline_page(),
            content_type='text/html'
        )

    async def icon(self, request: web.Request) -> web.Response:
        """Serve icon (generates SVG on the fly)"""
        size = request.match_info['size']
        try:
            size_int = int(size)
        except ValueError:
            return web.Response(status=404)
        
        svg = self.pwa_manager.generate_icons_svg(size_int)
        return web.Response(
            text=svg,
            content_type='image/svg+xml',
            headers={'Cache-Control': 'public, max-age=31536000'}
        )

    async def subscribe_push(self, request: web.Request) -> web.Response:
        """Subscribe to push notifications"""
        try:
            data = await request.json()
            subscription = data.get('subscription')
            user_id = data.get('user_id')
            
            # Store subscription in database
            # await db.push_subscriptions.insert({user_id, subscription})
            
            return web.json_response({"success": True})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def unsubscribe_push(self, request: web.Request) -> web.Response:
        """Unsubscribe from push notifications"""
        try:
            data = await request.json()
            endpoint = data.get('endpoint')
            
            # Remove subscription from database
            # await db.push_subscriptions.delete({endpoint})
            
            return web.json_response({"success": True})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)

    async def send_push(self, request: web.Request) -> web.Response:
        """Send push notification to user(s)"""
        try:
            data = await request.json()
            user_ids = data.get('user_ids', [])
            title = data.get('title', 'Distributed AI')
            body = data.get('body', '')
            data_payload = data.get('data', {})
            
            # Send via Web Push protocol
            # This would use pywebpush or similar
            
            return web.json_response({"success": True, "sent": len(user_ids)})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)


# PWA HTML Template Generator
def generate_pwa_html(config: PWAConfig | None = None) -> str:
    """Generate complete PWA HTML with all meta tags"""
    config = config or PWAConfig()
    
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <meta name="theme-color" content="{config.theme_color}">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <meta name="apple-mobile-web-app-title" content="{config.short_name}">
    <meta name="mobile-web-app-capable" content="yes">
    <meta name="application-name" content="{config.name}">
    <meta name="description" content="{config.description}">
    
    <!-- PWA Manifest -->
    <link rel="manifest" href="/manifest.json">
    
    <!-- Theme color for Chrome -->
    <meta name="theme-color" content="{config.theme_color}">
    <meta name="msapplication-TileColor" content="{config.theme_color}">
    <meta name="msapplication-TileImage" content="/icons/icon-144.png">
    
    <!-- Apple touch icons -->
    <link rel="apple-touch-icon" href="/icons/icon-192.png">
    <link rel="apple-touch-icon" sizes="152x152" href="/icons/icon-152.png">
    <link rel="apple-touch-icon" sizes="180x180" href="/icons/icon-192.png">
    
    <!-- Favicon -->
    <link rel="icon" type="image/svg+xml" href="/icons/icon.svg">
    <link rel="icon" type="image/png" sizes="32x32" href="/icons/icon-32.png">
    <link rel="icon" type="image/png" sizes="16x16" href="/icons/icon-16.png">
    
    <!-- Preload critical resources -->
    <link rel="preload" href="/css/main.css" as="style">
    <link rel="preload" href="/js/main.js" as="script">
    <link rel="preload" href="/js/webrtc-client.js" as="script">
    
    <!-- DNS prefetch for APIs -->
    <link rel="dns-prefetch" href="//localhost:8080">
    
    <title>{config.name}</title>
</head>
<body>
    <div id="app"></div>
    
    <!-- Register Service Worker -->
    <script>
        if ('serviceWorker' in navigator) {{
            window.addEventListener('load', () => {{
                navigator.serviceWorker.register('/sw.js')
                    .then(registration => {{
                        console.log('SW registered:', registration.scope);
                        
                        // Check for updates
                        registration.addEventListener('updatefound', () => {{
                            const newWorker = registration.installing;
                            newWorker.addEventListener('statechange', () => {{
                                if (newWorker.state === 'installed' && navigator.serviceWorker.controller) {{
                                    // New version available
                                    if (confirm('New version available! Reload?')) {{
                                        window.location.reload();
                                    }}
                                }}
                            }});
                        }});
                        
                        // Check for updates every hour
                        setInterval(() => registration.update(), 3600000);
                    }})
                    .catch(error => console.log('SW registration failed:', error));
            }});
        }}
    </script>
    
    <!-- PWA Install Prompt -->
    <script>
        let deferredPrompt;
        window.addEventListener('beforeinstallprompt', (e) => {{
            e.preventDefault();
            deferredPrompt = e;
            showInstallButton();
        }});
        
        function showInstallButton() {{
            const btn = document.createElement('button');
            btn.textContent = 'Install App';
            btn.style.cssText = 'position:fixed;bottom:20px;right:20px;z-index:9999;padding:12px 20px;background:#58a6ff;color:white;border:none;border-radius:8px;font-weight:600;box-shadow:0 4px 12px rgba(0,0,0,0.3)';
            btn.onclick = async () => {{
                if (deferredPrompt) {{
                    deferredPrompt.prompt();
                    const {{ outcome }} = await deferredPrompt.userChoice;
                    if (outcome === 'accepted') {{
                        console.log('User accepted install');
                    }}
                    deferredPrompt = null;
                    document.getElementById('install-btn').remove();
                }}
            }};
            btn.id = 'install-btn';
            document.body.appendChild(btn);
        }}
    </script>
    
    <div id="app"></div>
    
    <!-- Load main app -->
    <script src="/js/main.js" defer></script>
</body>
</html>
        """


# Utility functions for PWA
def generate_icon_svg(size: int = 512, primary_color: str = "#58a6ff", secondary_color: str = "#a371f7") -> str:
    """Generate SVG icon for any size"""
    return f"""
<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}" xmlns="http://www.w3.org/2000/svg">
    <defs>
        <linearGradient id="grad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" style="stop-color:{primary_color};stop-opacity:1" />
            <stop offset="100%" style="stop-color:{secondary_color};stop-opacity:1" />
        </defs>
    </defs>
    <rect width="{size}" height="{size}" rx="{size//8}" fill="url(#grad)"/>
    <circle cx="{size//2}" cy="{size//2 - size//16}" r="{size//4}" fill="none" stroke="white" stroke-width="{max(1, size//32)}" stroke-dasharray="{size//4} {size//4}" stroke-dashoffset="{size//8}">
        <animate attributeName="stroke-dashoffset" from="{size//4}" to="0" dur="2s" repeatCount="indefinite"/>
    </circle>
    <text x="{size//2}" y="{size//2 + size//16}" text-anchor="middle" fill="white" font-size="{size//3}" font-family="system-ui, sans-serif" font-weight="bold">AI</text>
</svg>
        """


def generate_all_icons(static_dir: str = "./pwa_assets/icons") -> None:
    """Generate all required icon sizes"""
    sizes = [72, 96, 128, 144, 152, 192, 384, 512]
    Path(static_dir).mkdir(parents=True, exist_ok=True)
    
    for size in sizes:
        svg = generate_icon_svg(size)
        svg_path = Path(static_dir) / f"icon-{size}.svg"
        svg_path.write_text(svg)
        print(f"Generated {svg_path}")
    
    # Generate manifest
    config = PWAConfig()
    pwa_manager = PWAManager(config)
    manifest = pwa_manager.generate_manifest()
    manifest_path = Path(static_dir).parent / "manifest.json"
    manifest_path.write_text(manifest)
    print(f"Generated {manifest_path}")


# Export
__all__ = [
    "PWAConfig",
    "PWAManager",
    "PWAServer",
    "generate_pwa_html",
    "generate_icon_svg",
    "generate_all_icons",
]