import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  ANNUAL_PRICING,
  MONTHLY_PRICING,
  calculateAnnualSavings,
  calculateCompanyPricing,
  formatInr,
} from '../lib/pricing.ts';
import {
  SUBSCRIPTION_PAYMENT_METHODS,
  canAccessFeature,
  computePlanScannerTotals,
  getRequiredPlanLabel,
  hasActiveSubscription,
  isPaymentMethodEnabled,
  normalizeSubscriptionState,
} from '../lib/subscriptionPermissions.ts';

const here = path.dirname(fileURLToPath(import.meta.url));

test('Official monthly and annual subscription rates match authoritative GST pricing', () => {
  assert.equal(MONTHLY_PRICING.core, 6000);
  assert.equal(ANNUAL_PRICING.core, 64800);
  assert.equal(MONTHLY_PRICING.allFeatures, 8000);
  assert.equal(ANNUAL_PRICING.allFeatures, 86400);

  assert.equal(Math.round(MONTHLY_PRICING.core * 1.18), 7080);
  assert.equal(Math.round(ANNUAL_PRICING.core * 1.18), 76464);
  assert.equal(Math.round(MONTHLY_PRICING.allFeatures * 1.18), 9440);
  assert.equal(Math.round(ANNUAL_PRICING.allFeatures * 1.18), 101952);

  assert.equal(calculateAnnualSavings(MONTHLY_PRICING.core, ANNUAL_PRICING.core), 7200);
  assert.equal(calculateAnnualSavings(MONTHLY_PRICING.allFeatures, ANNUAL_PRICING.allFeatures), 9600);
});

test('Subscription, FuelFlux Scanner, public pricing, and admin subscription UI expose monthly/annual & UPI-only checkout cleanly', () => {
  const subPage = fs.readFileSync(path.resolve(here, '../app/dashboard/subscription/page.tsx'), 'utf8');
  const scannerModal = fs.readFileSync(path.resolve(here, '../components/dashboard/FuelFluxScannerModal.tsx'), 'utf8');
  const publicPage = fs.readFileSync(path.resolve(here, '../app/(public)/page.tsx'), 'utf8');
  const aboutPage = fs.readFileSync(path.resolve(here, '../app/(public)/about/page.tsx'), 'utf8');
  const adminSubPage = fs.readFileSync(path.resolve(here, '../app/admin/subscriptions/page.tsx'), 'utf8');

  assert.match(subPage, /billingCycle/);
  assert.match(subPage, /selectedPlanKey/);
  assert.match(subPage, /selectedPaymentMethod/);
  assert.match(subPage, /sub-pump-select/);
  assert.match(subPage, /sub-plan-select/);
  assert.match(subPage, /FuelFluxScannerModal/);
  assert.match(scannerModal, /subscriptionsService[\s\S]*\.getPaymentConfig\(/);
  assert.match(scannerModal, /Direct UPI Number \/ QR Scanner/);
  assert.match(scannerModal, /Auto-Amount/);
  assert.match(scannerModal, /upi:\/\/pay\?pa=/);
  assert.doesNotMatch(scannerModal, /Static Bank QR/);
  assert.match(scannerModal, /₹0/);
  assert.match(scannerModal, /subscriptionsService\.createOrder\([\s\S]*pumpId,[\s\S]*activePlan\.id,[\s\S]*billingCycle,[\s\S]*'upi'/);
  assert.match(scannerModal, /fd\.append\('billing_cycle',\s*billingCycle\)/);
  assert.match(scannerModal, /Coming Soon/);

  assert.match(publicPage, /pricingCycle/);
  assert.match(publicPage, /ANNUAL_PRICING/);
  assert.doesNotMatch(publicPage, /Free Trial/i);
  assert.doesNotMatch(publicPage, /Starter/i);
  assert.doesNotMatch(subPage, /Starter/i);
  assert.doesNotMatch(aboutPage, /Free Trial/i);

  assert.match(adminSubPage, /Annual Price/);
  assert.match(adminSubPage, /value="annual"/);
  assert.doesNotMatch(adminSubPage, /trial_days/i);
});

test('Subscription payment methods enable only UPI and mark all others Coming Soon', () => {
  const active = SUBSCRIPTION_PAYMENT_METHODS.filter((m) => m.enabled);
  const disabled = SUBSCRIPTION_PAYMENT_METHODS.filter((m) => !m.enabled);
  assert.deepEqual(
    active.map((m) => m.id),
    ['upi']
  );
  assert.ok(disabled.length >= 4);
  for (const method of disabled) {
    assert.equal(method.status, 'coming_soon');
    assert.equal(method.badge, 'Coming Soon');
    assert.equal(isPaymentMethodEnabled(method.id), false);
  }
  assert.equal(isPaymentMethodEnabled('upi'), true);
});

test('FuelFlux Scanner dynamic pricing and centralized permission checks exclude free trials', () => {
  const corePlan = { price_monthly: 6000, price_annual: 64800, gst_rate: 18 };
  const allPlan = { price_monthly: 8000, price_annual: 86400, gst_rate: 18 };

  assert.equal(computePlanScannerTotals(corePlan, 'monthly')?.total_amount, 7080);
  assert.equal(computePlanScannerTotals(corePlan, 'annual')?.total_amount, 76464);
  assert.equal(computePlanScannerTotals(allPlan, 'monthly')?.total_amount, 9440);
  assert.equal(computePlanScannerTotals(allPlan, 'annual')?.total_amount, 101952);

  assert.equal(hasActiveSubscription({ status: 'trial', features: { inventory: true } }), false);
  assert.equal(canAccessFeature({ status: 'trial', features: { inventory: true } }, 'inventory'), false);
  assert.equal(normalizeSubscriptionState({ status: 'pending_verification' }), 'PAYMENT_PENDING');
  assert.equal(normalizeSubscriptionState({ status: 'payment_failed' }), 'PAYMENT_FAILED');
  assert.equal(canAccessFeature({ status: 'active', features: { inventory: true, hydrotesting: false } }, 'inventory'), true);
  assert.equal(canAccessFeature({ status: 'active', features: { inventory: true, hydrotesting: false } }, 'hydrotesting'), false);
  assert.equal(getRequiredPlanLabel('inventory'), 'Core Station Suite');
  assert.equal(getRequiredPlanLabel('hydrotesting'), 'All Features Plan');
});

test('Company pricing charges each of the first 20 pumps at 8000', () => {
  for (const count of [1, 10, 19, 20]) {
    const quote = calculateCompanyPricing(count);
    assert.equal(quote.subtotal, count * 8000);
    assert.equal(quote.additionalPumps, 0);
    assert.equal(quote.total, count * 9440);
  }
});

test('only pumps beyond 20 receive the 6000 additional-pump rate', () => {
  const quote = calculateCompanyPricing(21);
  assert.equal(quote.firstTierPumps, 20);
  assert.equal(quote.additionalPumps, 1);
  assert.equal(quote.subtotal, 166000);
  assert.equal(quote.gst, 29880);
  assert.equal(quote.total, 195880);
  assert.equal(calculateCompanyPricing(25).subtotal, 190000);
  assert.equal(formatInr(quote.total), '₹1,95,880');
});

test('invalid pump counts cannot produce a quote', () => {
  for (const count of [0, -1, 1.5, NaN, Infinity, Number.MAX_SAFE_INTEGER]) {
    assert.throws(() => calculateCompanyPricing(count), RangeError);
  }
});

test('Dashboard overview, marquee, and live telemetry contain zero fake baselines or random timers', () => {
  const dashPage = fs.readFileSync(path.resolve(here, '../app/dashboard/page.tsx'), 'utf8');
  const stockSection = fs.readFileSync(path.resolve(here, '../components/dashboard/LiveStockMarketSection.tsx'), 'utf8');
  const marquee = fs.readFileSync(path.resolve(here, '../components/dashboard/LiveMarketMarquee.tsx'), 'utf8');

  assert.doesNotMatch(dashPage, /revenuePulse|Math\.random\(\)|Math\.max\(data\.stats\?\.today_sales_count\s*\?\?\s*0,\s*12\)/);
  assert.match(dashPage, /fetchDashboardOverview\(selectedPump\.id\)/);
  assert.doesNotMatch(stockSection, /28500|Math\.random\(\)|generateInitialOrders/);
  assert.doesNotMatch(marquee, /Math\.random\(\)|104\.25|92\.80|LATENCY:\s*.*12ms/);
});
