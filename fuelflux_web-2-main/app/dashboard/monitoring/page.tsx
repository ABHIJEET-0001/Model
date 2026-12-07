'use client';

import React, { useCallback, useEffect, useState } from 'react';
import {
  MapPin,
  RefreshCw,
  ShieldAlert,
  UserCheck,
  Clock,
  CheckCircle2,
  XCircle,
  Coffee,
  Send,
  ShieldCheck,
  History,
} from 'lucide-react';
import { toast } from '@/components/feedback/Toast';
import { useAuthStore } from '@/stores/auth.store';
import {
  monitoringService,
  MonitoringSummary,
  MonitoredEmployee,
  EmployeeWarningItem,
  EmployeeIncidentItem,
  MonitoringAttendanceItem,
} from '@/services/monitoring.service';

const COLOR_BADGE: Record<MonitoredEmployee['color'], string> = {
  green: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  yellow: 'bg-amber-50 text-amber-700 border-amber-200',
  red: 'bg-rose-50 text-rose-700 border-rose-200',
};

const ATT_LABEL: Record<string, string> = {
  PRESENT: 'Present',
  ABSENT: 'ABSENT',
  REVERSED_BY_MANAGER: 'Present (Reversed)',
};

const toLocalDateTimeInput = (d: Date) => {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};

const toLocalDateInput = (d: Date) => {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
};

export default function MonitoringPage() {
  const { user } = useAuthStore();
  const [summary, setSummary] = useState<MonitoringSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const [selectedId, setSelectedId] = useState<string>('');
  const [warnings, setWarnings] = useState<EmployeeWarningItem[]>([]);
  const [incidents, setIncidents] = useState<EmployeeIncidentItem[]>([]);
  const [attendanceRecords, setAttendanceRecords] = useState<MonitoringAttendanceItem[]>([]);

  // Location check form
  const [distanceM, setDistanceM] = useState<number>(20);
  const [gpsAcc, setGpsAcc] = useState<number>(8);
  const [checkTime, setCheckTime] = useState<string>(() => toLocalDateTimeInput(new Date()));

  // Review note & break minutes
  const [reviewNotes, setReviewNotes] = useState<Record<string, string>>({});
  const [breakMinutes, setBreakMinutes] = useState<number>(15);

  // Admin attendance override form
  const [adminDate, setAdminDate] = useState<string>(() => toLocalDateInput(new Date()));
  const [adminNote, setAdminNote] = useState<string>('');

  const isAdmin =
    Boolean(summary?.is_admin) ||
    Boolean(user?.roles?.some((r) => r === 'admin' || r === 'superadmin'));

  const loadEmployeeDetails = useCallback(async (attendantId: string) => {
    if (!attendantId) return;
    try {
      const [wRes, aRes] = await Promise.all([
        monitoringService.getEmployeeWarnings(attendantId),
        monitoringService.getEmployeeAttendance(attendantId),
      ]);
      setWarnings(wRes.warnings);
      setIncidents(wRes.incidents);
      setAttendanceRecords(aRes.records);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to load employee history');
    }
  }, []);

  const fetchSummary = useCallback(async () => {
    try {
      const data = await monitoringService.getSummary();
      setSummary(data);
      setSelectedId((prev) => prev || data.employees[0]?.attendant_id || '');
    } catch (err: any) {
      toast.error(err?.message || 'Failed to load monitoring summary');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchSummary();
    const id = setInterval(fetchSummary, 8000);
    return () => clearInterval(id);
  }, [fetchSummary]);

  useEffect(() => {
    if (selectedId) {
      loadEmployeeDetails(selectedId);
    }
  }, [selectedId, loadEmployeeDetails]);

  const selectedEmployee = summary?.employees.find((e) => e.attendant_id === selectedId) || null;

  const handleSendLocation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedId) return;
    setBusy(true);
    try {
      const res = await monitoringService.sendLocation({
        attendant_id: selectedId,
        distance_m: distanceM,
        gps_accuracy: gpsAcc,
        timestamp: checkTime ? `${checkTime}:00` : undefined,
      });
      const d = res.result?.decision;
      toast.success(d?.message || 'Location processed');
      await Promise.all([fetchSummary(), loadEmployeeDetails(selectedId)]);
    } catch (err: any) {
      toast.error(err?.message || 'Location update failed');
    } finally {
      setBusy(false);
    }
  };

  const handleReview = async (
    attendantId: string,
    incidentId: string,
    decision: 'approve_exception' | 'uphold'
  ) => {
    setBusy(true);
    try {
      await monitoringService.reviewIncident(
        attendantId,
        incidentId,
        decision,
        reviewNotes[incidentId] || ''
      );
      toast.success(
        decision === 'approve_exception'
          ? 'Exception approved; warning & absence reversed'
          : 'Violation upheld'
      );
      await fetchSummary();
      if (selectedId) await loadEmployeeDetails(selectedId);
    } catch (err: any) {
      toast.error(err?.message || 'Review failed');
    } finally {
      setBusy(false);
    }
  };

  const handleBreak = async () => {
    if (!selectedId) return;
    setBusy(true);
    try {
      await monitoringService.grantBreak(selectedId, breakMinutes);
      toast.success(`Authorised ${breakMinutes}m break granted`);
      await fetchSummary();
    } catch (err: any) {
      toast.error(err?.message || 'Could not grant break');
    } finally {
      setBusy(false);
    }
  };

  const handleAdminAttendance = async (status: 'Present' | 'Absent') => {
    if (!selectedId) return;
    setBusy(true);
    try {
      await monitoringService.adminSetAttendance(selectedId, adminDate, status, adminNote);
      toast.success(`Admin marked ${status} for ${adminDate}`);
      setAdminNote('');
      await Promise.all([fetchSummary(), loadEmployeeDetails(selectedId)]);
    } catch (err: any) {
      toast.error(err?.message || 'Admin attendance override failed');
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="p-6 text-sm text-slate-500 flex items-center gap-2">
        <RefreshCw className="h-4 w-4 animate-spin text-orange-500" /> Loading employee monitoring...
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 bg-white border border-slate-200 rounded-2xl p-5 shadow-xs">
        <div>
          <h1 className="text-xl font-bold text-slate-900 flex items-center gap-2">
            <MapPin className="h-5 w-5 text-orange-500" />
            Employee Geofence &amp; Attendance Monitoring
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Rules: 5+ min outside = Warning, 2 warnings then ABSENT. Weak GPS (&gt;50 m), breaks &amp; approved exceptions are excluded.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="px-2.5 py-1 rounded-lg text-xs font-semibold bg-slate-100 text-slate-700 border border-slate-200">
            Mode: {summary?.mode || 'SIMPLE_RULES'}
          </span>
          <span
            className={`px-2.5 py-1 rounded-lg text-xs font-semibold border ${
              summary?.service_reachable
                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                : 'bg-amber-50 text-amber-700 border-amber-200'
            }`}
          >
            {summary?.service_reachable ? 'ML Service Online (:8000)' : 'Local Fallback Active'}
          </span>
          <button
            onClick={() => fetchSummary()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-orange-500 text-white hover:bg-orange-600 transition cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        {[
          { label: 'Total Staff', val: summary?.total ?? 0, icon: UserCheck, cls: 'text-slate-700' },
          { label: 'Inside Zone', val: summary?.inside ?? 0, icon: CheckCircle2, cls: 'text-emerald-600' },
          { label: 'Outside Zone', val: summary?.outside ?? 0, icon: MapPin, cls: 'text-amber-600' },
          { label: 'Warning 1', val: summary?.warning1 ?? 0, icon: ShieldAlert, cls: 'text-amber-600' },
          { label: 'Warning 2', val: summary?.warning2 ?? 0, icon: ShieldAlert, cls: 'text-orange-600' },
          { label: 'Absent', val: summary?.absent ?? 0, icon: XCircle, cls: 'text-rose-600' },
        ].map((k) => (
          <div key={k.label} className="bg-white border border-slate-200 rounded-2xl p-4 shadow-xs">
            <div className="flex items-center justify-between text-xs text-slate-500">
              <span>{k.label}</span>
              <k.icon className={`h-4 w-4 ${k.cls}`} />
            </div>
            <div className={`text-2xl font-bold mt-1 ${k.cls}`}>{k.val}</div>
          </div>
        ))}
      </div>

      {/* Main Grid: Employee Status Table + Detail/Controls */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Employee Status Table */}
        <div className="lg:col-span-2 bg-white border border-slate-200 rounded-2xl shadow-xs overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
            <h2 className="text-sm font-bold text-slate-900">Live Employee Status</h2>
            <span className="text-xs text-slate-500">Click an employee to view warnings &amp; attendance</span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-3">Employee</th>
                  <th className="px-4 py-3">Pump</th>
                  <th className="px-4 py-3">Location</th>
                  <th className="px-4 py-3">Outside</th>
                  <th className="px-4 py-3">Warnings</th>
                  <th className="px-4 py-3">Attendance</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {!summary?.employees.length ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                      No employees registered on your pump(s) yet.
                    </td>
                  </tr>
                ) : (
                  summary.employees.map((emp) => {
                    const active = emp.attendant_id === selectedId;
                    return (
                      <tr
                        key={emp.attendant_id}
                        onClick={() => setSelectedId(emp.attendant_id)}
                        className={`cursor-pointer transition ${
                          active ? 'bg-orange-50/70' : 'hover:bg-slate-50'
                        }`}
                      >
                        <td className="px-4 py-3">
                          <div className="font-bold text-slate-900">{emp.name}</div>
                          <div className="text-[11px] font-mono text-orange-600">{emp.employee_id}</div>
                        </td>
                        <td className="px-4 py-3 text-slate-600">
                          <div>{emp.pump_name}</div>
                          <div className="text-[10px] text-slate-400">Radius {emp.radius}m</div>
                        </td>
                        <td className="px-4 py-3">
                          <span className={`inline-flex px-2 py-0.5 rounded-md border font-semibold ${COLOR_BADGE[emp.color]}`}>
                            {emp.inside === null ? 'No ping' : emp.inside ? 'Inside' : 'Outside'}
                          </span>
                          {emp.distance !== null && (
                            <div className="text-[10px] text-slate-500 mt-0.5">{emp.distance} m</div>
                          )}
                        </td>
                        <td className="px-4 py-3 text-slate-700">
                          {emp.minutes !== null ? `${emp.minutes} min` : '—'}
                        </td>
                        <td className="px-4 py-3 font-bold text-slate-800">{emp.warnings} / 2</td>
                        <td className="px-4 py-3">
                          <span
                            className={`px-2 py-0.5 rounded-md text-[11px] font-semibold ${
                              emp.attendance === 'ABSENT'
                                ? 'bg-rose-50 text-rose-700'
                                : emp.attendance
                                ? 'bg-emerald-50 text-emerald-700'
                                : 'bg-slate-100 text-slate-500'
                            }`}
                          >
                            {emp.attendance ? ATT_LABEL[emp.attendance] || emp.attendance : 'Pending'}
                          </span>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Right Controls: Location Check, Break, Admin Override */}
        <div className="space-y-4">
          <form onSubmit={handleSendLocation} className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-3">
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <Send className="h-4 w-4 text-orange-500" />
              Location Check {selectedEmployee ? `(${selectedEmployee.employee_id})` : ''}
            </h3>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <label className="space-y-1">
                <span className="text-slate-500">Distance (m)</span>
                <input
                  type="number"
                  min={0}
                  value={distanceM}
                  onChange={(e) => setDistanceM(Number(e.target.value))}
                  className="w-full px-3 py-1.5 border border-slate-200 rounded-xl"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-500">GPS Accuracy (m)</span>
                <input
                  type="number"
                  min={0}
                  value={gpsAcc}
                  onChange={(e) => setGpsAcc(Number(e.target.value))}
                  className="w-full px-3 py-1.5 border border-slate-200 rounded-xl"
                />
              </label>
            </div>
            <label className="block space-y-1 text-xs">
              <span className="text-slate-500">Timestamp</span>
              <input
                type="datetime-local"
                value={checkTime}
                onChange={(e) => setCheckTime(e.target.value)}
                className="w-full px-3 py-1.5 border border-slate-200 rounded-xl"
              />
            </label>
            <button
              type="submit"
              disabled={busy || !selectedId}
              className="w-full py-2 rounded-xl text-xs font-bold bg-orange-500 text-white hover:bg-orange-600 disabled:opacity-50 cursor-pointer"
            >
              Send Location Reading
            </button>
          </form>

          {/* Authorised Break */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-3">
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <Coffee className="h-4 w-4 text-orange-500" />
              Authorised Break
            </h3>
            <div className="flex items-center gap-2">
              <input
                type="number"
                min={1}
                max={240}
                value={breakMinutes}
                onChange={(e) => setBreakMinutes(Number(e.target.value))}
                className="w-24 px-3 py-1.5 border border-slate-200 rounded-xl text-xs"
              />
              <span className="text-xs text-slate-500">minutes</span>
              <button
                type="button"
                disabled={busy || !selectedId}
                onClick={handleBreak}
                className="ml-auto px-3 py-1.5 rounded-xl text-xs font-semibold bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
              >
                Grant Break
              </button>
            </div>
          </div>

          {/* Admin Attendance Controls */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-3">
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-orange-500" />
              Admin Attendance Override
            </h3>
            {isAdmin ? (
              <>
                <input
                  type="date"
                  value={adminDate}
                  onChange={(e) => setAdminDate(e.target.value)}
                  className="w-full px-3 py-1.5 border border-slate-200 rounded-xl text-xs"
                />
                <input
                  type="text"
                  placeholder="Audit note (optional)"
                  value={adminNote}
                  onChange={(e) => setAdminNote(e.target.value)}
                  className="w-full px-3 py-1.5 border border-slate-200 rounded-xl text-xs"
                />
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    disabled={busy || !selectedId}
                    onClick={() => handleAdminAttendance('Present')}
                    className="py-2 rounded-xl text-xs font-bold bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                  >
                    Mark Present
                  </button>
                  <button
                    type="button"
                    disabled={busy || !selectedId}
                    onClick={() => handleAdminAttendance('Absent')}
                    className="py-2 rounded-xl text-xs font-bold bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50 cursor-pointer"
                  >
                    Mark Absent
                  </button>
                </div>
              </>
            ) : (
              <p className="text-xs text-slate-500">
                Admin role required to override attendance for arbitrary dates.
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Review Queue */}
      <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-3">
        <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
          <Clock className="h-4 w-4 text-orange-500" />
          Manager Review Queue ({summary?.pending_reviews.length ?? 0})
        </h2>
        {!summary?.pending_reviews.length ? (
          <p className="text-xs text-slate-400">No pending warnings or absences awaiting review.</p>
        ) : (
          <div className="space-y-2">
            {summary.pending_reviews.map((item) => (
              <div
                key={item.incident_id}
                className="flex flex-wrap items-center justify-between gap-3 p-3 rounded-xl border border-slate-200 bg-slate-50/50 text-xs"
              >
                <div>
                  <div className="font-bold text-slate-900">
                    {item.employee_name} ({item.employee_code}) • {item.incident_id}
                  </div>
                  <div className="text-slate-500">
                    Outcome: <span className="font-semibold uppercase">{item.outcome}</span> • Started {item.started}
                  </div>
                  {item.explanation && (
                    <div className="text-slate-700 mt-1">Explanation: &ldquo;{item.explanation}&rdquo;</div>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    placeholder="Review note..."
                    value={reviewNotes[item.incident_id] || ''}
                    onChange={(e) =>
                      setReviewNotes((prev) => ({ ...prev, [item.incident_id]: e.target.value }))
                    }
                    className="px-2.5 py-1.5 border border-slate-200 rounded-xl bg-white"
                  />
                  <button
                    disabled={busy}
                    onClick={() => handleReview(item.attendant_id, item.incident_id, 'approve_exception')}
                    className="px-3 py-1.5 rounded-xl font-semibold bg-emerald-600 text-white hover:bg-emerald-700 cursor-pointer"
                  >
                    Approve Exception
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => handleReview(item.attendant_id, item.incident_id, 'uphold')}
                    className="px-3 py-1.5 rounded-xl font-semibold bg-slate-700 text-white hover:bg-slate-800 cursor-pointer"
                  >
                    Uphold
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Selected Employee Warnings + Attendance Audit Trail */}
      {selectedEmployee && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-orange-500" />
              Warnings &amp; Incidents — {selectedEmployee.name}
            </h2>
            {!warnings.length && !incidents.length ? (
              <p className="text-xs text-slate-400">No warnings or incidents recorded.</p>
            ) : (
              <div className="space-y-2 text-xs">
                {warnings.map((w) => (
                  <div key={w.warning_id} className="p-2.5 rounded-xl border border-slate-200 flex items-center justify-between">
                    <div>
                      <span className="font-bold">Warning {w.level}</span> ({w.incident_id}) • {w.timestamp}
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-md font-semibold ${
                        w.status === 'active'
                          ? 'bg-amber-50 text-amber-700'
                          : 'bg-slate-100 text-slate-500 line-through'
                      }`}
                    >
                      {w.status}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <History className="h-4 w-4 text-orange-500" />
              Attendance Audit Trail — {selectedEmployee.name}
            </h2>
            {!attendanceRecords.length ? (
              <p className="text-xs text-slate-400">No attendance history yet.</p>
            ) : (
              <div className="space-y-2 text-xs max-h-64 overflow-y-auto">
                {attendanceRecords.map((r) => (
                  <div
                    key={r.id}
                    className={`p-2.5 rounded-xl border flex items-center justify-between ${
                      r.superseded ? 'border-slate-100 bg-slate-50 text-slate-400' : 'border-slate-200'
                    }`}
                  >
                    <div>
                      <div className="font-semibold">
                        {r.date} — {r.status ? ATT_LABEL[r.status] || r.status : r.raw_status}
                        {r.superseded && ' (Superseded)'}
                      </div>
                      <div className="text-[11px]">
                        {r.source || 'manual'} {r.updated_by ? `by ${r.updated_by}` : ''} {r.note ? `• ${r.note}` : ''}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
