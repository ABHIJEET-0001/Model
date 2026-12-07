'use client';

import React, { useEffect, useState } from 'react';
import { LineChart, Mail, Phone, RefreshCw, Settings2, X } from 'lucide-react';
import { toast } from '@/components/feedback/Toast';
import backendApi from '@/lib/backendApi';

interface Investor {
  id: string;
  name: string;
  email: string;
  phone: string | null;
  is_active: boolean;
  created_at: string | null;
}

interface PumpOption {
  id: string;
  name: string;
  address: string | null;
  status: string;
}

export default function AdminInvestorsPage() {
  const [investors, setInvestors] = useState<Investor[]>([]);
  const [isLoading, setLoading] = useState(false);
  const [selectedInvestor, setSelectedInvestor] = useState<Investor | null>(null);
  const [portfolioName, setPortfolioName] = useState('');
  const [pumps, setPumps] = useState<PumpOption[]>([]);
  const [assignedPumpIds, setAssignedPumpIds] = useState<string[]>([]);
  const [isAssignmentLoading, setAssignmentLoading] = useState(false);
  const [isSaving, setSaving] = useState(false);

  const fetchInvestors = async () => {
    setLoading(true);
    try {
      const res = await backendApi.get('/admin/investors?page=1&limit=100');
      setInvestors(res.data.data?.investors || []);
    } catch {
      toast.error('Failed to load investors.');
    }
    finally { setLoading(false); }
  };

  const openAssignment = async (investor: Investor) => {
    setSelectedInvestor(investor);
    setAssignmentLoading(true);
    setAssignedPumpIds([]);
    try {
      const [assignmentResponse, pumpsResponse] = await Promise.all([
        backendApi.get(`/admin/investor-portfolios/${investor.id}`),
        backendApi.get('/admin/pumps?page=1&limit=100'),
      ]);
      const firstPage = pumpsResponse.data.data;
      const pageCount = Number(firstPage?.pages || 1);
      const remainingPages = await Promise.all(
        Array.from({ length: Math.max(0, pageCount - 1) }, (_, index) =>
          backendApi.get(`/admin/pumps?page=${index + 2}&limit=100`)
        )
      );
      const allPumps = [
        ...(firstPage?.pumps || []),
        ...remainingPages.flatMap((response) => response.data.data?.pumps || []),
      ] as PumpOption[];
      const assignment = assignmentResponse.data;
      setPumps(allPumps);
      setAssignedPumpIds(assignment.pump_ids || []);
      setPortfolioName(assignment.name || `${investor.name} Portfolio`);
    } catch {
      toast.error('Unable to load stations or the current investor assignment.');
      setSelectedInvestor(null);
    } finally {
      setAssignmentLoading(false);
    }
  };

  const saveAssignment = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedInvestor || !portfolioName.trim()) return;

    setSaving(true);
    try {
      await backendApi.put(`/admin/investor-portfolios/${selectedInvestor.id}`, {
        name: portfolioName.trim(),
        pump_ids: assignedPumpIds,
      });
      toast.success('Investor station assignment saved.');
      setSelectedInvestor(null);
    } catch {
      toast.error('Failed to save the investor station assignment.');
    } finally {
      setSaving(false);
    }
  };

  const togglePump = (pumpId: string) => {
    setAssignedPumpIds((current) =>
      current.includes(pumpId)
        ? current.filter((id) => id !== pumpId)
        : [...current, pumpId]
    );
  };

  useEffect(() => { fetchInvestors(); }, []);

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-xl font-extrabold text-slate-900 tracking-tight">Platform Investors</h1>
          <p className="text-xs text-slate-500 font-semibold mt-0.5">Financial backers registered on the FuelFlux platform.</p>
        </div>
        <button onClick={fetchInvestors} className="flex items-center gap-1.5 px-3 py-1.5 border border-slate-200 bg-white rounded-xl hover:bg-slate-50 text-xs font-bold text-slate-600 outline-none cursor-pointer">
          <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? 'animate-spin' : ''}`} /> Refresh
        </button>
      </div>

      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr className="bg-slate-50 text-[10px] font-bold text-slate-400 uppercase tracking-wider border-b border-slate-200">
                <th className="px-6 py-4">Investor Profile</th>
                <th className="px-6 py-4">Contact</th>
                <th className="px-6 py-4">Status</th>
                <th className="px-6 py-4">Joined</th>
                <th className="px-6 py-4">Portfolio access</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs font-semibold text-slate-600">
              {isLoading ? (
                <tr><td colSpan={5} className="text-center py-10 text-slate-400 font-bold">Loading investors...</td></tr>
              ) : investors.length === 0 ? (
                <tr><td colSpan={5} className="text-center py-10 text-slate-400 font-bold">No investors registered.</td></tr>
              ) : investors.map((inv) => (
                <tr key={inv.id} className="hover:bg-slate-50/50 transition-colors">
                  <td className="px-6 py-4">
                    <div className="flex gap-3 items-center">
                      <div className="h-8 w-8 rounded-lg bg-orange-50 text-orange-500 border border-orange-100 flex items-center justify-center shrink-0">
                        <LineChart className="h-4 w-4" />
                      </div>
                      <div>
                        <span className="text-slate-800 font-extrabold block">{inv.name}</span>
                        <span className="text-[10px] text-slate-400 font-mono">ID: #{inv.id}</span>
                      </div>
                    </div>
                  </td>
                  <td className="px-6 py-4 space-y-1">
                    <div className="flex items-center gap-1.5">
                      <Mail className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                      <span>{inv.email}</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Phone className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                      <span>{inv.phone ? `+91 ${inv.phone}` : '—'}</span>
                    </div>
                  </td>
                  <td className="px-6 py-4">
                    {inv.is_active
                      ? <span className="text-[9px] font-bold text-emerald-600 bg-emerald-50 border border-emerald-100 px-2 py-0.5 rounded-full uppercase">Active</span>
                      : <span className="text-[9px] font-bold text-slate-500 bg-slate-50 border border-slate-200 px-2 py-0.5 rounded-full uppercase">Inactive</span>
                    }
                  </td>
                  <td className="px-6 py-4 text-slate-500">
                    {inv.created_at ? new Date(inv.created_at).toLocaleDateString('en-IN') : '—'}
                  </td>
                  <td className="px-6 py-4">
                    <button
                      onClick={() => openAssignment(inv)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-bold text-slate-700 hover:bg-slate-50"
                    >
                      <Settings2 className="h-3.5 w-3.5" />
                      Manage stations
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="px-6 py-3 border-t border-slate-100 bg-slate-50 text-[10px] font-bold text-slate-400">
          {investors.length} investors registered
        </div>
      </div>

      {selectedInvestor && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/50 p-4">
          <form
            onSubmit={saveAssignment}
            className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl"
            role="dialog"
            aria-modal="true"
            aria-labelledby="investor-assignment-title"
          >
            <div className="flex items-start justify-between border-b border-slate-100 p-5">
              <div>
                <h2 id="investor-assignment-title" className="text-lg font-extrabold text-slate-900">
                  Assign stations
                </h2>
                <p className="mt-1 text-xs text-slate-500">{selectedInvestor.name} · {selectedInvestor.email}</p>
              </div>
              <button type="button" onClick={() => setSelectedInvestor(null)} aria-label="Close assignment dialog">
                <X className="h-5 w-5 text-slate-500" />
              </button>
            </div>

            <div className="space-y-4 overflow-y-auto p-5">
              <label className="block space-y-1.5">
                <span className="text-xs font-bold text-slate-700">Portfolio name</span>
                <input
                  value={portfolioName}
                  onChange={(event) => setPortfolioName(event.target.value)}
                  maxLength={120}
                  required
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-orange-500"
                />
              </label>

              <div>
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-700">Authorized stations</span>
                  <span className="text-xs text-slate-500">{assignedPumpIds.length} selected</span>
                </div>
                {isAssignmentLoading ? (
                  <p className="rounded-lg bg-slate-50 p-6 text-center text-sm text-slate-500">Loading assignment and stations…</p>
                ) : pumps.length === 0 ? (
                  <p className="rounded-lg bg-amber-50 p-4 text-sm text-amber-800">No station records are available to assign.</p>
                ) : (
                  <div className="max-h-72 space-y-2 overflow-y-auto rounded-lg border border-slate-200 p-2">
                    {pumps.map((pump) => (
                      <label key={pump.id} className="flex cursor-pointer items-start gap-3 rounded-lg p-2 hover:bg-slate-50">
                        <input
                          type="checkbox"
                          checked={assignedPumpIds.includes(pump.id)}
                          onChange={() => togglePump(pump.id)}
                          className="mt-0.5 accent-orange-500"
                        />
                        <span className="min-w-0 flex-1">
                          <span className="block font-bold text-slate-800">{pump.name}</span>
                          <span className="block truncate text-[11px] text-slate-500">{pump.address || 'Address not provided'} · {pump.status}</span>
                        </span>
                      </label>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-100 p-4">
              <button
                type="button"
                onClick={() => setSelectedInvestor(null)}
                className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-bold text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={isAssignmentLoading || isSaving || !portfolioName.trim()}
                className="rounded-lg bg-orange-500 px-4 py-2 text-xs font-bold text-white disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isSaving ? 'Saving…' : 'Save assignment'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}