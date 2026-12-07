/**
 * Portal token routing helpers shared by backendApi request/response interceptors
 * and unit tests.
 */

export type PortalTokenType = 'admin' | 'employee' | 'pump_owner';

/**
 * Strip origin, `/api/v1` prefix, query parameters, and fragments so route
 * matching behaves consistently for relative or full URLs.
 */
export function normalizeApiPath(url?: string): string {
  if (!url) return '';

  let path = url.trim();
  if (/^https?:\/\//i.test(path)) {
    try {
      path = new URL(path).pathname;
    } catch {
      // Fall back to string normalization
    }
  }

  path = path.split('#')[0].split('?')[0];
  if (!path.startsWith('/')) {
    path = `/${path}`;
  }
  if (path === '/api/v1') {
    return '/';
  }
  if (path.startsWith('/api/v1/')) {
    path = path.slice('/api/v1'.length);
  }
  return path;
}

function matchesPrefix(path: string, prefix: string): boolean {
  return path === prefix || path.startsWith(`${prefix}/`);
}

export function isAdminAuthEndpoint(url?: string): boolean {
  const path = normalizeApiPath(url);
  return (
    path === '/admin/auth/login' ||
    path === '/admin/auth/verify-2fa' ||
    path === '/admin/auth/resend-otp'
  );
}

export function isAdminRouteUrl(url?: string): boolean {
  const path = normalizeApiPath(url);
  return (
    matchesPrefix(path, '/admin') ||
    matchesPrefix(path, '/user-wallet/admin') ||
    matchesPrefix(path, '/wallet/settle')
  );
}

export function isEmployeeRouteUrl(url?: string): boolean {
  const path = normalizeApiPath(url);
  return (
    matchesPrefix(path, '/employee') ||
    path === '/auth/employee-login' ||
    matchesPrefix(path, '/shifts/my-schedule') ||
    path === '/announcements/employee'
  );
}

export function getPortalTokenType(url?: string): PortalTokenType {
  if (isAdminRouteUrl(url)) return 'admin';
  if (isEmployeeRouteUrl(url)) return 'employee';
  return 'pump_owner';
}

