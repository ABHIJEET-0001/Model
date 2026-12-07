'use client';

import React, { useEffect, useState, useCallback, Suspense } from 'react';
import Script from 'next/script';
import { CompanyPricing } from '@/components/shared/CompanyPricing';
import { ANNUAL_PRICING, calculateAnnualSavings, formatInr, MONTHLY_PRICING } from '@/lib/pricing';
import { useSearchParams } from 'next/navigation';
import {
  Check,
  X,
  Crown,
  Clock,
  QrCode,
  Smartphone,
  Lock,
  FileText,
  Download,
  Mail,
  Info,
  Building2,
  Upload,
  Eye,
  AlertCircle,
  ShieldCheck,
} from 'lucide-react';
import { usePumpStore } from '@/stores/pumps.store';
import { toast } from '@/components/feedback/Toast';
import { FuelFluxScannerModal } from '@/components/dashboard/FuelFluxScannerModal';
import {
  SUBSCRIPTION_PAYMENT_METHODS,
  computePlanScannerTotals,
  hasActiveSubscription,
  isPaymentMethodEnabled,
  normalizeSubscriptionState,
} from '@/lib/subscriptionPermissions';
import {
  subscriptionsService,
  SubscriptionPlanItem,
  SubscriptionInvoiceItem,
  SubscriptionPaymentItem,
} from '@/services/subscriptions.service';

interface CurrentSub {
  status: string;
  subscription_state?: string;
  plan: { id?: string; slug?: string | null; name: string } | null;
  pending_payment?: SubscriptionPaymentItem | null;
  latest_payment?: SubscriptionPaymentItem | null;
  message?: string;
}

const FEATURE_LABELS: Record<string, string> = {
  sales: 'Sales Register',
  inventory: 'Inventory Management',
  crm: 'Customer CRM',
  udhaar: 'Credit / Udhaar System',
  analytics: 'Analytics & Reports',
  accounting: 'Accounting Module',
  logistic: 'Logistics Integration',
  multi_pump: 'Multiple Pumps',
  api_access: 'API Access',
  priority_support: 'Priority Support',
  hydrotesting: 'Hydrotesting & Safety — Coming Soon',
};

declare global {
  interface Window {
    Razorpay: any;
  }
}

function SubscriptionPlansContent() {
  const searchParams = useSearchParams();
  const requestedPlanSlug = (searchParams.get('plan') || '').toLowerCase();
  const { pumps, selectedPump, setSelectedPump, initializePumps, isInitialized } = usePumpStore();
  const pumpId = selectedPump?.id || pumps?.[0]?.id;

  const [plans, setPlans] = useState<SubscriptionPlanItem[]>([]);
  const [currentSub, setCurrentSub] = useState<CurrentSub | null>(null);
  const [invoices, setInvoices] = useState<SubscriptionInvoiceItem[]>([]);
  const [payments, setPayments] = useState<SubscriptionPaymentItem[]>([]);
  const [selectedPlanKey, setSelectedPlanKey] = useState<string>('');
  const [selectedPaymentMethod, setSelectedPaymentMethod] = useState<string>('upi');
  const [billingCycle, setBillingCycle] = useState<'monthly' | 'annual'>('monthly');
  const [loading, setLoading] = useState(true);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [resendingId, setResendingId] = useState<string | null>(null);

  // FuelFlux Scanner modal state (UPI & manual UPI receipt)
  const [scannerModal, setScannerModal] = useState<{
    plan: SubscriptionPlanItem;
    mode: 'upi' | 'manual';
  } | null>(null);

  // Receipt preview modal state
  const [previewReceipt, setPreviewReceipt] = useState<{
    url: string;
    contentType: string;
    title: string;
  } | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const plansList = await subscriptionsService.getPlans();
      setPlans(plansList);

      if (pumpId) {
        const [subData, invList, payList] = await Promise.all([
          subscriptionsService.getMySubscription(pumpId),
          subscriptionsService.getMyInvoices(pumpId),
          subscriptionsService.getMyPayments(pumpId),
        ]);
        setCurrentSub(subData);
        setInvoices(invList);
        setPayments(payList);
      } else {
        setCurrentSub(null);
        const [invList, payList] = await Promise.all([
          subscriptionsService.getMyInvoices(),
          subscriptionsService.getMyPayments(),
        ]);
        setInvoices(invList);
        setPayments(payList);
      }
    } catch {
      toast.error('Failed to load subscription plans.');
    } finally {
      setLoading(false);
    }
  }, [pumpId]);

  useEffect(() => {
    if (!isInitialized) {
      void initializePumps();
    }
  }, [isInitialized, initializePumps]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const matchesRequestedPlan = useCallback(
    (plan: SubscriptionPlanItem) => {
      if (!requestedPlanSlug) return false;
      const slug = (plan.slug || '').toLowerCase();
      if (slug && slug === requestedPlanSlug) return true;
      if (requestedPlanSlug === 'standard') return slug === 'core';
      if (['professional', 'pro', 'bundle', 'all-features', 'full'].includes(requestedPlanSlug)) {
        return slug === 'hydrotesting';
      }
      return plan.name.toLowerCase().includes(requestedPlanSlug);
    },
    [requestedPlanSlug]
  );

  // Sync default selected plan cleanly once plans load
  useEffect(() => {
    if (plans.length === 0) return;
    if (selectedPlanKey === 'company' || plans.some((p) => p.id === selectedPlanKey)) {
      return;
    }
    const requested = plans.find((p) => matchesRequestedPlan(p));
    const current = currentSub?.plan?.id ? plans.find((p) => p.id === currentSub.plan?.id) : null;
    const preferred = requested || current || plans.find((p) => p.slug === 'core') || plans[0];
    if (preferred) {
      setSelectedPlanKey(preferred.id);
    }
  }, [plans, selectedPlanKey, currentSub?.plan?.id, matchesRequestedPlan]);

  const handleOpenScanner = (plan: SubscriptionPlanItem, mode: 'upi' | 'manual' = 'upi') => {
    if (!pumpId) {
      toast.error('Please add or select a fuel station pump before subscribing.');
      return;
    }
    if (!isPaymentMethodEnabled(selectedPaymentMethod)) {
      toast.info('Only UPI payments are currently active. Other methods are Coming Soon.');
      return;
    }
    setSelectedPlanKey(plan.id);
    setScannerModal({ plan, mode });
  };

  const handlePaymentMethodSelect = (methodId: string) => {
    if (!isPaymentMethodEnabled(methodId)) {
      toast.info('This payment method is Coming Soon. Select UPI to proceed.');
      return;
    }
    setSelectedPaymentMethod('upi');
  };

  const handleDownloadPdf = async (inv: SubscriptionInvoiceItem) => {
    setDownloadingId(inv.id);
    try {
      await subscriptionsService.downloadInvoicePdf(inv.id, inv.invoice_number);
      toast.success(`Downloaded ${inv.invoice_number}.pdf`);
    } catch {
      toast.error('Failed to download PDF invoice.');
    } finally {
      setDownloadingId(null);
    }
  };

  const handleResendEmail = async (inv: SubscriptionInvoiceItem) => {
    setResendingId(inv.id);
    try {
      const res = await subscriptionsService.resendInvoiceEmail(inv.id);
      toast.success(res?.message || `Invoice emailed!`);
    } catch {
      toast.error('Failed to email invoice.');
    } finally {
      setResendingId(null);
    }
  };

  const handleViewMyReceipt = async (paymentId: string, label: string) => {
    try {
      const blob = await subscriptionsService.fetchMyReceiptBlob(paymentId);
      setPreviewReceipt({ url: blob.url, contentType: blob.contentType, title: label });
    } catch {
      toast.error('Unable to load uploaded receipt.');
    }
  };

  const normalizedSubState = normalizeSubscriptionState(currentSub);
  const isCurrentPlan = (plan: SubscriptionPlanItem) =>
    hasActiveSubscription(currentSub) && currentSub?.plan?.name === plan.name;

  const selectedPlanObj =
    selectedPlanKey === 'company'
      ? null
      : plans.find((p) => p.id === selectedPlanKey) || plans[0] || null;
  const selectedPlanTotals = computePlanScannerTotals(selectedPlanObj, billingCycle);

  return (
    <div className="space-y-8">
      <Script
        src="https://checkout.razorpay.com/v1/checkout.js"
        strategy="afterInteractive"
        onError={() => toast.error('Failed to load payment gateway script.')}
      />

      {/* Header */}
      <div className="text-center space-y-2 max-w-2xl mx-auto">
        <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">
          Choose Your FuelFlux Plan
        </h1>
        <p className="text-xs text-slate-500 font-semibold">
          Core Station Suite ({formatInr(MONTHLY_PRICING.core)}/mo or {formatInr(ANNUAL_PRICING.core)}/yr) &amp; All Features Plan ({formatInr(MONTHLY_PRICING.allFeatures)}/mo or {formatInr(ANNUAL_PRICING.allFeatures)}/yr). Hydrotesting &amp; Safety — Coming Soon. All plans +18% GST.
        </p>
        <div className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-amber-50 border border-amber-200 text-amber-800 text-[11px] font-bold">
          <Info className="h-3.5 w-3.5 shrink-0" />
          Infrastructure costing (cameras, servers & cloud hosting) is billed separately.
        </div>
      </div>

      {/* Pump Selection Warning */}
      {!pumpId && !loading && (
        <div className="max-w-2xl mx-auto rounded-2xl p-4 bg-orange-50 border border-orange-200 flex items-center justify-center gap-2 text-xs font-bold text-orange-700">
          <Building2 className="h-4 w-4 shrink-0" />
          No pump selected yet. Create or select a pump in Pumps to activate a plan.
        </div>
      )}

      {/* Current Plan & Verification Status Banner */}
      {currentSub && normalizedSubState === 'PAYMENT_PENDING' && (
        <div className="max-w-3xl mx-auto rounded-2xl p-4 bg-indigo-50 text-indigo-900 border border-indigo-200 flex items-center justify-between gap-3 flex-wrap text-xs">
          <div className="flex items-center gap-3">
            <Clock className="h-5 w-5 text-indigo-600 shrink-0" />
            <div>
              <div className="font-extrabold">
                UPI Payment Pending Verification ({currentSub.plan?.name || 'Plan'})
              </div>
              <div className="text-[11px] font-semibold text-indigo-700 mt-0.5">
                Ref:{' '}
                <span className="font-mono">
                  {currentSub.pending_payment?.transaction_reference ||
                    currentSub.pending_payment?.razorpay_order_id ||
                    '—'}
                </span>{' '}
                · Plan features remain locked until backend payment verification completes.
              </div>
            </div>
          </div>
          {currentSub.pending_payment?.has_receipt && currentSub.pending_payment?.id && (
            <button
              onClick={() =>
                handleViewMyReceipt(
                  currentSub.pending_payment!.id,
                  `Receipt (${currentSub.pending_payment!.transaction_reference || 'Submission'})`
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white border border-indigo-200 text-indigo-700 hover:bg-indigo-100 font-bold cursor-pointer"
            >
              <Eye className="h-3.5 w-3.5" /> View Receipt
            </button>
          )}
        </div>
      )}

      {currentSub && normalizedSubState === 'PAYMENT_FAILED' && (
        <div className="max-w-3xl mx-auto rounded-2xl p-4 bg-rose-50 text-rose-900 border border-rose-200 flex items-start gap-3 text-xs">
          <AlertCircle className="h-5 w-5 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-extrabold">
              UPI Payment Failed or Rejected ({currentSub.plan?.name || 'Plan'})
            </div>
            <div className="text-[11px] font-semibold text-rose-700 mt-0.5">
              {currentSub.latest_payment?.failure_reason ||
                currentSub.latest_payment?.rejection_reason ||
                currentSub.message ||
                'Verification failed.'}{' '}
              Use FuelFlux Scanner below to retry via UPI.
            </div>
          </div>
        </div>
      )}

      {currentSub && normalizedSubState === 'EXPIRED' && (
        <div className="max-w-3xl mx-auto rounded-2xl p-4 bg-amber-50 text-amber-900 border border-amber-200 flex items-start gap-3 text-xs">
          <Clock className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-extrabold">Subscription Expired</div>
            <div className="text-[11px] font-semibold text-amber-800 mt-0.5">
              {currentSub.message || 'Your previous plan expired. Renew via UPI in FuelFlux Scanner to unlock modules.'}
            </div>
          </div>
        </div>
      )}

      {currentSub && hasActiveSubscription(currentSub) && (
        <div className="max-w-2xl mx-auto rounded-2xl p-4 flex items-center justify-center gap-2 text-xs font-bold bg-emerald-50 text-emerald-700 border border-emerald-100">
          <ShieldCheck className="h-4 w-4" />
          {`Active Paid Plan: "${currentSub.plan?.name}" — Verified & Features Unlocked`}
        </div>
      )}

      {/* Interactive Subscription Selection Bar (Station + Plan + Billing Cycle + Payment Method) */}
      <div className="max-w-5xl mx-auto bg-white border border-slate-200 rounded-3xl p-5 shadow-xs space-y-5">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div>
            <h2 className="text-sm font-extrabold text-slate-900">
              Configure Your Subscription Selection
            </h2>
            <p className="text-[11px] font-semibold text-slate-500">
              Select your station, plan (6k Core, 8k All Features, or Company Pricing), billing cycle, and UPI payment method.
            </p>
          </div>
          {selectedPlanObj && selectedPlanTotals && (
            <div className="text-right">
              <span className="text-[10px] font-extrabold uppercase tracking-wider text-slate-400 block">
                Selected Total (incl. 18% GST)
              </span>
              <span className="text-lg font-black text-orange-600" data-testid="selected-plan-total">
                ₹{selectedPlanTotals.total_amount.toLocaleString('en-IN')}
                <span className="text-[11px] font-bold text-slate-500 ml-1">
                  /{billingCycle === 'annual' ? 'yr' : 'mo'}
                </span>
              </span>
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {/* Station Selector */}
          <div className="space-y-1.5">
            <label htmlFor="sub-pump-select" className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500 block">
              1. Fuel Station
            </label>
            <select
              id="sub-pump-select"
              value={pumpId || ''}
              onChange={(e) => {
                const picked = pumps.find((p) => p.id === e.target.value);
                if (picked) setSelectedPump(picked);
              }}
              disabled={pumps.length === 0}
              className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2.5 text-xs font-bold text-slate-800 outline-none focus:border-orange-500 cursor-pointer disabled:opacity-60"
            >
              {pumps.length === 0 ? (
                <option value="">No station created yet</option>
              ) : (
                pumps.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}{p.city ? ` (${p.city})` : ''}
                  </option>
                ))
              )}
            </select>
          </div>

          {/* Plan Selection Dropdown / Metric */}
          <div className="space-y-1.5">
            <label htmlFor="sub-plan-select" className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500 block">
              2. Subscription Plan
            </label>
            <select
              id="sub-plan-select"
              value={selectedPlanKey || selectedPlanObj?.id || ''}
              onChange={(e) => setSelectedPlanKey(e.target.value)}
              className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2.5 text-xs font-bold text-slate-800 outline-none focus:border-orange-500 cursor-pointer"
            >
              {plans.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} — ₹{p.price_monthly.toLocaleString('en-IN')}/mo
                </option>
              ))}
              <option value="company">Company Pricing — Multi-Station Fleet</option>
            </select>
          </div>

          {/* Billing Cycle Selector */}
          <div className="space-y-1.5">
            <span className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500 block">
              3. Billing Cycle
            </span>
            <div className="flex gap-1 bg-slate-100 p-1 rounded-xl border border-slate-200">
              {(['monthly', 'annual'] as const).map((cycle) => (
                <button
                  key={cycle}
                  type="button"
                  onClick={() => setBillingCycle(cycle)}
                  className={`flex-1 py-2 rounded-lg text-xs font-bold capitalize cursor-pointer outline-none transition-all ${
                    billingCycle === cycle
                      ? 'bg-white text-slate-900 shadow-sm'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  {cycle}{' '}
                  {cycle === 'annual' && (
                    <span className="text-emerald-600 ml-0.5 font-extrabold">(-10%)</span>
                  )}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* 4. Payment Method Selector */}
        <div className="space-y-2 pt-2 border-t border-slate-100">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-2">
              <QrCode className="h-4 w-4 text-orange-500" />
              <span className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500">
                4. Payment Method
              </span>
            </div>
            <span className="text-[10px] font-bold text-slate-500">
              UPI via FuelFlux Scanner is active · Other methods coming soon
            </span>
          </div>
          <div className="flex flex-wrap gap-2">
            {SUBSCRIPTION_PAYMENT_METHODS.map((method) => {
              const isSelected = selectedPaymentMethod === method.id && method.enabled;
              return (
                <button
                  key={method.id}
                  type="button"
                  disabled={!method.enabled}
                  aria-disabled={!method.enabled}
                  aria-pressed={isSelected}
                  onClick={() => handlePaymentMethodSelect(method.id)}
                  className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border text-xs font-bold transition-all ${
                    isSelected
                      ? 'bg-orange-50 border-orange-500 text-orange-900 ring-2 ring-orange-500/20 cursor-pointer'
                      : method.enabled
                      ? 'bg-white border-slate-200 text-slate-700 hover:border-orange-300 cursor-pointer'
                      : 'bg-slate-50 border-slate-200 text-slate-400 cursor-not-allowed opacity-75'
                  }`}
                >
                  {method.enabled ? <Smartphone className="h-3.5 w-3.5 text-orange-600" /> : <Lock className="h-3 w-3" />}
                  <span>{method.label}</span>
                  <span
                    className={`text-[9px] font-extrabold uppercase px-1.5 py-0.5 rounded-full ${
                      method.enabled
                        ? 'bg-emerald-100 text-emerald-700'
                        : 'bg-amber-100 text-amber-800'
                    }`}
                  >
                    {method.enabled ? (isSelected ? 'Selected' : 'Active') : method.badge || 'Coming Soon'}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Summary Action Footer */}
        <div className="pt-3 border-t border-slate-100 flex items-center justify-between flex-wrap gap-3">
          {selectedPlanKey === 'company' ? (
            <>
              <div className="text-xs font-semibold text-slate-600">
                <strong className="text-slate-900">Company Pricing</strong> selected — configure multi-pump volume (20+ stations) in the calculator below.
              </div>
              <a
                href="#company-pricing-section"
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold transition-colors"
              >
                <Building2 className="h-4 w-4" /> Configure Company Quote
              </a>
            </>
          ) : selectedPlanObj && selectedPlanTotals ? (
            <>
              <div className="text-xs font-semibold text-slate-600">
                Ready for <strong className="text-slate-900">{selectedPump?.name || 'selected station'}</strong>:{' '}
                <strong className="text-slate-900">{selectedPlanObj.name}</strong> ({billingCycle}) via{' '}
                <strong className="text-orange-700 uppercase">{selectedPaymentMethod}</strong>
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                <button
                  type="button"
                  onClick={() => handleOpenScanner(selectedPlanObj, 'upi')}
                  disabled={!pumpId || isCurrentPlan(selectedPlanObj)}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-bold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed shadow-md shadow-orange-500/20"
                >
                  <QrCode className="h-4 w-4" />
                  {isCurrentPlan(selectedPlanObj)
                    ? 'Already Active on Station'
                    : `Pay ₹${selectedPlanTotals.total_amount.toLocaleString('en-IN')} via UPI`}
                </button>
                {!isCurrentPlan(selectedPlanObj) && (
                  <button
                    type="button"
                    onClick={() => handleOpenScanner(selectedPlanObj, 'manual')}
                    disabled={!pumpId}
                    className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-orange-50 text-slate-700 text-xs font-bold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <Upload className="h-3.5 w-3.5" /> Upload UPI Receipt
                  </button>
                )}
              </div>
            </>
          ) : null}
        </div>
      </div>

      {/* Plans Grid (Core ₹6,000 · All Features ₹8,000) + Company Pricing Calculator below */}
      {loading ? (
        <div className="text-center py-16 text-xs font-bold text-slate-400">
          Loading subscription tiers...
        </div>
      ) : plans.length === 0 ? (
        <div className="text-center py-16 text-xs font-bold text-slate-400">
          No active plans configured yet. Contact Admin.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 max-w-4xl mx-auto">
          {plans.map((plan) => {
            const monthlyBreakdown = plan.pricing_breakdown?.monthly;
            const annualBreakdown = plan.pricing_breakdown?.annual ?? null;
            const computedTotals = computePlanScannerTotals(plan, billingCycle);
            const activeBreakdown =
              billingCycle === 'annual' ? annualBreakdown : monthlyBreakdown;
            const hasCyclePrice = Boolean(computedTotals);
            const basePrice = computedTotals?.subtotal_amount ?? (billingCycle === 'monthly' ? plan.price_monthly : null);
            const gstAmt = computedTotals?.gst_amount ?? activeBreakdown?.gst_amount ?? null;
            const totalAmt = computedTotals?.total_amount ?? activeBreakdown?.total_amount ?? null;
            const monthlySub = monthlyBreakdown?.subtotal_amount ?? plan.price_monthly;
            const annualSavings =
              billingCycle === 'annual' && annualBreakdown && annualBreakdown.subtotal_amount > 0
                ? calculateAnnualSavings(monthlySub, annualBreakdown.subtotal_amount)
                : 0;
            const isSelectedCard = selectedPlanKey === plan.id;
            const isHighlighted = isSelectedCard || (!selectedPlanKey && (matchesRequestedPlan(plan) || plan.slug === 'hydrotesting'));
            const isCurrent = isCurrentPlan(plan);
            const featureList = Object.entries(plan.features).filter(([k]) => FEATURE_LABELS[k]);

            return (
              <div
                key={plan.id}
                onClick={() => setSelectedPlanKey(plan.id)}
                className={`relative rounded-3xl p-6 border-2 flex flex-col cursor-pointer transition-all ${
                  isSelectedCard
                    ? 'border-orange-500 bg-orange-50/40 shadow-xl ring-2 ring-orange-500/20'
                    : isHighlighted
                    ? 'border-orange-300 bg-orange-50/20 shadow-lg'
                    : 'border-slate-200 bg-white hover:border-orange-200'
                }`}
              >
                {(isSelectedCard || isHighlighted) && (
                  <span className="absolute -top-3 left-1/2 -translate-x-1/2 bg-orange-500 text-white text-[9px] font-extrabold px-3 py-1 rounded-full uppercase flex items-center gap-1 whitespace-nowrap">
                    <Crown className="h-3 w-3" />{' '}
                    {isSelectedCard ? 'Selected Plan' : matchesRequestedPlan(plan) ? 'Recommended' : 'All Features'}
                  </span>
                )}

                <div className="text-center space-y-1 mb-4">
                  <h3 className="text-base font-extrabold text-slate-800">{plan.name}</h3>
                  <p className="text-[11px] text-slate-500 font-semibold">{plan.description}</p>
                </div>

                <div className="text-center mb-4 pb-4 border-b border-slate-100">
                  {hasCyclePrice && basePrice !== null && gstAmt !== null && totalAmt !== null ? (
                    <>
                      <div>
                        <span className="text-3xl font-extrabold text-slate-900">
                          ₹{basePrice.toLocaleString('en-IN')}
                        </span>
                        <span className="text-xs text-slate-400 font-bold">
                          /{billingCycle === 'annual' ? 'year' : 'month'}
                        </span>
                      </div>
                      <p className="text-[11px] font-bold text-slate-600 mt-1">
                        + {plan.gst_rate ?? 18}% GST (₹{gstAmt.toLocaleString('en-IN')}) ={' '}
                        <span className="text-orange-600">₹{totalAmt.toLocaleString('en-IN')} total</span>
                      </p>
                      {annualSavings > 0 && (
                        <span className="inline-block mt-1.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 px-2.5 py-0.5 text-[10px] font-extrabold">
                          Save ₹{annualSavings.toLocaleString('en-IN')}/year vs 12× monthly
                        </span>
                      )}
                    </>
                  ) : (
                    <div className="py-2 text-xs font-bold text-rose-600">
                      Annual pricing unavailable for this plan
                    </div>
                  )}
                  <p className="text-[10px] text-amber-700 font-semibold mt-1">
                    {plan.infrastructure_cost_note || 'Infrastructure billed separately'}
                  </p>
                </div>

                <div className="space-y-2 flex-1 mb-6">
                  {featureList.map(([key, enabled]) => (
                    <div
                      key={key}
                      className={`flex items-center gap-2 text-xs font-semibold ${
                        key === 'hydrotesting' ? 'text-amber-700' : enabled ? 'text-slate-700' : 'text-slate-300'
                      }`}
                    >
                      {key === 'hydrotesting' ? <Clock className="h-4 w-4 text-amber-600 shrink-0" /> : enabled ? (
                        <Check className="h-4 w-4 text-emerald-500 shrink-0" />
                      ) : (
                        <X className="h-4 w-4 text-slate-300 shrink-0" />
                      )}
                      {FEATURE_LABELS[key]}
                    </div>
                  ))}
                  <div className="pt-3 border-t border-slate-100 text-[11px] text-slate-500 font-semibold space-y-1">
                    <div>Up to {plan.limits.max_staff || 'Unlimited'} staff members</div>
                    <div>Up to {plan.limits.max_pumps || 'Unlimited'} fuel stations</div>
                  </div>
                </div>

                <div className="space-y-2" onClick={(e) => e.stopPropagation()}>
                  <button
                    type="button"
                    onClick={() => setSelectedPlanKey(plan.id)}
                    className={`w-full py-2 rounded-xl text-[11px] font-extrabold border transition-colors cursor-pointer ${
                      isSelectedCard
                        ? 'bg-orange-100 border-orange-300 text-orange-800'
                        : 'bg-slate-50 border-slate-200 text-slate-700 hover:bg-orange-50'
                    }`}
                  >
                    {isSelectedCard ? '✓ Selected Plan' : 'Select Plan'}
                  </button>

                  <button
                    type="button"
                    onClick={() => handleOpenScanner(plan, 'upi')}
                    disabled={isCurrent || !pumpId || !hasCyclePrice || totalAmt === null}
                    className={`w-full py-3 rounded-xl text-xs font-bold cursor-pointer outline-none transition-all flex items-center justify-center gap-2 disabled:cursor-not-allowed disabled:opacity-60 ${
                      isCurrent
                        ? 'bg-emerald-50 text-emerald-600 border border-emerald-100'
                        : isHighlighted
                          ? 'bg-orange-500 hover:bg-orange-600 text-white shadow-lg shadow-orange-500/20'
                          : 'bg-slate-800 hover:bg-slate-900 text-white'
                    }`}
                  >
                    {isCurrent ? (
                      <>
                        <Check className="h-4 w-4" /> Current Active Plan
                      </>
                    ) : totalAmt !== null ? (
                      <>
                        <QrCode className="h-4 w-4" /> Pay via UPI (Scanner) · ₹{totalAmt.toLocaleString('en-IN')}
                      </>
                    ) : (
                      'Unavailable for Selected Cycle'
                    )}
                  </button>

                  {!isCurrent && (
                    <button
                      type="button"
                      onClick={() => handleOpenScanner(plan, 'manual')}
                      disabled={!pumpId || !hasCyclePrice}
                      className="w-full py-2.5 rounded-xl text-xs font-bold border border-slate-200 bg-slate-50 hover:bg-orange-50 hover:border-orange-200 text-slate-700 hover:text-orange-600 cursor-pointer outline-none transition-colors flex items-center justify-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      <Upload className="h-3.5 w-3.5" /> Pay via UPI QR &amp; Upload Receipt
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div id="company-pricing-section" className="max-w-5xl mx-auto"><CompanyPricing /></div>
      {/* Submitted Payment Receipts & Verification History */}
      <div className="max-w-5xl mx-auto bg-white border border-slate-200 rounded-3xl overflow-hidden shadow-sm">
        <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <Upload className="h-4 w-4 text-orange-500" />
            <h2 className="text-sm font-extrabold text-slate-800">
              Payment Receipts &amp; Admin Verification Status
            </h2>
          </div>
          <span className="text-[11px] font-bold text-slate-400">
            Admin approval unlocks all plan modules immediately
          </span>
        </div>

        {payments.length === 0 ? (
          <div className="py-8 text-center text-xs font-semibold text-slate-400">
            No subscription payment submissions yet. Pay online or upload a bank/UPI payment receipt above.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-[10px] font-bold text-slate-400 uppercase tracking-wider">
                <tr>
                  <th className="px-5 py-3">Plan &amp; Method</th>
                  <th className="px-5 py-3">UTR / Reference</th>
                  <th className="px-5 py-3">Amount (INR)</th>
                  <th className="px-5 py-3">Verification Status</th>
                  <th className="px-5 py-3">Submitted</th>
                  <th className="px-5 py-3 text-right">Receipt</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-semibold text-slate-700">
                {payments.map((p) => {
                  const statusBadge =
                    p.status === 'paid'
                      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                      : p.status === 'pending_verification'
                      ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                      : p.status === 'rejected'
                      ? 'bg-rose-50 text-rose-700 border-rose-200'
                      : 'bg-slate-100 text-slate-600 border-slate-200';
                  return (
                    <tr key={p.id} className="hover:bg-slate-50/60">
                      <td className="px-5 py-3">
                        <div className="font-bold text-slate-900">{p.plan_name || 'Plan'}</div>
                        <div className="text-[10px] text-slate-400 capitalize">
                          {p.billing_cycle} · {p.is_manual ? 'UPI Receipt Upload' : 'UPI (FuelFlux Scanner)'}
                        </div>
                      </td>
                      <td className="px-5 py-3 font-mono text-[11px] text-slate-600">
                        {p.transaction_reference || p.razorpay_payment_id || '—'}
                      </td>
                      <td className="px-5 py-3 font-extrabold text-slate-900">
                        ₹{Number(p.amount || 0).toLocaleString('en-IN')}
                      </td>
                      <td className="px-5 py-3">
                        <span className={`inline-block text-[10px] font-extrabold px-2.5 py-0.5 border rounded-full uppercase ${statusBadge}`}>
                          {p.status.replace('_', ' ')}
                        </span>
                        {p.status === 'rejected' && p.rejection_reason && (
                          <div className="text-[10px] text-rose-600 font-semibold mt-1 max-w-[220px]">
                            Reason: {p.rejection_reason}
                          </div>
                        )}
                      </td>
                      <td className="px-5 py-3 text-slate-500">
                        {p.created_at ? new Date(p.created_at).toLocaleDateString('en-IN') : '—'}
                      </td>
                      <td className="px-5 py-3 text-right">
                        {p.has_receipt ? (
                          <button
                            onClick={() => handleViewMyReceipt(p.id, `${p.plan_name || 'Plan'} Receipt`)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-bold cursor-pointer"
                          >
                            <Eye className="h-3 w-3" /> View
                          </button>
                        ) : (
                          <span className="text-[10px] text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* GST Tax Invoices */}
      <div className="max-w-5xl mx-auto bg-white border border-slate-200 rounded-3xl overflow-hidden shadow-sm">
        <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-orange-500" />
            <h2 className="text-sm font-extrabold text-slate-800">
              Subscription GST Invoices
            </h2>
          </div>
          <span className="text-[11px] font-bold text-slate-400">
            SAC 998314 · 18% GST (9% CGST + 9% SGST)
          </span>
        </div>

        {invoices.length === 0 ? (
          <div className="py-10 text-center text-xs font-semibold text-slate-400">
            No tax invoices issued yet. Subscribe to a plan to generate your downloadable GST invoice.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-[10px] font-bold text-slate-400 uppercase tracking-wider">
                <tr>
                  <th className="px-5 py-3">Invoice #</th>
                  <th className="px-5 py-3">Plan & Cycle</th>
                  <th className="px-5 py-3">Base (INR)</th>
                  <th className="px-5 py-3">GST (18%)</th>
                  <th className="px-5 py-3">Total Paid</th>
                  <th className="px-5 py-3">Issued</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-semibold text-slate-700">
                {invoices.map((inv) => (
                  <tr key={inv.id} className="hover:bg-slate-50/60">
                    <td className="px-5 py-3 font-mono font-bold text-orange-600">
                      {inv.invoice_number}
                    </td>
                    <td className="px-5 py-3">
                      <div className="font-bold text-slate-900">{inv.plan_name}</div>
                      <div className="text-[10px] text-slate-400 capitalize">
                        {inv.billing_cycle} · {inv.payment_method === 'manual_receipt' ? 'UPI Receipt' : 'UPI (FuelFlux Scanner)'}
                        {inv.transaction_reference ? ` · ${inv.transaction_reference}` : ''}
                      </div>
                    </td>
                    <td className="px-5 py-3">₹{inv.subtotal_amount.toLocaleString('en-IN')}</td>
                    <td className="px-5 py-3">₹{inv.gst_amount.toLocaleString('en-IN')}</td>
                    <td className="px-5 py-3 font-extrabold text-slate-900">
                      ₹{inv.total_amount.toLocaleString('en-IN')}
                    </td>
                    <td className="px-5 py-3 text-slate-500">
                      {inv.issued_at
                        ? new Date(inv.issued_at).toLocaleDateString('en-IN')
                        : '—'}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          onClick={() => handleDownloadPdf(inv)}
                          disabled={downloadingId === inv.id}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-[11px] font-bold cursor-pointer disabled:opacity-50"
                        >
                          <Download className="h-3 w-3" />
                          {downloadingId === inv.id ? 'Downloading...' : 'PDF'}
                        </button>
                        <button
                          onClick={() => handleResendEmail(inv)}
                          disabled={resendingId === inv.id}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-bold cursor-pointer disabled:opacity-50"
                        >
                          <Mail className="h-3 w-3" />
                          {resendingId === inv.id ? 'Sending...' : 'Email'}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {/* FuelFlux Scanner Modal (UPI & Receipt Checkout) */}
      {scannerModal && pumpId && (
        <FuelFluxScannerModal
          isOpen={Boolean(scannerModal)}
          onClose={() => setScannerModal(null)}
          pumpId={pumpId}
          plans={plans}
          initialPlan={scannerModal.plan}
          initialCycle={billingCycle}
          initialMode={scannerModal.mode}
          onActivated={async () => {
            if (typeof window !== 'undefined') {
              sessionStorage.removeItem('fuelflux_selected_plan');
              window.dispatchEvent(new Event('fuelflux-subscription-updated'));
            }
            await fetchData();
          }}
        />
      )}

      {/* Uploaded Receipt Preview Modal */}
      {previewReceipt && (
        <div className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-3xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden shadow-2xl border border-slate-200">
            <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-100">
              <span className="text-xs font-extrabold text-slate-800">{previewReceipt.title}</span>
              <div className="flex items-center gap-2">
                <a
                  href={previewReceipt.url}
                  download="payment-receipt"
                  className="px-3 py-1 rounded-lg bg-slate-900 text-white text-[11px] font-bold"
                >
                  Download
                </a>
                <button
                  onClick={() => {
                    window.URL.revokeObjectURL(previewReceipt.url);
                    setPreviewReceipt(null);
                  }}
                  className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <div className="p-4 flex-1 overflow-auto flex items-center justify-center bg-slate-50 min-h-[340px]">
              {previewReceipt.contentType.includes('pdf') ? (
                <iframe src={previewReceipt.url} title={previewReceipt.title} className="w-full h-[65vh] rounded-xl border border-slate-200 bg-white" />
              ) : (
                <img src={previewReceipt.url} alt={previewReceipt.title} className="max-h-[68vh] object-contain rounded-xl shadow-sm" />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function SubscriptionPlansPage() {
  return (
    <Suspense fallback={<div className="text-center py-16 text-xs font-bold text-slate-400">Loading plans...</div>}>
      <SubscriptionPlansContent />
    </Suspense>
  );
}
