'use client';

import React, { useCallback, useEffect, useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  Eye,
  RefreshCw,
  Search,
  FileCheck,
  Clock,
  Receipt,
  X,
  Building2,
  User,
} from 'lucide-react';
import { toast } from '@/components/feedback/Toast';
import {
  subscriptionsService,
  SubscriptionPaymentItem,
} from '@/services/subscriptions.service';

interface ReceiptVerificationSectionProps {
  onApproved?: () => void;
}

export function ReceiptVerificationSection({ onApproved }: ReceiptVerificationSectionProps) {
  const [statusFilter, setStatusFilter] = useState<'pending_verification' | 'paid' | 'rejected' | 'all'>(
    'pending_verification'
  );
  const [items, setItems] = useState<SubscriptionPaymentItem[]>([]);
  const [counts, setCounts] = useState({ pending_verification: 0, paid: 0, rejected: 0 });
  const [loading, setLoading] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');

  // Active inspection modal
  const [selected, setSelected] = useState<SubscriptionPaymentItem | null>(null);
  const [receiptPreview, setReceiptPreview] = useState<{ url: string; contentType: string } | null>(null);
  const [loadingReceipt, setLoadingReceipt] = useState(false);
  const [adminNote, setAdminNote] = useState('');
  const [rejectReason, setRejectReason] = useState('');
  const [showRejectBox, setShowRejectBox] = useState(false);
  const [acting, setActing] = useState(false);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    try {
      const data = await subscriptionsService.adminListReceiptVerifications(statusFilter);
      setItems(data.verifications || []);
      if (data.counts) setCounts(data.counts);
    } catch {
      toast.error('Failed to load payment receipt verification queue.');
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    loadQueue();
  }, [loadQueue]);

  const closeInspector = () => {
    if (receiptPreview?.url) {
      window.URL.revokeObjectURL(receiptPreview.url);
    }
    setReceiptPreview(null);
    setSelected(null);
    setShowRejectBox(false);
    setRejectReason('');
    setAdminNote('');
  };

  const openInspector = async (item: SubscriptionPaymentItem) => {
    setSelected(item);
    setAdminNote(item.manual_note || '');
    setRejectReason('');
    setShowRejectBox(false);
    setReceiptPreview(null);

    if (item.has_receipt) {
      setLoadingReceipt(true);
      try {
        const blob = await subscriptionsService.adminFetchReceiptBlob(item.id);
        setReceiptPreview(blob);
      } catch {
        toast.error('Could not load receipt file preview.');
      } finally {
        setLoadingReceipt(false);
      }
    }
  };

  const handleApprove = async (item: SubscriptionPaymentItem) => {
    setActing(true);
    try {
      const res = await subscriptionsService.adminApproveReceipt(item.id, adminNote.trim() || undefined);
      toast.success(res?.message || 'Receipt approved! Features unlocked for this station.');
      closeInspector();
      await loadQueue();
      onApproved?.();
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || e?.message || 'Failed to approve receipt.');
    } finally {
      setActing(false);
    }
  };

  const handleReject = async (item: SubscriptionPaymentItem) => {
    if (!rejectReason.trim()) {
      toast.error('Please enter a rejection reason for the pump owner.');
      return;
    }
    setActing(true);
    try {
      const res = await subscriptionsService.adminRejectReceipt(item.id, rejectReason.trim());
      toast.success(res?.message || 'Receipt rejected.');
      closeInspector();
      await loadQueue();
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || e?.message || 'Failed to reject receipt.');
    } finally {
      setActing(false);
    }
  };

  const filtered = items.filter((item) => {
    if (!searchTerm.trim()) return true;
    const q = searchTerm.toLowerCase();
    return (
      item.pump_name?.toLowerCase().includes(q) ||
      item.owner_name?.toLowerCase().includes(q) ||
      item.owner_email?.toLowerCase().includes(q) ||
      item.plan_name?.toLowerCase().includes(q) ||
      item.transaction_reference?.toLowerCase().includes(q)
    );
  });

  const getBadge = (status: string) => {
    const map: Record<string, string> = {
      pending_verification: 'bg-indigo-50 text-indigo-700 border-indigo-200',
      paid: 'bg-emerald-50 text-emerald-700 border-emerald-200',
      rejected: 'bg-rose-50 text-rose-700 border-rose-200',
    };
    return (
      <span
        className={`text-[10px] font-extrabold px-2.5 py-0.5 border rounded-full uppercase ${
          map[status] || 'bg-slate-100 text-slate-600 border-slate-200'
        }`}
      >
        {status.replace('_', ' ')}
      </span>
    );
  };

  return (
    <div className="space-y-5">
      {/* Status Filter Pills + Search */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 bg-white border border-slate-200 p-4 rounded-2xl">
        <div className="flex flex-wrap gap-1.5">
          {[
            { key: 'pending_verification' as const, label: `Pending Verification (${counts.pending_verification})` },
            { key: 'paid' as const, label: `Approved (${counts.paid})` },
            { key: 'rejected' as const, label: `Rejected (${counts.rejected})` },
            { key: 'all' as const, label: 'All' },
          ].map((tab) => (
            <button
              key={tab.key}
              onClick={() => setStatusFilter(tab.key)}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-bold cursor-pointer transition-colors ${
                statusFilter === tab.key
                  ? 'bg-orange-500 text-white shadow-xs'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200/70'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400 pointer-events-none" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Search pump, owner, UTR..."
              className="bg-slate-50 border border-slate-200 rounded-xl pl-9 pr-3 py-1.5 text-xs font-semibold outline-none focus:border-orange-500"
            />
          </div>
          <button
            onClick={loadQueue}
            className="flex items-center gap-1.5 px-3 py-1.5 border border-slate-200 bg-white rounded-xl hover:bg-slate-50 text-xs font-bold text-slate-600 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr className="bg-slate-50 text-[10px] font-bold text-slate-400 uppercase tracking-wider border-b border-slate-200">
                <th className="px-5 py-4">Pump &amp; Owner</th>
                <th className="px-5 py-4">Plan &amp; Cycle</th>
                <th className="px-5 py-4 text-right">Amount (Incl. GST)</th>
                <th className="px-5 py-4">UTR / Txn Ref</th>
                <th className="px-5 py-4">Status</th>
                <th className="px-5 py-4">Submitted</th>
                <th className="px-5 py-4 text-right">Verify &amp; Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs font-semibold text-slate-600">
              {loading ? (
                <tr>
                  <td colSpan={7} className="text-center py-12 text-slate-400 font-bold">
                    Loading receipt verifications...
                  </td>
                </tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={7} className="text-center py-12 text-slate-400 font-bold">
                    <Receipt className="h-7 w-7 mx-auto mb-2 text-slate-300" />
                    No payment receipts in this queue.
                  </td>
                </tr>
              ) : (
                filtered.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50/60 transition-colors">
                    <td className="px-5 py-3.5">
                      <div className="font-extrabold text-slate-800">{item.pump_name || `#${item.pump_id}`}</div>
                      <div className="text-[11px] text-slate-500">
                        {item.owner_name || 'Owner'} · {item.owner_email || '—'}
                      </div>
                    </td>
                    <td className="px-5 py-3.5">
                      <span className="bg-slate-100 border border-slate-200 text-slate-700 text-[10px] font-bold px-2 py-0.5 rounded-md">
                        {item.plan_name || item.plan_id}
                      </span>
                      <span className="text-[10px] text-slate-400 block mt-1 capitalize">
                        {item.billing_cycle} billing
                      </span>
                    </td>
                    <td className="px-5 py-3.5 text-right font-mono font-extrabold text-slate-900">
                      ₹{Number(item.amount || 0).toLocaleString('en-IN')}
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="font-mono text-[11px] font-bold text-slate-800">
                        {item.transaction_reference || '—'}
                      </div>
                      {item.receipt_filename && (
                        <div className="text-[10px] text-slate-400 truncate max-w-[160px]">
                          {item.receipt_filename}
                        </div>
                      )}
                    </td>
                    <td className="px-5 py-3.5">
                      {getBadge(item.status)}
                      {item.status === 'rejected' && item.rejection_reason && (
                        <div className="text-[10px] text-rose-600 mt-1 max-w-[180px] truncate">
                          {item.rejection_reason}
                        </div>
                      )}
                    </td>
                    <td className="px-5 py-3.5 text-slate-400">
                      {item.created_at ? new Date(item.created_at).toLocaleDateString('en-IN') : '—'}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <button
                        onClick={() => openInspector(item)}
                        className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[11px] font-bold cursor-pointer ${
                          item.status === 'pending_verification'
                            ? 'bg-orange-500 hover:bg-orange-600 text-white shadow-xs'
                            : 'border border-slate-200 bg-white hover:bg-slate-50 text-slate-700'
                        }`}
                      >
                        <Eye className="h-3.5 w-3.5" />
                        {item.status === 'pending_verification' ? 'Verify Receipt' : 'Inspect'}
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Receipt Inspection & Approval Modal */}
      {selected && (
        <div className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-3xl w-full max-w-4xl max-h-[92vh] overflow-hidden shadow-2xl border border-slate-200 flex flex-col">
            <div className="flex items-center justify-between px-6 py-4 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <FileCheck className="h-5 w-5 text-orange-500" />
                <div>
                  <h3 className="text-sm font-extrabold text-slate-900">
                    Verify Payment Receipt — {selected.pump_name || selected.pump_id}
                  </h3>
                  <p className="text-[11px] text-slate-500 font-semibold">
                    UTR/Ref: <span className="font-mono">{selected.transaction_reference || '—'}</span> · Amount: ₹
                    {Number(selected.amount || 0).toLocaleString('en-IN')}
                  </p>
                </div>
              </div>
              <button
                onClick={closeInspector}
                className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="p-6 overflow-y-auto grid grid-cols-1 lg:grid-cols-2 gap-6 text-xs">
              {/* Left: Receipt Preview */}
              <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 flex flex-col justify-between min-h-[320px]">
                <div className="flex items-center justify-between mb-3">
                  <span className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500">
                    Uploaded Payment Proof ({selected.receipt_filename || 'Receipt'})
                  </span>
                  {receiptPreview && (
                    <a
                      href={receiptPreview.url}
                      download={selected.receipt_filename || 'receipt'}
                      className="text-[11px] font-bold text-orange-600 hover:underline"
                    >
                      Download File
                    </a>
                  )}
                </div>

                {loadingReceipt ? (
                  <div className="flex-1 flex items-center justify-center text-slate-400 font-bold">
                    Loading uploaded receipt...
                  </div>
                ) : receiptPreview ? (
                  receiptPreview.contentType.includes('pdf') ? (
                    <iframe
                      src={receiptPreview.url}
                      title="Uploaded Payment Receipt"
                      className="w-full h-[340px] rounded-xl border border-slate-200 bg-white"
                    />
                  ) : (
                    <img
                      src={receiptPreview.url}
                      alt="Uploaded Payment Receipt"
                      className="max-h-[340px] mx-auto object-contain rounded-xl border border-slate-200 bg-white"
                    />
                  )
                ) : (
                  <div className="flex-1 flex items-center justify-center text-slate-400 font-bold">
                    No previewable receipt attached.
                  </div>
                )}
              </div>

              {/* Right: Details + Approve / Reject */}
              <div className="space-y-4">
                <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-2.5">
                  <div className="flex items-center gap-2 font-extrabold text-slate-800">
                    <Building2 className="h-4 w-4 text-orange-500" />
                    {selected.pump_name || selected.pump_id}
                  </div>
                  <div className="flex items-center gap-2 text-slate-600">
                    <User className="h-3.5 w-3.5 text-slate-400" />
                    {selected.owner_name || 'N/A'} ({selected.owner_email || '—'})
                    {selected.owner_phone ? ` · ${selected.owner_phone}` : ''}
                  </div>
                  <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/70">
                    <div>
                      <span className="text-[10px] text-slate-400 uppercase font-bold block">Selected Plan</span>
                      <span className="font-extrabold text-slate-800">
                        {selected.plan_name || selected.plan_id} ({selected.billing_cycle})
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] text-slate-400 uppercase font-bold block">Total Payable</span>
                      <span className="font-extrabold text-emerald-700">
                        ₹{Number(selected.amount || 0).toLocaleString('en-IN')}
                      </span>
                    </div>
                  </div>
                  {selected.manual_note && (
                    <div className="pt-2 border-t border-slate-200/70">
                      <span className="text-[10px] text-slate-400 uppercase font-bold block">Owner Note</span>
                      <p className="text-slate-700 font-medium">{selected.manual_note}</p>
                    </div>
                  )}
                </div>

                {selected.status === 'pending_verification' ? (
                  <div className="space-y-3">
                    <div>
                      <label className="text-[11px] font-bold text-slate-600 block mb-1">
                        Admin Verification Note (Optional)
                      </label>
                      <input
                        type="text"
                        value={adminNote}
                        onChange={(e) => setAdminNote(e.target.value)}
                        placeholder="e.g. Verified UTR credit in HDFC bank statement"
                        className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2 text-xs font-semibold outline-none focus:border-orange-500"
                      />
                    </div>

                    {showRejectBox && (
                      <div className="space-y-2 p-3.5 bg-rose-50 border border-rose-200 rounded-2xl">
                        <label className="text-[11px] font-bold text-rose-800 block">
                          Rejection Reason (Required)
                        </label>
                        <textarea
                          rows={2}
                          value={rejectReason}
                          onChange={(e) => setRejectReason(e.target.value)}
                          placeholder="e.g. UTR mismatch / blurry screenshot / amount short"
                          className="w-full bg-white border border-rose-200 rounded-xl p-2.5 text-xs font-semibold outline-none focus:border-rose-500"
                        />
                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setShowRejectBox(false)}
                            className="px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-600 text-[11px] font-bold cursor-pointer"
                          >
                            Cancel
                          </button>
                          <button
                            type="button"
                            disabled={acting}
                            onClick={() => handleReject(selected)}
                            className="px-3.5 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-[11px] font-bold cursor-pointer disabled:opacity-50"
                          >
                            Confirm Rejection
                          </button>
                        </div>
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2.5 pt-1">
                      <button
                        type="button"
                        disabled={acting}
                        onClick={() => handleApprove(selected)}
                        className="flex-1 inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
                      >
                        <CheckCircle2 className="h-4 w-4" />
                        Verify &amp; Approve (Unlock Features)
                      </button>
                      {!showRejectBox && (
                        <button
                          type="button"
                          disabled={acting}
                          onClick={() => setShowRejectBox(true)}
                          className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 text-xs font-bold cursor-pointer disabled:opacity-50"
                        >
                          <XCircle className="h-4 w-4" />
                          Reject
                        </button>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="p-4 rounded-2xl border border-slate-200 bg-slate-50 space-y-1">
                    <div className="flex items-center gap-2 font-extrabold text-slate-800">
                      <Clock className="h-4 w-4 text-slate-500" />
                      Status: <span className="uppercase">{selected.status.replace('_', ' ')}</span>
                    </div>
                    {selected.rejection_reason && (
                      <p className="text-rose-600 font-semibold">Reason: {selected.rejection_reason}</p>
                    )}
                    {selected.verified_at && (
                      <p className="text-slate-500">
                        Reviewed on {new Date(selected.verified_at).toLocaleString('en-IN')}
                      </p>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
