'use client';

import React, { useEffect, useState, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import {
  MapPin, ShieldAlert, UserCheck, Clock, RefreshCw,
  CheckCircle2, XCircle, Play, RotateCcw,
} from 'lucide-react';
import backendApi from '@/lib/backendApi';
import { buildApiUrl } from '@/lib/api-config';
import { toast } from '@/components/feedback/Toast';

export interface MonitoredEmployee {
  attendant_id: string;
  employee_id: string;
  name: string;
  shift: string | null;
  pump_id: string;
  pump_name: string;
  radius: number;
  gps_configured: boolean;
  inside: boolean | null;
  distance: number | null;
  minutes: number | null;
  prediction: string | null;
  confidence: number | null;
  action: string | null;
  source: string | null;
  warnings: number;
  color: 'green' | 'yellow' | 'red';
  attendance: string | null;
}

export interface PendingReviewItem {
  incident_id: string;
  attendant_id: string;
  employee_code: string;
  employee_name: string;
  started: string;
  outcome: string;
  explanation: string | null;
  has_snapshot: boolean;
}

interface SummaryData {
  mode: string;
  total: number;
  inside: number;
  outside: number;
  warning1: number;
  warning2: number;
  absent: number;
  pending_reviews: PendingReviewItem[];
  employees: MonitoredEmployee[];
}

const ACTION_TEXT: Record<string, string> = {
  none: 'OK',
  warning: 'Warning given',
  watching: 'Outside - watching',
  unreliable_ignored: 'GPS/Cam weak, not counted',
  too_short: 'Too short (<5m), not counted',
  authorised_break: 'Authorised break',
  absent: 'Marked ABSENT',
  flagged_for_review: 'Needs review',
};

const ATT_TEXT: Record<string, string> = {
  PRESENT: 'Present',
  ABSENT: 'ABSENT',
  REVERSED_BY_MANAGER: 'Present (Reversed)',
};

const toLocalIso = (d: Date) => {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};

export default function LiveGeofenceMonitor() {
  const router = useRouter();
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<string>('');
  const [distanceM, setDistanceM] = useState<number>(20);
  const [gpsAcc, setGpsAcc] = useState<number>(8);
  const [simTime, setSimTime] = useState<Date>(() => new Date());
  const [simLog, setSimLog] = useState<string>('');
  const [busy, setBusy] = useState(false);

  const fetchSummary = useCallback(async () => {
    try {
      const res = await backendApi.get<SummaryData>('/monitoring/summary');
      setSummary(res.data);
      setSelectedId((prev) => prev || res.data.employees[0]?.attendant_id || '__ALL__');
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to load live monitoring');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchSummary();
    const timer = setInterval(fetchSummary, 5000);
    return () => clearInterval(timer);
  }, [fetchSummary]);

  const sendLocation = async (targetId: string, dist: number, acc: number, ts: Date) => {
    const res = await backendApi.post('/monitoring/location', {
      attendant_id: targetId,
      distance_m: dist,
      gps_accuracy: acc,
      timestamp: toLocalIso(ts),
    });
    return res.data;
  };

  const handleSend = async () => {
    if (!selectedId) return;
    setBusy(true);
    try {
      const data = await sendLocation(selectedId, distanceM, gpsAcc, simTime);
      if (selectedId === '__ALL__') {
        const counts: Record<string, number> = {};
        for (const r of data.results) {
          const msg = r.decision.message;
          counts[msg] = (counts[msg] || 0) + 1;
        }
        setSimLog(`Sent ${distanceM} m to all ${data.count} employees: ${Object.entries(counts).map(([m, n]) => `${n}x ${m}`).join(', ')}`);
      } else {
        const r = data.result;
        setSimLog(`${r.name}: ${r.distance_m} m (limit ${r.allowed_radius_m} m, ${r.outside_minutes} min) -> ${r.decision.message}`);
      }
      await fetchSummary();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Location ping failed');
    } finally {
      setBusy(false);
    }
  };

  const handleDemoOne = async () => {
    if (!summary?.employees.length) return;
    const target = selectedId && selectedId !== '__ALL__' ? selectedId : summary.employees[0].attendant_id;
    setSelectedId(target);
    setBusy(true);
    let clock = new Date(simTime);
    let log = '';
    const steps: Array<[number, number]> = [
      [20, 0], [300, 0], [300, 10], [20, 15], [300, 20], [300, 10], [20, 15], [300, 20], [300, 10],
    ];
    try {
      for (const [d, mins] of steps) {
        clock = new Date(clock.getTime() + mins * 60000);
        setSimTime(clock);
        setDistanceM(d);
        const res = await sendLocation(target, d, 8, clock);
        log += `${d} m (+${mins} min) -> ${res.result.decision.message}\n`;
        setSimLog(log);
      }
      await fetchSummary();
      toast.success('Single-employee demo completed');
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Demo failed');
    } finally {
      setBusy(false);
    }
  };

  const handleDemoMix = async () => {
    if (!summary?.employees.length) return;
    setBusy(true);
    setSimLog('Resetting and simulating pump employees...');
    try {
      await backendApi.post('/monitoring/reset');
      const base = new Date();
      setSimTime(base);
      const t = (m: number) => new Date(base.getTime() + m * 60000);
      const list = summary.employees;
      for (let i = 0; i < list.length; i++) {
        const emp = list[i];
        const mod = list.length <= 2 ? i : i % 6;
        if (mod === 0 && list.length > 2) {
          await sendLocation(emp.attendant_id, 20, 8, base);
        } else if (mod === 1 && list.length > 3) {
          await sendLocation(emp.attendant_id, 20, 8, t(-5));
          await sendLocation(emp.attendant_id, 300, 8, t(0));
          await sendLocation(emp.attendant_id, 300, 8, t(10));
        } else if (mod === 2 && list.length > 4) {
          for (const [d, m] of [[20, -5], [300, 0], [300, 10], [20, 15], [300, 20], [300, 30]]) {
            await sendLocation(emp.attendant_id, d, 8, t(m));
          }
        } else if (i === list.length - 1) {
          for (const [d, m] of [[20, -5], [300, 0], [300, 10], [20, 15], [300, 20], [300, 30], [20, 35], [300, 40], [300, 50]]) {
            await sendLocation(emp.attendant_id, d, 8, t(m));
          }
        } else {
          await sendLocation(emp.attendant_id, 20, 8, base);
        }
      }
      setSimTime(t(50));
      await fetchSummary();
      setSimLog('Clean realistic mix simulated across your pump employees.');
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Simulation failed');
    } finally {
      setBusy(false);
    }
  };

  const handleReset = async () => {
    setBusy(true);
    try {
      await backendApi.post('/monitoring/reset');
      setSimTime(new Date());
      setSimLog('Live monitor reset.');
      await fetchSummary();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Reset failed');
    } finally {
      setBusy(false);
    }
  };

  const handleReview = async (incidentId: string, decision: 'approve_exception' | 'uphold') => {
    try {
      await backendApi.post('/monitoring/review', { incident_id: incidentId, decision });
      toast.success(decision === 'approve_exception' ? 'Exception approved & absence reversed' : 'Decision upheld');
      await fetchSummary();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Review failed');
    }
  };

  if (loading) {
    return (
      <div className="min-h-[200px] flex items-center justify-center">
        <div className="animate-spin rounded-full h-7 w-7 border-t-2 border-orange-500" />
      </div>
    );
  }

  const employees = summary?.employees ?? [];

  return (
    <div className="flex flex-col gap-6">
      {/* Header + Mode badge */}
      <div className="flex flex-wrap justify-between items-center gap-3 border-b border-slate-100 pb-3">
        <div>
          <h2 className="text-sm font-extrabold flex items-center gap-2 text-slate-900">
            <UserCheck className="h-5 w-5 text-orange-500" /> Live Geofence &amp; Attendance Monitor
          </h2>
          <p className="text-[11px] text-slate-500 mt-0.5">
            Rule: 5+ min outside pump area = Warning. After 2 warnings, next violation = ABSENT (weak GPS &gt;50m ignored).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 font-mono text-[10px] font-bold">
            MODE: {summary?.mode ?? 'SIMPLE_RULES'}
          </span>
          <button
            onClick={fetchSummary}
            className="p-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-slate-600 cursor-pointer"
            title="Refresh"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
        {[
          { label: 'Total', val: summary?.total ?? 0, cls: 'text-slate-800' },
          { label: 'Inside', val: summary?.inside ?? 0, cls: 'text-emerald-600' },
          { label: 'Outside', val: summary?.outside ?? 0, cls: 'text-amber-600' },
          { label: 'Warning 1', val: summary?.warning1 ?? 0, cls: 'text-amber-600' },
          { label: 'Warning 2', val: summary?.warning2 ?? 0, cls: 'text-orange-600' },
          { label: 'Absent', val: summary?.absent ?? 0, cls: 'text-red-600' },
          { label: 'Review Queue', val: summary?.pending_reviews.length ?? 0, cls: 'text-red-600' },
        ].map((c) => (
          <div key={c.label} className="bg-slate-50 border border-slate-100 rounded-2xl p-3 text-center">
            <p className={`text-xl font-extrabold ${c.cls}`}>{c.val}</p>
            <p className="text-[10px] font-bold uppercase text-slate-400 tracking-wider mt-0.5">{c.label}</p>
          </div>
        ))}
      </div>

      <div className="grid lg:grid-cols-3 gap-6 items-start">
        {/* Left: Live Employee Table + Manager Review */}
        <div className="lg:col-span-2 flex flex-col gap-5 min-w-0">
          <div className="overflow-x-auto border border-slate-100 rounded-2xl">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-100 font-bold text-slate-500 text-[10px] uppercase">
                  <th className="p-3">Employee</th>
                  <th className="p-3">Inside?</th>
                  <th className="p-3">Dist / Limit</th>
                  <th className="p-3">Min Out</th>
                  <th className="p-3">Warnings</th>
                  <th className="p-3">Attendance</th>
                  <th className="p-3">Last Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {employees.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="p-6 text-center text-slate-400">
                      No employees onboarded yet. Add an employee in &ldquo;All Employees&rdquo; first.
                    </td>
                  </tr>
                ) : (
                  employees.map((e) => (
                    <tr
                      key={e.attendant_id}
                      onClick={() => router.push(`/dashboard/employees/${e.attendant_id}`)}
                      className="hover:bg-orange-50/40 cursor-pointer transition-colors"
                    >
                      <td className="p-3">
                        <div className="flex items-center gap-2">
                          <span
                            className={`h-2.5 w-2.5 rounded-full shrink-0 ${
                              e.color === 'red' ? 'bg-red-500' : e.color === 'yellow' ? 'bg-amber-400' : 'bg-emerald-500'
                            }`}
                          />
                          <div>
                            <div className="font-bold text-slate-800">{e.name}</div>
                            <div className="text-[10px] text-slate-400 font-mono">{e.employee_id}</div>
                          </div>
                        </div>
                      </td>
                      <td className="p-3 font-semibold">{e.inside === null ? '—' : e.inside ? 'Yes' : 'No'}</td>
                      <td className="p-3 font-mono text-slate-600">
                        {e.distance !== null ? `${e.distance}m` : '—'} / {e.radius}m
                      </td>
                      <td className="p-3 font-mono">{e.minutes !== null ? `${e.minutes}m` : '—'}</td>
                      <td className="p-3 font-bold">{e.warnings}</td>
                      <td className="p-3">
                        <span
                          className={`px-2 py-0.5 rounded-md text-[10px] font-bold ${
                            e.attendance === 'ABSENT'
                              ? 'bg-red-100 text-red-700'
                              : e.attendance
                                ? 'bg-emerald-100 text-emerald-700'
                                : 'bg-slate-100 text-slate-500'
                          }`}
                        >
                          {e.attendance ? (ATT_TEXT[e.attendance] ?? e.attendance) : '—'}
                        </span>
                      </td>
                      <td className="p-3 text-slate-600">{e.action ? (ACTION_TEXT[e.action] ?? e.action) : '—'}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Awaiting Manager Review */}
          <div className="border border-slate-100 rounded-2xl p-4 bg-slate-50/50">
            <h3 className="text-xs font-extrabold text-slate-800 flex items-center gap-1.5 mb-3">
              <ShieldAlert className="h-4 w-4 text-red-500" /> Awaiting Manager Review ({summary?.pending_reviews.length ?? 0})
            </h3>
            {!summary?.pending_reviews.length ? (
              <p className="text-xs text-slate-400">No flagged or absent incidents pending review.</p>
            ) : (
              <div className="flex flex-col gap-3">
                {summary.pending_reviews.map((item) => (
                  <div key={item.incident_id} className="bg-white border border-slate-200 rounded-xl p-3 flex flex-wrap justify-between items-center gap-3">
                    <div>
                      <div className="text-xs font-bold text-slate-800">
                        {item.employee_name} <span className="font-mono text-orange-500">({item.employee_code})</span> — {item.incident_id}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        Outcome: <span className="font-semibold text-red-600 uppercase">{item.outcome}</span>
                        {item.explanation ? ` • Explanation: ${item.explanation}` : ''}
                      </div>
                      {item.has_snapshot && (
                        <img
                          src={buildApiUrl(`/monitoring/snapshot/${item.incident_id}`)}
                          alt="CCTV Incident Snapshot"
                          className="mt-2 rounded-lg max-w-[180px] border border-slate-200"
                        />
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => handleReview(item.incident_id, 'approve_exception')}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-bold cursor-pointer"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" /> Approve Exception
                      </button>
                      <button
                        onClick={() => handleReview(item.incident_id, 'uphold')}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-red-600 hover:bg-red-700 text-white text-[11px] font-bold cursor-pointer"
                      >
                        <XCircle className="h-3.5 w-3.5" /> Uphold
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Right: Geofence Simulator */}
        <div className="border border-slate-200 rounded-2xl p-4 bg-slate-50 flex flex-col gap-3">
          <h3 className="text-xs font-extrabold text-slate-800 flex items-center gap-1.5">
            <MapPin className="h-4 w-4 text-orange-500" /> Test Geofence Rules (Simulator)
          </h3>

          <select
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            className="w-full bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs font-semibold"
          >
            <option value="__ALL__">All employees ({employees.length})</option>
            {employees.map((e) => (
              <option key={e.attendant_id} value={e.attendant_id}>
                {e.name} ({e.employee_id})
              </option>
            ))}
          </select>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-[10px] font-bold text-slate-500">Distance (m)</label>
              <input
                type="number"
                min={0}
                value={distanceM}
                onChange={(e) => setDistanceM(Number(e.target.value))}
                className="w-full bg-white border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="text-[10px] font-bold text-slate-500">GPS accuracy (m)</label>
              <input
                type="number"
                min={0}
                value={gpsAcc}
                onChange={(e) => setGpsAcc(Number(e.target.value))}
                className="w-full bg-white border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs"
              />
            </div>
          </div>

          <div className="text-[11px] text-slate-600 flex items-center gap-1">
            <Clock className="h-3.5 w-3.5 text-slate-400" />
            <span>Sim time: <b>{simTime.toLocaleTimeString()}</b></span>
          </div>

          <div className="flex flex-wrap gap-1.5">
            <button
              disabled={busy || !employees.length}
              onClick={handleSend}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
            >
              Send location
            </button>
            {[2, 10, 30].map((m) => (
              <button
                key={m}
                onClick={() => setSimTime(new Date(simTime.getTime() + m * 60000))}
                className="px-2.5 py-1.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-100 text-xs font-semibold cursor-pointer"
              >
                +{m}m
              </button>
            ))}
          </div>

          <div className="flex flex-col gap-1.5 pt-1">
            <button
              disabled={busy || !employees.length}
              onClick={handleDemoOne}
              className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-orange-500 hover:bg-orange-600 disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
            >
              <Play className="h-3.5 w-3.5" /> Demo 1 employee (W1 -&gt; W2 -&gt; Absent)
            </button>
            <div className="grid grid-cols-2 gap-1.5">
              <button
                disabled={busy || !employees.length}
                onClick={handleDemoMix}
                className="px-2.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-900 disabled:opacity-50 text-white text-[11px] font-bold cursor-pointer"
              >
                Demo all (mix)
              </button>
              <button
                disabled={busy}
                onClick={handleReset}
                className="inline-flex items-center justify-center gap-1 px-2.5 py-2 rounded-xl bg-red-50 border border-red-200 hover:bg-red-100 text-red-600 text-[11px] font-bold cursor-pointer"
              >
                <RotateCcw className="h-3 w-3" /> Reset
              </button>
            </div>
          </div>

          {simLog && (
            <pre className="bg-white border border-slate-200 rounded-xl p-2.5 text-[11px] text-slate-700 whitespace-pre-wrap max-h-40 overflow-y-auto">
              {simLog}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
