export type SubscriptionState =
  | 'NOT_SUBSCRIBED'
  | 'PAYMENT_PENDING'
  | 'PAYMENT_FAILED'
  | 'ACTIVE'
  | 'EXPIRED'
  | 'CANCELLED';

export type SubscriptionPaymentMethodId = 'upi' | 'card' | 'netbanking' | 'wallet' | 'emi';

export interface PaymentMethodOption {
  id: SubscriptionPaymentMethodId;
  label: string;
  description: string;
  status: 'active' | 'coming_soon';
  enabled: boolean;
  badge?: string;
}

export const SUBSCRIPTION_PAYMENT_METHODS: PaymentMethodOption[] = [
  {
    id: 'upi',
    label: 'UPI',
    description: 'Pay instantly via FuelFlux Scanner QR, GPay, PhonePe, Paytm, or any UPI ID',
    status: 'active',
    enabled: true,
  },
  {
    id: 'card',
    label: 'Credit / Debit Card',
    description: 'Visa, Mastercard, RuPay cards',
    status: 'coming_soon',
    enabled: false,
    badge: 'Coming Soon',
  },
  {
    id: 'netbanking',
    label: 'NetBanking',
    description: 'Direct bank transfer from major banks',
    status: 'coming_soon',
    enabled: false,
    badge: 'Coming Soon',
  },
  {
    id: 'wallet',
    label: 'Wallets',
    description: 'Mobile wallets and linked balances',
    status: 'coming_soon',
    enabled: false,
    badge: 'Coming Soon',
  },
  {
    id: 'emi',
    label: 'EMI / Pay Later',
    description: 'Flexible installment options',
    status: 'coming_soon',
    enabled: false,
    badge: 'Coming Soon',
  },
];

export function isPaymentMethodEnabled(method: string | null | undefined): boolean {
  return String(method || '').trim().toLowerCase() === 'upi';
}

export interface GatedFeatureRoute {
  prefix: string;
  feature: string;
  label: string;
}

export const GATED_FEATURE_ROUTES: GatedFeatureRoute[] = [
  { prefix: '/dashboard/sales', feature: 'sales', label: 'Sales Register' },
  { prefix: '/dashboard/employees', feature: 'sales', label: 'Employees & Shifts' },
  { prefix: '/dashboard/inventory', feature: 'inventory', label: 'Inventory & Tanks' },
  { prefix: '/dashboard/crm', feature: 'crm', label: 'Customer CRM' },
  { prefix: '/dashboard/udhaar', feature: 'udhaar', label: 'Udhaar Credit Management' },
  { prefix: '/dashboard/credit-approvals', feature: 'udhaar', label: 'Credit Approvals' },
  { prefix: '/dashboard/reports', feature: 'analytics', label: 'Analytics & Reports' },
  { prefix: '/dashboard/accounting', feature: 'accounting', label: 'Accounting & Ledgers' },
  { prefix: '/dashboard/hydrotesting', feature: 'hydrotesting', label: 'CNG Hydrotesting Engine' },
];

export function getRequiredPlanLabel(feature: string): string {
  return feature === 'hydrotesting' ? 'All Features Plan' : 'Core Station Suite';
}

export function normalizeSubscriptionState(subData: any): SubscriptionState {
  const explicit = String(subData?.subscription_state || '').trim().toUpperCase();
  if (
    explicit === 'NOT_SUBSCRIBED' ||
    explicit === 'PAYMENT_PENDING' ||
    explicit === 'PAYMENT_FAILED' ||
    explicit === 'ACTIVE' ||
    explicit === 'EXPIRED' ||
    explicit === 'CANCELLED'
  ) {
    return explicit;
  }

  const rawStatus = String(subData?.status || '').trim().toLowerCase();
  if (rawStatus === 'active') return 'ACTIVE';
  if (rawStatus === 'pending_verification' || rawStatus === 'payment_pending' || rawStatus === 'pending') {
    return 'PAYMENT_PENDING';
  }
  if (rawStatus === 'payment_failed' || rawStatus === 'failed' || rawStatus === 'rejected') {
    return 'PAYMENT_FAILED';
  }
  if (rawStatus === 'expired') return 'EXPIRED';
  if (rawStatus === 'cancelled') return 'CANCELLED';
  return 'NOT_SUBSCRIBED';
}

export function hasActiveSubscription(subData: any): boolean {
  return normalizeSubscriptionState(subData) === 'ACTIVE';
}

export function canAccessFeature(subData: any, feature: string, isAdmin = false): boolean {
  if (isAdmin) return true;
  if (!hasActiveSubscription(subData)) return false;
  return Boolean(subData?.entitlements?.[feature] ?? subData?.features?.[feature]);
}

export interface ScannerAmountBreakdown {
  subtotal_amount: number;
  gst_rate: number;
  gst_amount: number;
  total_amount: number;
  amount_paise: number;
}

export function computePlanScannerTotals(
  plan: {
    price_monthly: number;
    price_annual?: number | null;
    gst_rate?: number;
    pricing_breakdown?: {
      monthly?: Partial<ScannerAmountBreakdown>;
      annual?: Partial<ScannerAmountBreakdown> | null;
    };
  } | null | undefined,
  billingCycle: 'monthly' | 'annual'
): ScannerAmountBreakdown | null {
  if (!plan) return null;

  const precomputed = billingCycle === 'annual' ? plan.pricing_breakdown?.annual : plan.pricing_breakdown?.monthly;
  if (
    precomputed &&
    typeof precomputed.subtotal_amount === 'number' &&
    typeof precomputed.gst_amount === 'number' &&
    typeof precomputed.total_amount === 'number'
  ) {
    return {
      subtotal_amount: precomputed.subtotal_amount,
      gst_rate: Number(precomputed.gst_rate ?? plan.gst_rate ?? 18),
      gst_amount: precomputed.gst_amount,
      total_amount: precomputed.total_amount,
      amount_paise: Number(precomputed.amount_paise ?? Math.round(precomputed.total_amount * 100)),
    };
  }

  const base = billingCycle === 'annual' ? plan.price_annual : plan.price_monthly;
  if (base == null || Number.isNaN(Number(base)) || Number(base) <= 0) {
    return null;
  }

  const subtotal = Math.round(Number(base) * 100) / 100;
  const gstRate = Number(plan.gst_rate ?? 18);
  const gstAmount = Math.round((subtotal * (gstRate / 100)) * 100) / 100;
  const totalAmount = Math.round((subtotal + gstAmount) * 100) / 100;
  return {
    subtotal_amount: subtotal,
    gst_rate: gstRate,
    gst_amount: gstAmount,
    total_amount: totalAmount,
    amount_paise: Math.round(totalAmount * 100),
  };
}
