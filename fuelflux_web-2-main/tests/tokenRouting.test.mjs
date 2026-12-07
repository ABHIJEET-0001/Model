import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import {
  getPortalTokenType,
  isAdminAuthEndpoint,
  isAdminRouteUrl,
  isEmployeeRouteUrl,
  normalizeApiPath,
} from '../lib/tokenRouting.ts';

test('normalizeApiPath strips origin, /api/v1, query strings, and hashes', () => {
  assert.equal(normalizeApiPath('/user-wallet/admin/transactions?page=1&limit=20'), '/user-wallet/admin/transactions');
  assert.equal(normalizeApiPath('/api/v1/user-wallet/admin/transactions'), '/user-wallet/admin/transactions');
  assert.equal(normalizeApiPath('https://api.fuelflux.in/api/v1/admin/users?active=true#top'), '/admin/users');
  assert.equal(normalizeApiPath('wallet/settle?pump_id=abc'), '/wallet/settle');
});

test('routes /user-wallet/admin/transactions and admin endpoints to admin token', () => {
  assert.equal(isAdminRouteUrl('/user-wallet/admin/transactions'), true);
  assert.equal(isAdminRouteUrl('/user-wallet/admin/transactions?page=2'), true);
  assert.equal(isAdminRouteUrl('/api/v1/user-wallet/admin/transactions'), true);
  assert.equal(isAdminRouteUrl('/wallet/settle?pump_id=pump1'), true);
  assert.equal(isAdminRouteUrl('/admin/dashboard'), true);

  assert.equal(getPortalTokenType('/user-wallet/admin/transactions'), 'admin');
  assert.equal(getPortalTokenType('/admin/subscriptions/plans'), 'admin');
  assert.equal(getPortalTokenType('/wallet/settle?pump_id=1'), 'admin');
});

test('identifies admin auth endpoints without redirecting unauthenticated 401s', () => {
  assert.equal(isAdminAuthEndpoint('/admin/auth/login'), true);
  assert.equal(isAdminAuthEndpoint('/admin/auth/verify-2fa'), true);
  assert.equal(isAdminAuthEndpoint('/admin/auth/resend-otp'), true);
  assert.equal(isAdminAuthEndpoint('/user-wallet/admin/transactions'), false);
  assert.equal(isAdminAuthEndpoint('/admin/users'), false);
});

test('preserves employee and pump_owner portal routing isolation', () => {
  assert.equal(isEmployeeRouteUrl('/employee/attendance'), true);
  assert.equal(isEmployeeRouteUrl('/auth/employee-login'), true);
  assert.equal(isEmployeeRouteUrl('/shifts/my-schedule'), true);
  assert.equal(isEmployeeRouteUrl('/announcements/employee'), true);

  assert.equal(getPortalTokenType('/employee/attendance'), 'employee');
  assert.equal(getPortalTokenType('/auth/employee-login'), 'employee');

  assert.equal(getPortalTokenType('/user-wallet/balance'), 'pump_owner');
  assert.equal(getPortalTokenType('/user-wallet/transactions'), 'pump_owner');
  assert.equal(getPortalTokenType('/wallet/summary?pump_id=1'), 'pump_owner');
  assert.equal(getPortalTokenType('/inventory/items?pump_id=1'), 'pump_owner');
});

test('ownerWalletService routes markGatewaySettled via backendApi and owner wallet ops via authService', () => {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const ownerWalletPath = path.resolve(here, '../services/ownerWallet.service.ts');
  const src = fs.readFileSync(ownerWalletPath, 'utf8');

  assert.match(src, /import\s+\{\s*backendApi\s*\}\s+from\s+['"]@\/lib\/backendApi['"]/);
  assert.match(src, /markGatewaySettled[\s\S]*backendApi\.post\(\s*['"]\/wallet\/settle['"]/);
  assert.match(src, /getWalletSummary[\s\S]*api\(\)\.get\(\s*['"]\/wallet\/summary['"]/);
  assert.match(src, /createRechargeOrder[\s\S]*api\(\)\.post\(/);
  assert.match(src, /rechargeWallet[\s\S]*api\(\)\.post\(/);
});

