'use client';

import React, { useEffect, useState, useCallback } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { Lock, Clock, ShieldAlert, ChevronRight, RefreshCw } from 'lucide-react';
import { Sidebar } from '@/components/shared/Sidebar';
import { TopNavbar } from '@/components/shared/TopNavbar';
import { useSidebarStore } from '@/stores/sidebar.store';
import { useAuthStore } from '@/stores/auth.store';
import { usePumpStore } from '@/stores/pumps.store';
import { subscriptionsService } from '@/services/subscriptions.service';
import {
  GATED_FEATURE_ROUTES,
  canAccessFeature,
  getRequiredPlanLabel,
  hasActiveSubscription,
  normalizeSubscriptionState,
} from '@/lib/subscriptionPermissions';

export default function DashboardLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const router = useRouter();
  const pathname = usePathname();
  const { isCollapsed } = useSidebarStore();
  const { isAuthenticated, initializeSession, isLoading, user } = useAuthStore();
  const { selectedPump, pumps } = usePumpStore();

  const [subChecking, setSubChecking] = useState(false);
  const [subState, setSubState] = useState<any>(null);

  const activePumpId = selectedPump?.id || pumps?.[0]?.id;
  const roles = user?.roles || [];
  const isAdmin = roles.includes('admin') || roles.includes('superadmin');
  const matchedGate = GATED_FEATURE_ROUTES.find(
    (item) => pathname === item.prefix || pathname.startsWith(`${item.prefix}/`)
  );
  const matchedGateFeature = matchedGate?.feature || '';

  const checkSubscriptionGate = useCallback(async () => {
    if (!isAuthenticated || isAdmin || !activePumpId || !matchedGateFeature) {
      setSubState(null);
      return;
    }
    setSubChecking(true);
    try {
      const data = await subscriptionsService.getMySubscription(activePumpId);
      setSubState(data);
    } catch {
      setSubState(null);
    } finally {
      setSubChecking(false);
    }
  }, [isAuthenticated, isAdmin, activePumpId, matchedGateFeature]);

  useEffect(() => {
    initializeSession();
  }, [initializeSession]);

  // Client-side authentication and role boundary check
  useEffect(() => {
    if (isLoading) return;
    if (!isAuthenticated) {
      router.push('/login');
      return;
    }
    const allowed = roles.includes('pump_owner') || roles.includes('admin') || roles.includes('superadmin');
    if (!allowed) {
      const dest = roles.includes('logistic')
        ? '/logistic/dashboard'
        : roles.includes('investor')
        ? '/investor'
        : '/login';
      router.replace(dest);
    }
  }, [isAuthenticated, isLoading, user, roles, router]);

  useEffect(() => {
    checkSubscriptionGate();
  }, [checkSubscriptionGate]);

  if (isLoading || !isAuthenticated) {
    return (
      <div className="min-h-screen w-full flex items-center justify-center bg-white">
        <div className="flex flex-col items-center gap-3">
          <div className="animate-spin rounded-full h-9 w-9 border-t-2 border-orange-500" />
          <span className="text-xs font-bold text-orange-600 font-mono tracking-widest uppercase">
            Loading Dashboard...
          </span>
        </div>
      </div>
    );
  }

  const paddingClass = isCollapsed ? 'lg:pl-20' : 'lg:pl-64';

  const normalizedSubState = normalizeSubscriptionState(subState);
  const hasActivePaidSub = hasActiveSubscription(subState);
  const hasRequiredFeature = matchedGate ? canAccessFeature(subState, matchedGate.feature, isAdmin) : true;
  const requiredPlanLabel = matchedGate ? getRequiredPlanLabel(matchedGate.feature) : 'Core Station Suite';
  const isFeatureLocked =
    Boolean(matchedGate && !isAdmin && activePumpId && !subChecking && subState) &&
    (!hasActivePaidSub || !hasRequiredFeature);

  const isPendingVerification = normalizedSubState === 'PAYMENT_PENDING';
  const isPaymentFailed = normalizedSubState === 'PAYMENT_FAILED';
  const isExpired = normalizedSubState === 'EXPIRED';

  return (
    <div className="min-h-screen bg-slate-50/70 font-plus-jakarta text-slate-800 relative">
      {/*Collapsible Navigation Sidebar */}
      <Sidebar />

      {/* Main Content Layout shell */}
      <div className={`flex-1 flex flex-col ${paddingClass} min-h-screen transition-[padding] duration-300 ease-in-out`}>
        {/* Top Navbar */}
        <TopNavbar />

        {/* Dynamic Route Pages */}
        <main className="flex-1 p-6 relative overflow-x-hidden focus:outline-none">
          {isFeatureLocked && matchedGate ? (
            <div className="max-w-xl mx-auto my-12 bg-white border border-slate-200 rounded-3xl p-10 text-center shadow-xl space-y-5">
              <div
                className={`h-16 w-16 mx-auto rounded-2xl flex items-center justify-center border ${
                  isPendingVerification
                    ? 'bg-indigo-50 border-indigo-200 text-indigo-600'
                    : isPaymentFailed
                    ? 'bg-rose-50 border-rose-200 text-rose-600'
                    : 'bg-amber-50 border-amber-200 text-amber-600'
                }`}
              >
                {isPendingVerification ? (
                  <Clock className="h-7 w-7" />
                ) : isPaymentFailed ? (
                  <ShieldAlert className="h-7 w-7" />
                ) : (
                  <Lock className="h-7 w-7" />
                )}
              </div>

              <div className="space-y-2">
                <span className="inline-block text-[10px] font-extrabold uppercase tracking-wider px-3 py-1 rounded-full bg-slate-100 text-slate-600">
                  {matchedGate.label} · Locked · Requires {requiredPlanLabel}
                </span>
                <h2 className="text-lg font-extrabold text-slate-900">
                  {isPendingVerification
                    ? 'UPI Payment Pending Verification'
                    : isPaymentFailed
                    ? 'UPI Payment Failed or Rejected'
                    : isExpired
                    ? 'Subscription Expired'
                    : hasActivePaidSub
                    ? `Plan Upgrade Required (${requiredPlanLabel})`
                    : 'Paid Subscription Required'}
                </h2>
                <p className="text-xs text-slate-500 font-medium leading-relaxed">
                  {isPendingVerification
                    ? `We received your payment (${
                        subState?.pending_payment?.transaction_reference ||
                        subState?.pending_payment?.razorpay_order_id ||
                        'Pending'
                      }) for "${
                        subState?.plan?.name || requiredPlanLabel
                      }". Access to ${matchedGate.label} remains locked until payment verification succeeds.`
                    : isPaymentFailed
                    ? subState?.latest_payment?.failure_reason ||
                      subState?.latest_payment?.rejection_reason ||
                      subState?.message ||
                      'Your previous UPI payment did not succeed. Complete UPI payment via FuelFlux Scanner to unlock features.'
                    : isExpired
                    ? `Your station subscription has expired. Renew "${requiredPlanLabel}" with UPI via FuelFlux Scanner to restore access to ${matchedGate.label}.`
                    : hasActivePaidSub
                    ? `Your active "${subState?.plan?.name}" plan does not include ${matchedGate.label}. Upgrade to "${requiredPlanLabel}" via UPI to unlock this module.`
                    : `Complete UPI payment for "${requiredPlanLabel}" through the FuelFlux Scanner to unlock ${matchedGate.label}.`}
                </p>
              </div>

              <div className="flex items-center justify-center gap-3 flex-wrap pt-2">
                <button
                  onClick={() => router.push('/dashboard/subscription')}
                  className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-bold cursor-pointer shadow-md shadow-orange-500/20"
                >
                  {isPendingVerification ? 'View Verification Status' : 'Pay with UPI (FuelFlux Scanner)'}
                  <ChevronRight className="h-4 w-4" />
                </button>
                <button
                  onClick={checkSubscriptionGate}
                  disabled={subChecking}
                  className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-bold cursor-pointer disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${subChecking ? 'animate-spin' : ''}`} />
                  Refresh Status
                </button>
              </div>
            </div>
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  );
}
