import { MetadataRoute } from 'next';

export default function sitemap(): MetadataRoute.Sitemap {
  const baseUrl = process.env.NEXT_PUBLIC_APP_URL || 'https://fuelflux.com';
  const routes = [
    '',
    '/about',
    '/support',
    '/privacy',
    '/terms',
    '/api-docs',
    '/solutions/anpr-camera-sync',
    '/solutions/dispenser-crm',
    '/solutions/logistics-fleet',
    '/solutions/shift-attendance',
    '/solutions/wet-stock-telemetry',
    '/login',
    '/register',
  ];

  return routes.map((route) => ({
    url: `${baseUrl}${route}`,
    lastModified: new Date(),
    changeFrequency: (route === '' ? 'daily' : 'weekly') as 'daily' | 'weekly',
    priority: route === '' ? 1.0 : route.startsWith('/solutions') ? 0.8 : 0.6,
  }));
}
