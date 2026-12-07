'use client';

import React from 'react';
import { ReceiptVerificationSection } from '@/components/admin/ReceiptVerificationSection';

export default function AdminReceiptApprovalsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-extrabold text-slate-900 tracking-tight">
          Subscription Payment Receipt Approvals
        </h1>
        <p className="text-xs text-slate-500 font-semibold mt-0.5">
          Verify uploaded pump owner payment receipts and approve plans to unlock dashboard features &amp; issue GST tax invoices.
        </p>
      </div>

      <ReceiptVerificationSection />
    </div>
  );
}
