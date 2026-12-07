import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

function parseJwtPayload(
  token: string | undefined,
  enforceExpiry = true
): { roles?: string[]; scope?: string; exp?: number } | null {
  if (!token) return null;
  try {
    const parts = token.split('.');
    if (parts.length < 2) return null;
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4);
    const json = atob(padded);
    const parsed = JSON.parse(json);
    if (enforceExpiry && typeof parsed?.exp === 'number' && parsed.exp * 1000 <= Date.now()) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  if (
    pathname.startsWith('/_next') ||
    pathname.startsWith('/api/') ||
    pathname.includes('/favicon.ico') ||
    pathname.includes('/.well-known/')
  ) {
    return NextResponse.next();
  }

  // 1. Admin portal protection (strict 2FA admin scope required; never leak /admin SSR)
  if (pathname.startsWith('/admin')) {
    if (pathname === '/admin/login') {
      return NextResponse.next();
    }
    const adminToken = request.cookies.get('fuelflux_admin_accessToken')?.value;
    const adminPayload = parseJwtPayload(adminToken);
    if (!adminPayload || adminPayload.scope !== 'admin') {
      const adminLoginUrl = new URL('/admin/login', request.url);
      adminLoginUrl.searchParams.set('redirect', pathname);
      return NextResponse.redirect(adminLoginUrl);
    }
    return NextResponse.next();
  }

  // 2. Employee portal protection (render /employee/login directly; guard subroutes by token)
  if (pathname.startsWith('/employee')) {
    if (pathname === '/employee/login') {
      return NextResponse.next();
    }
    const empToken = request.cookies.get('fuelflux_employee_accessToken')?.value;
    const empPayload = parseJwtPayload(empToken);
    if (!empPayload || empPayload.scope !== 'attendant') {
      const empLoginUrl = new URL('/employee/login', request.url);
      empLoginUrl.searchParams.set('redirect', pathname);
      return NextResponse.redirect(empLoginUrl);
    }
    return NextResponse.next();
  }

  // 3. Main portals (/dashboard, /investor, /logistic)
  const portalRequirements: Array<{ prefix: string; role: string }> = [
    { prefix: '/dashboard', role: 'pump_owner' },
    { prefix: '/investor', role: 'investor' },
    { prefix: '/logistic', role: 'logistic' },
  ];

  const matchedPortal = portalRequirements.find((p) => pathname.startsWith(p.prefix));
  if (!matchedPortal) {
    return NextResponse.next();
  }

  const accessToken = request.cookies.get('fuelflux_accessToken')?.value;
  const refreshToken = request.cookies.get('fuelflux_refreshToken')?.value;
  const payload = parseJwtPayload(accessToken);

  if (!accessToken || !refreshToken || !payload) {
    const loginUrl = new URL('/login', request.url);
    loginUrl.searchParams.set('redirect', pathname);
    return NextResponse.redirect(loginUrl);
  }

  const roles: string[] = Array.isArray(payload.roles) ? payload.roles : [];
  const isAdmin = roles.includes('admin') || roles.includes('superadmin');
  if (!isAdmin && !roles.includes(matchedPortal.role)) {
    const fallbackRoute = roles.includes('pump_owner')
      ? '/dashboard'
      : roles.includes('logistic')
      ? '/logistic/dashboard'
      : roles.includes('investor')
      ? '/investor'
      : '/select-role';
    return NextResponse.redirect(new URL(fallbackRoute, request.url));
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    '/((?!_next/static|_next/image|favicon.ico|public).*)',
  ],
};
