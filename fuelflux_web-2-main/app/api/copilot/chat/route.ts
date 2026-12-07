import { NextRequest, NextResponse } from 'next/server';
import {
  getGeminiModelName,
  isGeminiConfigured,
  queryServerGemini,
  GeminiServerHistoryTurn,
} from '@/lib/geminiServer';

const RATE_WINDOW_MS = 60_000;
const RATE_MAX_REQUESTS = 20;
const routeRateBuckets = new Map<string, number[]>();

function hasSessionToken(req: NextRequest): boolean {
  const authHeader = req.headers.get('authorization') || '';
  if (authHeader.startsWith('Bearer ') && authHeader.slice(7).trim().length > 10) {
    return true;
  }
  const ownerCookie = req.cookies.get('fuelflux_accessToken')?.value || '';
  const adminCookie = req.cookies.get('fuelflux_admin_accessToken')?.value || '';
  return ownerCookie.trim().length > 10 || adminCookie.trim().length > 10;
}

function checkRateLimit(clientKey: string): { allowed: boolean; retryAfterSec: number } {
  const now = Date.now();
  const timestamps = (routeRateBuckets.get(clientKey) || []).filter((ts) => now - ts < RATE_WINDOW_MS);
  if (timestamps.length >= RATE_MAX_REQUESTS) {
    const retryAfterSec = Math.max(1, Math.ceil((timestamps[0] + RATE_WINDOW_MS - now) / 1000));
    routeRateBuckets.set(clientKey, timestamps);
    return { allowed: false, retryAfterSec };
  }
  timestamps.push(now);
  routeRateBuckets.set(clientKey, timestamps);
  return { allowed: true, retryAfterSec: 0 };
}

export async function GET() {
  return NextResponse.json({
    gemini_configured: isGeminiConfigured(),
    model: getGeminiModelName(),
  });
}

export async function POST(req: NextRequest) {
  if (!hasSessionToken(req)) {
    return NextResponse.json({ detail: 'Authentication required for Copilot fallback.' }, { status: 401 });
  }

  const clientIp = (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim() || 'local';
  const rl = checkRateLimit(clientIp);
  if (!rl.allowed) {
    return NextResponse.json(
      { detail: 'Too many Copilot requests. Please retry shortly.' },
      { status: 429, headers: { 'Retry-After': String(rl.retryAfterSec) } }
    );
  }

  let body: any;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ detail: 'Invalid JSON request body.' }, { status: 400 });
  }

  const message = typeof body?.message === 'string' ? body.message.trim() : '';
  if (!message) {
    return NextResponse.json({ detail: 'Message cannot be empty.' }, { status: 400 });
  }
  if (message.length > 1500) {
    return NextResponse.json({ detail: 'Message exceeds 1500 characters.' }, { status: 400 });
  }

  const rawHistory = Array.isArray(body?.history) ? body.history : [];
  const history: GeminiServerHistoryTurn[] = rawHistory
    .slice(-10)
    .filter((item: any) => item && (item.role === 'user' || item.role === 'assistant') && typeof item.content === 'string')
    .map((item: any) => ({
      role: item.role,
      content: item.content.slice(0, 1500),
      topic: typeof item.topic === 'string' ? item.topic.slice(0, 40) : undefined,
    }));

  const result = await queryServerGemini({ message, history });
  return NextResponse.json(result);
}
