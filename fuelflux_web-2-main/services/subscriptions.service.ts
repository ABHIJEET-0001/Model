import { api } from '@/lib/api';
import backendApi from '@/lib/backendApi';
import { SubscriptionRecord } from '@/lib/mock-db';

export interface PricingBreakdown {
  subtotal_amount: number;
  gst_rate: number;
  cgst_rate: number;
  sgst_rate: number;
  cgst_amount: number;
  sgst_amount: number;
  gst_amount: number;
  total_amount: number;
  amount_paise: number;
}

export interface SubscriptionPlanItem {
  id: string;
  slug?: string | null;
  name: string;
  description: string;
  price_monthly: number;
  price_annual: number | null;
  gst_rate: number;
  infrastructure_cost_note: string;
  pricing_breakdown?: {
    monthly: PricingBreakdown;
    annual: PricingBreakdown | null;
  };
  features: Record<string, boolean>;
  feature_availability?: Record<string, 'available' | 'coming_soon'>;
  limits: {
    max_staff: number;
    max_pumps: number;
    max_tanks: number;
    report_history_days: number;
  };
}

export interface SubscriptionPaymentItem {
  id: string;
  pump_subscription_id?: string | null;
  pump_id?: string | null;
  pump_name?: string | null;
  owner_id?: string | null;
  owner_name?: string | null;
  owner_email?: string | null;
  owner_phone?: string | null;
  plan_id?: string | null;
  plan_name?: string | null;
  plan_slug?: string | null;
  billing_cycle: string;
  subtotal_amount?: number | null;
  gst_rate?: number;
  gst_amount?: number;
  amount: number;
  currency: string;
  status: string;
  payment_method?: string;
  is_manual: boolean;
  transaction_reference?: string | null;
  manual_note?: string | null;
  rejection_reason?: string | null;
  has_receipt?: boolean;
  receipt_filename?: string | null;
  receipt_content_type?: string | null;
  razorpay_payment_id?: string | null;
  razorpay_order_id?: string | null;
  upi_intent_uri?: string | null;
  failure_reason?: string | null;
  invoice_id?: string | null;
  invoice?: SubscriptionInvoiceItem | null;
  verified_at?: string | null;
  paid_at?: string | null;
  created_at?: string | null;
}

export interface ReceiptVerificationsResponse {
  verifications: SubscriptionPaymentItem[];
  total: number;
  page: number;
  counts: {
    pending_verification: number;
    paid: number;
    rejected: number;
  };
}

export interface SubscriptionInvoiceItem {
  id: string;
  invoice_number: string;
  pump_id: string;
  pump_name?: string;
  plan_id: string;
  plan_name: string;
  billing_cycle: string;
  subtotal_amount: number;
  gst_rate: number;
  cgst_amount: number;
  sgst_amount: number;
  gst_amount: number;
  total_amount: number;
  currency: string;
  infrastructure_note: string;
  razorpay_order_id?: string | null;
  razorpay_payment_id?: string | null;
  payment_method?: string;
  transaction_reference?: string | null;
  status: string;
  issued_at: string | null;
  period_start: string | null;
  period_end: string | null;
}

export const subscriptionsService = {
  async getSubscriptions(): Promise<SubscriptionRecord[]> {
    const res = await api.get('/admin/subscriptions');
    return res.data?.subscriptions || res.data?.data?.subscriptions || [];
  },

  async getPaymentMethods() {
    const res = await backendApi.get('/subscriptions/payment-methods');
    return res.data?.data?.payment_methods || [];
  },

  async getPaymentConfig() {
    const res = await backendApi.get('/subscriptions/payment-methods');
    return res.data?.data || { payment_methods: [], default_method: 'upi', direct_upi: null };
  },

  async getPlans(): Promise<SubscriptionPlanItem[]> {
    const res = await backendApi.get('/subscriptions/plans');
    return res.data?.data?.plans || [];
  },

  async getMySubscription(pumpId: string) {
    const res = await backendApi.get(`/subscriptions/my-subscription?pump_id=${pumpId}`);
    return res.data?.data;
  },

  async createOrder(
    pumpId: string,
    planId: string,
    billingCycle: 'monthly' | 'annual' = 'monthly',
    paymentMethod = 'upi'
  ) {
    const res = await backendApi.post('/subscriptions/create-order', {
      pump_id: pumpId,
      plan_id: planId,
      billing_cycle: billingCycle,
      payment_method: paymentMethod,
    });
    return res.data;
  },

  async verifyPayment(payload: {
    razorpay_order_id: string;
    razorpay_payment_id: string;
    razorpay_signature: string;
    pump_id: string;
    plan_id: string;
    billing_cycle: 'monthly'|'annual';
    payment_method?: string;
  }) {
    const res = await backendApi.post('/subscriptions/verify-payment', {
      ...payload,
      payment_method: payload.payment_method || 'upi',
    });
    return res.data;
  },

  async reportPaymentFailure(payload: {
    razorpay_order_id: string;
    status?: 'failed' | 'cancelled';
    reason?: string;
    razorpay_payment_id?: string;
  }) {
    const res = await backendApi.post('/subscriptions/payment-failed', payload);
    return res.data;
  },

  async getPaymentStatus(orderId: string) {
    const res = await backendApi.get(`/subscriptions/payments/${encodeURIComponent(orderId)}/status`);
    return res.data?.data;
  },

  async getMyInvoices(pumpId?: string): Promise<SubscriptionInvoiceItem[]> {
    const q = pumpId ? `?pump_id=${pumpId}` : '';
    const res = await backendApi.get(`/subscriptions/invoices${q}`);
    return res.data?.data?.invoices || [];
  },

  async downloadInvoicePdf(invoiceId: string, filename: string) {
    const res = await backendApi.get(`/subscriptions/invoices/${invoiceId}/pdf`, {
      responseType: 'blob',
    });
    const url = window.URL.createObjectURL(new Blob([res.data], { type: 'application/pdf' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${filename}.pdf`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  async resendInvoiceEmail(invoiceId: string) {
    const res = await backendApi.post(`/subscriptions/invoices/${invoiceId}/resend`);
    return res.data;
  },

  async submitManualReceipt(formData: FormData) {
    const res = await backendApi.post('/subscriptions/submit-receipt', formData, {
      headers: { 'Content-Type': undefined },
    });
    return res.data;
  },

  async getMyPayments(pumpId?: string): Promise<SubscriptionPaymentItem[]> {
    const q = pumpId ? `?pump_id=${pumpId}` : '';
    const res = await backendApi.get(`/subscriptions/my-payments${q}`);
    return res.data?.data?.payments || [];
  },

  async fetchMyReceiptBlob(paymentId: string): Promise<{ url: string; contentType: string }> {
    const res = await backendApi.get(`/subscriptions/payments/${paymentId}/receipt`, {
      responseType: 'blob',
    });
    const contentType = String(res.headers?.['content-type'] || 'application/octet-stream');
    const url = window.URL.createObjectURL(new Blob([res.data], { type: contentType }));
    return { url, contentType };
  },

  async adminListReceiptVerifications(status = 'pending_verification'): Promise<ReceiptVerificationsResponse> {
    const res = await backendApi.get(`/admin/subscriptions/receipt-verifications?status=${encodeURIComponent(status)}`);
    return (
      res.data?.data || {
        verifications: [],
        total: 0,
        page: 1,
        counts: { pending_verification: 0, paid: 0, rejected: 0 },
      }
    );
  },

  async adminFetchReceiptBlob(paymentId: string): Promise<{ url: string; contentType: string }> {
    const res = await backendApi.get(`/admin/subscriptions/payments/${paymentId}/receipt`, {
      responseType: 'blob',
    });
    const contentType = String(res.headers?.['content-type'] || 'application/octet-stream');
    const url = window.URL.createObjectURL(new Blob([res.data], { type: contentType }));
    return { url, contentType };
  },

  async adminApproveReceipt(paymentId: string, adminNote?: string) {
    const res = await backendApi.post(`/admin/subscriptions/payments/${paymentId}/approve`, {
      admin_note: adminNote || undefined,
    });
    return res.data;
  },

  async adminRejectReceipt(paymentId: string, reason: string) {
    const res = await backendApi.post(`/admin/subscriptions/payments/${paymentId}/reject`, {
      reason,
    });
    return res.data;
  },
};
