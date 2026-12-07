import { MetadataRoute } from 'next';

export default function robots(): MetadataRoute.Robots {
  const baseUrl = process.env.NEXT_PUBLIC_APP_URL || 'https://fuelflux.com';
  return {
    rules: {
      userAgent: '*',
      allow: '/',
      disallow: ['/admin/', '/dashboard/', '/logistic/', '/employee/', '/api/'],
    },
    sitemap: `${baseUrl}/sitemap.xml`,
  };
}
