'use client';

import React, { useEffect, useState, useCallback } from 'react';
import { QRCodeSVG } from 'qrcode.react';
import {
  X,
  QrCode,
  CheckCircle2,
  Clock,
  AlertCircle,
  Loader2,
  ShieldCheck,
  Smartphone,
  Upload,
  RefreshCw,
  Lock,
  ExternalLink,
  Copy,
  Check,
} from 'lucide-react';
import { toast } from '@/components/feedback/Toast';
import {
  subscriptionsService,
  SubscriptionPlanItem,
} from '@/services/subscriptions.service';
import {
  SUBSCRIPTION_PAYMENT_METHODS,
  computePlanScannerTotals,
  isPaymentMethodEnabled,
} from '@/lib/subscriptionPermissions';

interface DirectUpiConfig {
  upi_vpa?: string | null;
  upi_number?: string | null;
  merchant_name?: string;
  configured?: boolean;
  gateway_fee?: number;
}

interface FuelFluxScannerModalProps {
  isOpen: boolean;
  onClose: () => void;
  pumpId: string;
  plans: SubscriptionPlanItem[];
  initialPlan: SubscriptionPlanItem | null;
  initialCycle: 'monthly' | 'annual';
  onActivated: () => Promise<void> | void;
  initialMode?: 'upi' | 'manual';
}

type ScannerFlowState =
  | 'IDLE'
  | 'GENERATING_ORDER'
  | 'PAYMENT_PENDING'
  | 'VERIFYING'
  | 'ACTIVE'
  | 'PAYMENT_FAILED';

export function FuelFluxScannerModal({
  isOpen,
  onClose,
  pumpId,
  plans,
  initialPlan,
  initialCycle,
  onActivated,
  initialMode = 'upi',
}: FuelFluxScannerModalProps) {
  const [selectedPlanId, setSelectedPlanId] = useState<string>(initialPlan?.id || '');
  const [billingCycle, setBillingCycle] = useState<'monthly' | 'annual'>(initialCycle);
  const [selectedMethod, setSelectedMethod] = useState<string>('upi');
  const [scannerTab, setScannerTab] = useState<'direct_upi' | 'razorpay'>('direct_upi');
  const [flowState, setFlowState] = useState<ScannerFlowState>('IDLE');
  const [statusMessage, setStatusMessage] = useState<string>('');
  const [orderInfo, setOrderInfo] = useState<any>(null);
  const [directUpi, setDirectUpi] = useState<DirectUpiConfig | null>(null);
  const [copiedField, setCopiedField] = useState<string | null>(null);

  // Direct UPI / UTR Receipt state
  const [txnRef, setTxnRef] = useState('');
  const [manualNote, setManualNote] = useState('');
  const [receiptFile, setReceiptFile] = useState<File | null>(null);
  const [uploadingReceipt, setUploadingReceipt] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setSelectedPlanId(initialPlan?.id || plans[0]?.id || '');
      setBillingCycle(initialCycle);
      setSelectedMethod('upi');
      setScannerTab('direct_upi');
      setFlowState('IDLE');
      setStatusMessage('');
      setOrderInfo(null);
      setTxnRef('');
      setManualNote('');
      setReceiptFile(null);
      subscriptionsService
        .getPaymentConfig()
        .then((cfg) => setDirectUpi(cfg?.direct_upi || null))
        .catch(() => setDirectUpi(null));
    }
  }, [isOpen, initialPlan, initialCycle, initialMode, plans]);

  const activePlan = plans.find((p) => p.id === selectedPlanId) || initialPlan || plans[0] || null;
  const breakdown = computePlanScannerTotals(activePlan, billingCycle);

  const handlePlanChange = (nextPlanId: string) => {
    setSelectedPlanId(nextPlanId);
    setOrderInfo(null);
    setFlowState('IDLE');
    setStatusMessage('');
  };

  const handleCycleChange = (nextCycle: 'monthly' | 'annual') => {
    setBillingCycle(nextCycle);
    setOrderInfo(null);
    setFlowState('IDLE');
    setStatusMessage('');
  };

  const handleMethodSelect = (methodId: string) => {
    if (!isPaymentMethodEnabled(methodId)) {
      toast.info('This payment method is Coming Soon. Please select UPI to complete payment.');
      return;
    }
    setSelectedMethod('upi');
  };

  const copyValue = async (label: string, val: string) => {
    try {
      await navigator.clipboard.writeText(val);
      setCopiedField(label);
      toast.success(`${label} copied`);
      setTimeout(() => setCopiedField(null), 1800);
    } catch {
      toast.error('Unable to copy cleanly');
    }
  };

  const pollPaymentStatus = useCallback(async (orderId: string, silent = false) => {
    try {
      const statusData = await subscriptionsService.getPaymentStatus(orderId);
      if (statusData?.subscription_state === 'ACTIVE' || statusData?.status === 'paid') {
        setFlowState('ACTIVE');
        setStatusMessage('UPI payment verified on server! Your subscription is now active.');
        toast.success(`${activePlan?.name || 'Subscription'} activated & GST invoice issued!`);
        await onActivated();
      } else if (statusData?.subscription_state === 'PAYMENT_FAILED' || statusData?.status === 'failed') {
        setFlowState('PAYMENT_FAILED');
        setStatusMessage(statusData?.failure_reason || 'UPI payment failed or was cancelled.');
      } else {
        setFlowState('PAYMENT_PENDING');
        if (!silent) {
          setStatusMessage('Waiting for UPI confirmation. Subscription remains locked until verified.');
        }
      }
    } catch {
      if (!silent) {
        toast.error('Unable to check UPI payment status right now.');
      }
    }
  }, [activePlan?.name, onActivated]);

  useEffect(() => {
    if (!isOpen || !orderInfo?.order_id || flowState !== 'PAYMENT_PENDING') return;
    const timer = setInterval(() => {
      void pollPaymentStatus(orderInfo.order_id, true);
    }, 6000);
    return () => clearInterval(timer);
  }, [isOpen, orderInfo?.order_id, flowState, pollPaymentStatus]);

  if (!isOpen || !activePlan) return null;

  const merchantName = (directUpi?.merchant_name || 'FuelFlux').replace(/\s+/g, ' ').trim();
  const configuredVpa = directUpi?.upi_vpa?.trim() || null;
  const configuredNumber = directUpi?.upi_number?.trim() || null;

  const directUpiUri =
    configuredVpa && breakdown
      ? `upi://pay?pa=${encodeURIComponent(configuredVpa)}&pn=${encodeURIComponent(
          merchantName
        )}&am=${breakdown.total_amount.toFixed(2)}&cu=INR&tn=${encodeURIComponent(
          `FuelFlux ${activePlan.name} (${billingCycle})`
        )}`
      : null;

  const qrUri: string | null = orderInfo?.upi_intent_uri || directUpiUri;

  const ensureRazorpayLoaded = (): Promise<boolean> =>
    new Promise((resolve) => {
      if (typeof window === 'undefined') return resolve(false);
      if (window.Razorpay) return resolve(true);
      const existing = document.querySelector<HTMLScriptElement>(
        'script[src="https://checkout.razorpay.com/v1/checkout.js"]'
      );
      if (existing) {
        existing.addEventListener('load', () => resolve(Boolean(window.Razorpay)), { once: true });
        existing.addEventListener('error', () => resolve(false), { once: true });
        setTimeout(() => resolve(Boolean(window.Razorpay)), 2500);
        return;
      }
      const script = document.createElement('script');
      script.src = 'https://checkout.razorpay.com/v1/checkout.js';
      script.async = true;
      script.onload = () => resolve(Boolean(window.Razorpay));
      script.onerror = () => resolve(false);
      document.body.appendChild(script);
    });

  const initiateUpiScannerOrder = async () => {
    if (!pumpId || !activePlan || !breakdown) return;
    if (!isPaymentMethodEnabled(selectedMethod)) {
      toast.error('Only UPI is active for subscription payments.');
      return;
    }

    setFlowState('GENERATING_ORDER');
    setStatusMessage('');
    try {
      const orderRes = await subscriptionsService.createOrder(
        pumpId,
        activePlan.id,
        billingCycle,
        'upi'
      );
      const data = orderRes?.data || {};
      setOrderInfo(data);
      setFlowState('PAYMENT_PENDING');
      setStatusMessage(
        `Order created for ₹${Number(data.total_amount ?? breakdown.total_amount).toLocaleString('en-IN')} (${billingCycle}). Complete UPI payment to activate.`
      );
      return { orderRes, data };
    } catch (err: any) {
      setFlowState('PAYMENT_FAILED');
      const msg = err?.response?.data?.detail || err?.message || 'Could not create UPI order.';
      setStatusMessage(msg);
      toast.error(msg);
      return null;
    }
  };

  const handlePayWithUpi = async () => {
    const created = orderInfo
      ? { orderRes: { mock: Boolean(orderInfo.mock_signature) }, data: orderInfo }
      : await initiateUpiScannerOrder();
    if (!created) return;

    const { orderRes, data } = created;
    const { order_id, mock_payment_id, mock_signature, amount, currency, key_id, plan_name } = data;
    const isMock = Boolean(orderRes?.mock || data?.mock || mock_signature);

    if (isMock && mock_signature) {
      setFlowState('VERIFYING');
      setStatusMessage('Verifying UPI payment signature with FuelFlux backend...');
      try {
        await subscriptionsService.verifyPayment({
          razorpay_order_id: order_id,
          razorpay_payment_id: mock_payment_id || `mock_pay_${Date.now()}`,
          razorpay_signature: mock_signature,
          pump_id: pumpId,
          plan_id: activePlan.id,
          billing_cycle: billingCycle,
          payment_method: 'upi',
        });
        setFlowState('ACTIVE');
        setStatusMessage('UPI payment verified! Subscription activated and GST invoice generated.');
        toast.success(`${activePlan.name} activated via UPI!`);
        await onActivated();
      } catch (err: any) {
        setFlowState('PAYMENT_FAILED');
        setStatusMessage(err?.response?.data?.detail || 'Payment verification failed.');
      }
      return;
    }

    const rzpReady = await ensureRazorpayLoaded();
    if (!rzpReady || !window.Razorpay) {
      setFlowState('PAYMENT_FAILED');
      setStatusMessage('Unable to load Razorpay Checkout script. Use Direct UPI Number / Scanner or retry.');
      return;
    }

    const options = {
      key: key_id,
      amount,
      currency: currency || 'INR',
      order_id,
      name: merchantName,
      description: `${plan_name || activePlan.name} (${billingCycle}) — UPI Payment`,
      theme: { color: '#f97316' },
      config: {
        display: {
          blocks: {
            upi: {
              name: 'Pay using UPI',
              instruments: [{ method: 'upi' }],
            },
          },
          sequence: ['block.upi'],
          preferences: {
            show_default_blocks: false,
          },
        },
      },
      handler: async (response: any) => {
        setFlowState('VERIFYING');
        setStatusMessage('Verifying UPI signature with backend...');
        try {
          await subscriptionsService.verifyPayment({
            razorpay_order_id: response.razorpay_order_id,
            razorpay_payment_id: response.razorpay_payment_id,
            razorpay_signature: response.razorpay_signature,
            pump_id: pumpId,
            plan_id: activePlan.id,
            billing_cycle: billingCycle,
            payment_method: 'upi',
          });
          setFlowState('ACTIVE');
          setStatusMessage('UPI payment verified! Subscription activated and GST invoice generated.');
          toast.success(`${activePlan.name} activated via UPI!`);
          await onActivated();
        } catch (err: any) {
          setFlowState('PAYMENT_FAILED');
          const msg = err?.response?.data?.detail || 'Backend verification failed. Subscription remains inactive.';
          setStatusMessage(msg);
          toast.error(msg);
        }
      },
      modal: {
        ondismiss: async () => {
          try {
            await subscriptionsService.reportPaymentFailure({
              razorpay_order_id: order_id,
              status: 'cancelled',
              reason: 'UPI checkout closed before completion.',
            });
          } catch {
            // Non-blocking audit call
          }
          setFlowState('PAYMENT_FAILED');
          setStatusMessage('UPI checkout was cancelled. Subscription remains inactive until payment is verified.');
          await onActivated();
        },
        escape: true,
      },
      retry: { enabled: false },
    };

    const rzp = new window.Razorpay(options);
    rzp.on('payment.failed', async (failResp: any) => {
      const reason = failResp?.error?.description || 'UPI payment failed. Please retry.';
      try {
        await subscriptionsService.reportPaymentFailure({
          razorpay_order_id: order_id,
          status: 'failed',
          reason,
          razorpay_payment_id: failResp?.error?.metadata?.payment_id,
        });
      } catch {
        // Non-blocking
      }
      setFlowState('PAYMENT_FAILED');
      setStatusMessage(reason);
      toast.error(reason);
      await onActivated();
    });
    rzp.open();
  };

  const handleSubmitManualReceipt = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pumpId || !activePlan) return;
    if (txnRef.trim().length < 4) {
      toast.error('Enter a valid UPI Transaction / UTR Reference (min 4 characters).');
      return;
    }
    if (!receiptFile) {
      toast.error('Please attach your UPI payment screenshot or receipt (JPG, PNG, WEBP, or PDF).');
      return;
    }

    setUploadingReceipt(true);
    try {
      const fd = new FormData();
      fd.append('pump_id', pumpId);
      fd.append('plan_id', activePlan.id);
      fd.append('billing_cycle', billingCycle);
      fd.append('payment_method', 'upi');
      fd.append('transaction_reference', txnRef.trim());
      fd.append('manual_note', manualNote.trim());
      fd.append('receipt', receiptFile);

      const res = await subscriptionsService.submitManualReceipt(fd);
      setFlowState('PAYMENT_PENDING');
      setStatusMessage(
        res?.message || 'UPI UTR & receipt submitted. Subscription stays locked until Admin verifies & approves.'
      );
      toast.success('UPI receipt submitted for verification.');
      await onActivated();
      onClose();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || err?.message || 'Failed to upload receipt.');
    } finally {
      setUploadingReceipt(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-label="FuelFlux Scanner UPI Checkout"
    >
      <div className="bg-white rounded-3xl w-full max-w-2xl shadow-2xl border border-slate-200 overflow-hidden my-auto">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-100 bg-slate-50/70">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-orange-500 text-white flex items-center justify-center shadow-sm">
              <QrCode className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-sm font-extrabold text-slate-900">
                FuelFlux UPI Scanner — Zero Gateway Fee Checkout
              </h2>
              <p className="text-[11px] font-semibold text-slate-500">
                Pay directly via UPI Number / QR Scanner · Modules unlock after backend/admin verification
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-slate-200/60 text-slate-500 cursor-pointer"
            aria-label="Close scanner modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-6 space-y-5 max-h-[82vh] overflow-y-auto">
          {/* Plan & Billing Cycle Selection */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500 block mb-1.5">
                Subscription Plan
              </label>
              <select
                value={activePlan.id}
                onChange={(e) => handlePlanChange(e.target.value)}
                className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2.5 text-xs font-bold text-slate-800 outline-none focus:border-orange-500"
              >
                {plans.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500 block mb-1.5">
                Billing Cycle
              </label>
              <div className="grid grid-cols-2 gap-1 bg-slate-100 p-1 rounded-xl border border-slate-200">
                {(['monthly', 'annual'] as const).map((cycle) => (
                  <button
                    key={cycle}
                    type="button"
                    onClick={() => handleCycleChange(cycle)}
                    className={`py-1.5 rounded-lg text-xs font-bold capitalize cursor-pointer transition-all ${
                      billingCycle === cycle
                        ? 'bg-white text-slate-900 shadow-xs'
                        : 'text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    {cycle} {cycle === 'annual' ? '(-10%)' : ''}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Dynamic Price Summary */}
          {breakdown ? (
            <div className="rounded-2xl bg-orange-50/70 border border-orange-200 p-4 flex items-center justify-between flex-wrap gap-3">
              <div>
                <div className="text-[11px] font-bold text-orange-800 uppercase tracking-wider">
                  {activePlan.name} · {billingCycle}
                </div>
                <div className="text-xs font-semibold text-slate-600 mt-0.5">
                  Base ₹{breakdown.subtotal_amount.toLocaleString('en-IN')} + {breakdown.gst_rate}% GST (₹
                  {breakdown.gst_amount.toLocaleString('en-IN')})
                </div>
              </div>
              <div className="text-right">
                <div className="text-[10px] font-extrabold uppercase text-orange-700">Payable Total</div>
                <div className="text-2xl font-black text-slate-900" data-testid="scanner-payable-total">
                  ₹{breakdown.total_amount.toLocaleString('en-IN')}
                </div>
              </div>
            </div>
          ) : (
            <div className="rounded-2xl bg-rose-50 border border-rose-200 p-4 text-xs font-bold text-rose-700">
              Selected billing cycle pricing is unavailable for this plan.
            </div>
          )}

          {/* Payment Method Availability Selector */}
          <div className="space-y-2">
            <label className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500 block">
              Select Payment Method
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {SUBSCRIPTION_PAYMENT_METHODS.map((method) => {
                const isSelected = selectedMethod === method.id && method.enabled;
                return (
                  <button
                    key={method.id}
                    type="button"
                    disabled={!method.enabled}
                    aria-disabled={!method.enabled}
                    onClick={() => handleMethodSelect(method.id)}
                    className={`flex items-start justify-between gap-2.5 p-3 rounded-2xl border text-left transition-all ${
                      isSelected
                        ? 'border-orange-500 bg-orange-50/80 ring-2 ring-orange-500/20 cursor-pointer'
                        : !method.enabled
                        ? 'border-slate-200 bg-slate-50/80 opacity-65 cursor-not-allowed'
                        : 'border-slate-200 bg-white hover:border-slate-300 cursor-pointer'
                    }`}
                  >
                    <div className="flex items-start gap-2.5 min-w-0">
                      <div
                        className={`h-8 w-8 rounded-xl flex items-center justify-center shrink-0 ${
                          method.enabled ? 'bg-orange-500 text-white' : 'bg-slate-200 text-slate-500'
                        }`}
                      >
                        {method.enabled ? <Smartphone className="h-4 w-4" /> : <Lock className="h-3.5 w-3.5" />}
                      </div>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-extrabold text-slate-900">{method.label}</span>
                          {method.enabled ? (
                            <span className="text-[9px] font-extrabold uppercase px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700">
                              Active
                            </span>
                          ) : (
                            <span className="text-[9px] font-extrabold uppercase px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 border border-amber-200">
                              {method.badge || 'Coming Soon'}
                            </span>
                          )}
                        </div>
                        <p className="text-[10px] font-semibold text-slate-500 mt-0.5 leading-snug">
                          {method.description}
                        </p>
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Scanner Mode Switcher: Direct Zero-Fee UPI vs Optional Razorpay Gateway */}
          <div className="flex gap-1 bg-slate-100 p-1 rounded-xl border border-slate-200">
            <button
              type="button"
              onClick={() => setScannerTab('direct_upi')}
              className={`flex-1 py-2 rounded-lg text-xs font-bold cursor-pointer transition-all ${
                scannerTab === 'direct_upi'
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              Direct UPI Number / QR Scanner (₹0 Fee)
            </button>
            <button
              type="button"
              onClick={() => setScannerTab('razorpay')}
              className={`flex-1 py-2 rounded-lg text-xs font-bold cursor-pointer transition-all ${
                scannerTab === 'razorpay'
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              Razorpay UPI Gateway
            </button>
          </div>

          {/* Status Feedback Banner */}
          {statusMessage && (
            <div
              className={`rounded-2xl p-3.5 border flex items-start gap-2.5 text-xs font-semibold ${
                flowState === 'ACTIVE'
                  ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                  : flowState === 'PAYMENT_FAILED'
                  ? 'bg-rose-50 border-rose-200 text-rose-800'
                  : 'bg-indigo-50 border-indigo-200 text-indigo-800'
              }`}
            >
              {flowState === 'ACTIVE' ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
              ) : flowState === 'PAYMENT_FAILED' ? (
                <AlertCircle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
              ) : (
                <Clock className="h-4 w-4 text-indigo-600 shrink-0 mt-0.5" />
              )}
              <span>{statusMessage}</span>
            </div>
          )}

          {scannerTab === 'direct_upi' ? (
            <div className="space-y-4">
              {/* Direct UPI Auto-Amount QR Scanner + FuelFlux Bank Details */}
              <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-4 flex flex-col sm:flex-row items-center gap-4">
                {qrUri ? (
                  <div className="bg-white p-3 rounded-2xl border border-slate-200 shadow-xs shrink-0 text-center max-w-[190px]">
                    <QRCodeSVG value={qrUri} size={148} includeMargin />
                    <div className="mt-1 text-[10px] font-extrabold text-slate-800 truncate">
                      Auto-Amount · ₹{breakdown ? breakdown.total_amount.toLocaleString('en-IN') : '—'}
                    </div>
                    <div className="text-[9px] font-semibold text-emerald-700 truncate">
                      To {merchantName}
                    </div>
                  </div>
                ) : (
                  <div className="bg-white p-4 rounded-2xl border border-dashed border-orange-300 shrink-0 w-44 flex flex-col items-center justify-center text-center gap-1.5">
                    <QrCode className="h-8 w-8 text-orange-500" />
                    <div className="text-[11px] font-extrabold text-slate-800">UPI Scanner Setup</div>
                    <p className="text-[10px] font-semibold text-slate-500 leading-snug">
                      Set <span className="font-mono">FUELFLUX_UPI_VPA</span> in backend{' '}
                      <span className="font-mono">.env</span>.
                    </p>
                  </div>
                )}

                <div className="flex-1 w-full space-y-2.5 text-xs">
                  <div className="flex items-center justify-between flex-wrap gap-1">
                    <span className="font-extrabold text-slate-900">
                      Direct UPI Transfer ({merchantName})
                    </span>
                    <span className="text-[10px] font-extrabold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700">
                      ₹0 Gateway Charges
                    </span>
                  </div>

                  {configuredVpa && (
                    <div className="flex items-center justify-between gap-2 bg-white border border-slate-200 rounded-xl px-3 py-2">
                      <div className="min-w-0">
                        <span className="text-[9px] font-extrabold uppercase text-slate-400 block">
                          FuelFlux Bank UPI ID
                        </span>
                        <span className="font-mono font-bold text-slate-800 truncate block">
                          {configuredVpa}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => copyValue('UPI ID', configuredVpa)}
                        className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-orange-100 text-slate-700 text-[10px] font-bold flex items-center gap-1 cursor-pointer shrink-0"
                      >
                        {copiedField === 'UPI ID' ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                        Copy
                      </button>
                    </div>
                  )}

                  {configuredNumber && configuredNumber !== configuredVpa && (
                    <div className="flex items-center justify-between gap-2 bg-white border border-slate-200 rounded-xl px-3 py-2">
                      <div className="min-w-0">
                        <span className="text-[9px] font-extrabold uppercase text-slate-400 block">
                          Company UPI Number
                        </span>
                        <span className="font-mono font-bold text-slate-800 truncate block">
                          {configuredNumber}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => copyValue('UPI Number', configuredNumber)}
                        className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-orange-100 text-slate-700 text-[10px] font-bold flex items-center gap-1 cursor-pointer shrink-0"
                      >
                        {copiedField === 'UPI Number' ? (
                          <Check className="h-3 w-3" />
                        ) : (
                          <Copy className="h-3 w-3" />
                        )}
                        Copy
                      </button>
                    </div>
                  )}

                  {!configuredVpa && !configuredNumber && (
                    <div className="rounded-xl bg-amber-50 border border-amber-200 px-3 py-2 text-[11px] font-semibold text-amber-800">
                      No direct UPI ID or UPI Number configured in server <span className="font-mono">.env</span> yet. Add{' '}
                      <span className="font-mono">FUELFLUX_UPI_VPA</span> /{' '}
                      <span className="font-mono">FUELFLUX_UPI_NUMBER</span> and restart backend.
                    </div>
                  )}

                  {qrUri && (
                    <a
                      href={qrUri}
                      className="inline-flex items-center gap-1 text-[11px] font-bold text-orange-600 hover:underline"
                    >
                      <ExternalLink className="h-3 w-3" /> Open in GPay / PhonePe / Paytm (₹
                      {breakdown?.total_amount.toLocaleString('en-IN')})
                    </a>
                  )}
                </div>
              </div>

              {/* UTR & Payment Proof Submission */}
              <form onSubmit={handleSubmitManualReceipt} className="space-y-3 border-t border-slate-100 pt-3">
                <div className="text-[11px] font-bold text-slate-700">
                  Step 2 — Enter UTR &amp; Upload Screenshot to Verify ₹
                  {breakdown?.total_amount.toLocaleString('en-IN')}
                </div>

                <div className="space-y-1">
                  <label className="text-[11px] font-bold text-slate-700 block">
                    UPI Transaction / 12-Digit UTR Reference <span className="text-rose-500">*</span>
                  </label>
                  <input
                    type="text"
                    required
                    minLength={4}
                    maxLength={120}
                    value={txnRef}
                    onChange={(e) => setTxnRef(e.target.value)}
                    placeholder="e.g. UTR419283746512"
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2.5 text-xs font-mono font-semibold outline-none focus:border-orange-500"
                  />
                </div>

                <div className="space-y-1">
                  <label className="text-[11px] font-bold text-slate-700 block">
                    UPI Payment Screenshot / Receipt (JPG, PNG, WEBP, PDF) <span className="text-rose-500">*</span>
                  </label>
                  <input
                    type="file"
                    required
                    accept=".jpg,.jpeg,.png,.webp,.pdf,image/jpeg,image/png,image/webp,application/pdf"
                    onChange={(e) => setReceiptFile(e.target.files?.[0] || null)}
                    className="w-full bg-slate-50 border border-dashed border-slate-300 rounded-xl px-3.5 py-2 text-xs font-semibold text-slate-600 file:mr-3 file:py-1 file:px-3 file:rounded-lg file:border-0 file:bg-orange-500 file:text-white file:text-[11px] file:font-bold cursor-pointer"
                  />
                </div>

                <div className="space-y-1">
                  <label className="text-[11px] font-bold text-slate-700 block">Note (Optional)</label>
                  <input
                    type="text"
                    value={manualNote}
                    onChange={(e) => setManualNote(e.target.value)}
                    placeholder="UPI app name or sender remark..."
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2 text-xs font-semibold outline-none focus:border-orange-500"
                  />
                </div>

                <div className="flex justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={onClose}
                    className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-bold text-slate-600 hover:bg-slate-50 cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={uploadingReceipt || !breakdown}
                    className="inline-flex items-center gap-1.5 px-5 py-2 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
                  >
                    {uploadingReceipt ? (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" /> Submitting...
                      </>
                    ) : (
                      <>
                        <Upload className="h-3.5 w-3.5" /> Submit UPI Payment for Verification
                      </>
                    )}
                  </button>
                </div>
              </form>
            </div>
          ) : (
            <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-5 flex flex-col sm:flex-row items-center gap-5">
              <div className="bg-white p-4 rounded-2xl border border-orange-200 shadow-xs shrink-0 w-44 flex flex-col items-center justify-center text-center gap-2">
                <div className="h-12 w-12 rounded-2xl bg-orange-50 border border-orange-200 text-orange-600 flex items-center justify-center">
                  <QrCode className="h-6 w-6" />
                </div>
                <div className="text-[11px] font-extrabold text-slate-900">
                  Razorpay UPI Gateway
                </div>
                <div className="text-[10px] font-semibold text-slate-500 leading-snug">
                  Automated Razorpay UPI Checkout for{' '}
                  <span className="text-orange-600 font-bold">
                    ₹{breakdown ? breakdown.total_amount.toLocaleString('en-IN') : '—'}
                  </span>
                </div>
              </div>

              <div className="flex-1 space-y-3 w-full">
                <div className="space-y-1">
                  <div className="text-xs font-extrabold text-slate-900">
                    Optional Instant Gateway Verification (Razorpay UPI)
                  </div>
                  <p className="text-[11px] font-semibold text-slate-500 leading-relaxed">
                    Uses Razorpay UPI checkout for ₹
                    {breakdown ? breakdown.total_amount.toLocaleString('en-IN') : '—'} (note: standard payment gateway charges apply per Razorpay pricing; use Direct UPI tab for ₹0 fee).
                  </p>
                </div>

                {orderInfo?.order_id && (
                  <div className="text-[10px] font-mono text-slate-500 bg-white border border-slate-200 rounded-xl px-3 py-2">
                    Order Ref: {orderInfo.order_id}
                  </div>
                )}

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={handlePayWithUpi}
                    disabled={
                      !breakdown ||
                      flowState === 'GENERATING_ORDER' ||
                      flowState === 'VERIFYING' ||
                      flowState === 'ACTIVE'
                    }
                    className="flex-1 min-w-[200px] py-2.5 px-4 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-bold flex items-center justify-center gap-2 cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed shadow-md shadow-orange-500/20"
                  >
                    {flowState === 'GENERATING_ORDER' || flowState === 'VERIFYING' ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        {flowState === 'VERIFYING' ? 'Verifying UPI...' : 'Creating Razorpay Order...'}
                      </>
                    ) : flowState === 'ACTIVE' ? (
                      <>
                        <ShieldCheck className="h-4 w-4" /> Verified &amp; Active
                      </>
                    ) : (
                      <>
                        <QrCode className="h-4 w-4" /> Pay ₹{breakdown?.total_amount.toLocaleString('en-IN')} via Razorpay
                      </>
                    )}
                  </button>

                  {orderInfo?.order_id && flowState !== 'ACTIVE' && (
                    <button
                      type="button"
                      onClick={() => pollPaymentStatus(orderInfo.order_id)}
                      className="px-3.5 py-2.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> Check Status
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
