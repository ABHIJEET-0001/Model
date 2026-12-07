'use client';

import React, { useEffect, useState } from 'react';
import { CreditCard, Clock, ChevronRight, Lock, CheckCircle2, AlertCircle } from 'lucide-react';
import { useRouter } from 'next/navigation';
import backendApi from '@/lib/backendApi';
import { hasActiveSubscription, normalizeSubscriptionState } from '@/lib/subscriptionPermissions';

interface SubData {
  status: string;
  subscription_state?: string;
  plan: { name: string; price_monthly: number } | null;
  features: Record<string, boolean>;
  end_date: string | null;
  message?: string;
}

const FEATURE_LABELS: Record<string, string> = {
  sales: 'Sales',
  inventory: 'Inventory',
  crm: 'CRM',
  udhaar: 'Udhaar',
  analytics: 'Analytics',
  accounting: 'Accounting',
  logistic: 'Logistics',
  hydrotesting: 'Hydrotesting & Safety — Coming Soon',
};

export function SubscriptionWidget({ pumpId }: { pumpId: number | string }) {
  const router = useRouter();
  const [sub, setSub] = useState<SubData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!pumpId) return;
    backendApi
      .get(`/subscriptions/my-subscription?pump_id=${pumpId}`)
      .then((res) => setSub(res.data.data))
      .catch(() => setSub(null))
      .finally(() => setLoading(false));
  }, [pumpId]);

  if (loading) {
    return <div className="bg-white border border-slate-100 rounded-2xl p-5 h-24 animate-pulse" />;
  }

  const state = normalizeSubscriptionState(sub);
  const isActive = hasActiveSubscription(sub);

  if (!isActive) {
    const isPending = state === 'PAYMENT_PENDING';
    const isFailed = state === 'PAYMENT_FAILED';
    const isExpired = state === 'EXPIRED';

    return (
      <div
        className={`border rounded-2xl p-5 flex items-center justify-between gap-4 flex-wrap ${
          isPending
            ? 'bg-indigo-50 border-indigo-200'
            : isFailed
            ? 'bg-rose-50 border-rose-200'
            : 'bg-amber-50 border-amber-100'
        }`}
      >
        <div className="flex items-center gap-3">
          <div
            className={`h-10 w-10 rounded-xl flex items-center justify-center shrink-0 ${
              isPending
                ? 'bg-indigo-100 text-indigo-600'
                : isFailed
                ? 'bg-rose-100 text-rose-600'
                : 'bg-amber-100 text-amber-600'
            }`}
          >
            {isPending ? (
              <Clock className="h-5 w-5" />
            ) : isFailed ? (
              <AlertCircle className="h-5 w-5" />
            ) : (
              <Lock className="h-5 w-5" />
            )}
          </div>
          <div>
            <span
              className={`text-sm font-extrabold block ${
                isPending ? 'text-indigo-900' : isFailed ? 'text-rose-800' : 'text-amber-800'
              }`}
            >
              {isPending
                ? 'UPI Payment Pending Verification'
                : isFailed
                ? 'UPI Payment Failed'
                : isExpired
                ? 'Subscription Expired'
                : 'No Active Paid Subscription'}
            </span>
            <span
              className={`text-xs font-semibold ${
                isPending ? 'text-indigo-700' : isFailed ? 'text-rose-600' : 'text-amber-600'
              }`}
            >
              {sub?.message ||
                (isPending
                  ? `Submitted for "${sub?.plan?.name || 'Selected Plan'}" — modules unlock once payment is verified.`
                  : isFailed
                  ? 'Your previous UPI attempt did not complete. Pay via FuelFlux Scanner to unlock modules.'
                  : isExpired
                  ? 'Renew your subscription via UPI in FuelFlux Scanner to restore module access.'
                  : 'Select a subscription plan and pay via UPI to unlock station modules.')}
            </span>
          </div>
        </div>
        <button
          onClick={() => router.push('/dashboard/subscription')}
          className={`flex items-center gap-1.5 px-4 py-2 text-white text-xs font-bold rounded-xl cursor-pointer outline-none shrink-0 ${
            isPending
              ? 'bg-indigo-600 hover:bg-indigo-700'
              : isFailed
              ? 'bg-rose-600 hover:bg-rose-700'
              : 'bg-amber-600 hover:bg-amber-700'
          }`}
        >
          {isPending ? 'View Status' : isFailed ? 'Retry UPI Payment' : 'Subscribe via UPI'}{' '}
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>
    );
  }

  const featureList = Object.entries(sub?.features || {}).filter(([k]) => FEATURE_LABELS[k]);

  return (
    <div className="border rounded-2xl p-5 bg-white border-slate-100">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl flex items-center justify-center shrink-0 bg-orange-50 text-orange-500">
            <CreditCard className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-sm font-extrabold text-slate-800">{sub?.plan?.name || 'Plan'}</span>
              <span className="text-[9px] font-bold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full uppercase">
                Active
              </span>
            </div>
            <span className="text-xs text-slate-500 font-semibold">
              {sub?.end_date ? `Renews ${new Date(sub.end_date).toLocaleDateString('en-IN')}` : 'Active Paid Plan'}
            </span>
          </div>
        </div>
      </div>

      {/* Feature pills */}
      <div className="flex flex-wrap gap-1.5 mt-4">
        {featureList.map(([key, enabled]) => (
          <span
            key={key}
            className={`flex items-center gap-1 text-[10px] font-bold px-2 py-1 rounded-lg border ${
              key === 'hydrotesting'
                ? 'bg-amber-50 border-amber-100 text-amber-700'
                : enabled
                ? 'bg-emerald-50 border-emerald-100 text-emerald-600'
                : 'bg-slate-50 border-slate-200 text-slate-400'
            }`}
          >
            {key === 'hydrotesting' ? (
              <Clock className="h-3 w-3" />
            ) : enabled ? (
              <CheckCircle2 className="h-3 w-3" />
            ) : (
              <Lock className="h-3 w-3" />
            )}
            {FEATURE_LABELS[key]}
          </span>
        ))}
      </div>

      <button
        onClick={() => router.push('/dashboard/subscription')}
        className="mt-4 flex items-center gap-1 text-xs font-bold text-orange-500 hover:text-orange-600 cursor-pointer outline-none"
      >
        Manage subscription <ChevronRight className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
