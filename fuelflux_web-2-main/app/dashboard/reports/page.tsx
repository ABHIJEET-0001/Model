'use client';

import React, { useState, useEffect, useCallback } from 'react';
import Link from 'next/link';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Download,
  FileSpreadsheet,
  FileText,
  Calendar,
  Clock,
  Sparkles,
  Database,
  AlertCircle,
  Trash2,
  Plus,
  RefreshCw,
  BarChart2,
  PieChart as PieChartIcon,
  ShieldCheck,
  TrendingUp,
} from 'lucide-react';
import { usePumpStore } from '@/stores/pumps.store';
import { toast } from '@/components/feedback/Toast';
import { Button } from '@/components/ui/Button';
import { AnimatedCounter } from '@/components/ui/AnimatedCounter';
import { getReportsSummary, exportReport, ReportsSummary } from '@/services/reports.service';
import { HYDROTESTING_LAUNCHED } from '@/lib/featureAvailability';

import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  PieChart,
  Pie,
  Cell,
} from 'recharts';

interface ExportItem {
  id: string;
  filename: string;
  type: string;
  reportTypeKey: string;
  dateRange: string;
  fromDate?: string;
  toDate?: string;
  format: 'xlsx' | 'csv' | 'pdf';
  size: string;
  createdAt: string;
}

const PAYMENT_COLORS: Record<string, string> = {
  cash: '#10B981',
  pos: '#3B82F6',
  upi: '#8B5CF6',
  credit: '#F59E0B',
  upi_gateway: '#EC4899',
  wallet: '#0EA5E9',
};

const TYPE_LABELS: Record<string, string> = {
  sales: 'Forecourt Sales Journal',
  inventory: 'Fuel Inventory Log',
  employees: 'Attendant Attendance & Payroll',
  compliance: 'Statutory Compliance Documents',
  hydrotesting: 'Hydrotesting & Safety — Coming Soon',
  udhaar: 'Corporate Credit (Udhaar) Ledger',
};

export default function ReportsPage() {
  const { pumps, selectedPump } = usePumpStore();
  const activePump = selectedPump || pumps?.[0] || null;
  const currentPumpId = activePump?.id || '';

  const [reportType, setReportType] = useState('sales');
  const [dateRange, setDateRange] = useState('7days');
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState('');
  const [fileFormat, setFileFormat] = useState<'xlsx' | 'csv' | 'pdf'>('csv');

  const [isCompiling, setIsCompiling] = useState(false);
  const [activeTab, setActiveTab] = useState<'overview' | 'vault'>('overview');

  const [summaryData, setSummaryData] = useState<ReportsSummary | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [exportsList, setExportsList] = useState<ExportItem[]>([]);
  const [reDownloadingId, setReDownloadingId] = useState<string | null>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  const fetchSummary = useCallback(async () => {
    if (!currentPumpId) {
      setSummaryData(null);
      return;
    }
    setSummaryLoading(true);
    try {
      const data = await getReportsSummary(
        currentPumpId,
        dateRange,
        dateRange === 'custom' ? fromDate : undefined,
        dateRange === 'custom' ? toDate : undefined
      );
      setSummaryData(data);
    } catch (err) {
      console.error('Failed to load reports summary:', err);
      toast.error('Unable to fetch reports dashboard summary.');
    } finally {
      setSummaryLoading(false);
    }
  }, [currentPumpId, dateRange, fromDate, toDate]);

  useEffect(() => {
    fetchSummary();
  }, [fetchSummary]);

  const triggerBlobDownload = (blob: Blob, filename: string, fmt: string) => {
    const mime =
      fmt === 'pdf'
        ? 'application/pdf'
        : fmt === 'xlsx'
          ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
          : 'text/csv;charset=utf-8';
    const url = URL.createObjectURL(new Blob([blob], { type: mime }));
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const handleGenerateReport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentPumpId) {
      toast.error('Please select or create a fuel station first.');
      return;
    }

    if (dateRange === 'custom' && (!fromDate || !toDate)) {
      toast.error('Please specify both starting and ending date.');
      return;
    }

    setIsCompiling(true);
    try {
      const blob = await exportReport({
        pump_id: currentPumpId,
        report_type: reportType,
        date_range: dateRange,
        from_date: dateRange === 'custom' ? fromDate : undefined,
        to_date: dateRange === 'custom' ? toDate : undefined,
        format: fileFormat,
      });

      const filename = `${(activePump?.name || 'station')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')}_${reportType}_${dateRange}.${fileFormat}`;

      triggerBlobDownload(blob, filename, fileFormat);

      const newExport: ExportItem = {
        id: `RPT-${Date.now().toString().slice(-6)}`,
        filename,
        type: TYPE_LABELS[reportType] || 'Station Report',
        reportTypeKey: reportType,
        dateRange,
        fromDate: dateRange === 'custom' ? fromDate : undefined,
        toDate: dateRange === 'custom' ? toDate : undefined,
        format: fileFormat,
        size: `${Math.max(0.1, blob.size / 1024).toFixed(1)} KB`,
        createdAt: new Date().toLocaleString('en-IN'),
      };

      setExportsList((prev) => [newExport, ...prev]);
      toast.success(`Exported ${filename}`);
    } catch (err: any) {
      console.error(err);
      toast.error(err?.response?.data?.detail || 'Failed to generate report.');
    } finally {
      setIsCompiling(false);
    }
  };

  const handleReDownloadExport = async (item: ExportItem) => {
    if (!currentPumpId) return;
    setReDownloadingId(item.id);
    try {
      const blob = await exportReport({
        pump_id: currentPumpId,
        report_type: item.reportTypeKey,
        date_range: item.dateRange,
        from_date: item.fromDate,
        to_date: item.toDate,
        format: item.format,
      });
      triggerBlobDownload(blob, item.filename, item.format);
      toast.success(`Downloaded ${item.filename}`);
    } catch {
      toast.error('Failed to re-export report.');
    } finally {
      setReDownloadingId(null);
    }
  };

  const handleDeleteReport = (id: string) => {
    setExportsList((prev) => prev.filter((item) => item.id !== id));
    toast.success('Removed report entry from session vault.');
  };

  const paymentModesData =
    summaryData?.payment_modes.map((mode) => ({
      name: mode.payment_mode.toUpperCase(),
      value: mode.total_amount,
      color: PAYMENT_COLORS[mode.payment_mode.toLowerCase()] || '#64748B',
    })) || [];

  const hydro = summaryData?.hydrotesting_summary;

  return (
    <div className="flex flex-col gap-6 w-full font-plus-jakarta text-slate-800 text-left">
      {/* 1. HEADER BAR */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center bg-white border border-slate-100 rounded-2xl p-6 shadow-xs gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-orange-100 border border-orange-200 text-primary">
            <Database className="h-5.5 w-5.5" />
          </div>
          <div className="flex flex-col">
            <h1 className="text-lg font-extrabold text-text-primary tracking-tight">
              Centralized Report Hub
            </h1>
            <p className="text-xs text-text-secondary">
              Export sales journals, tank inventory logs, attendance &amp; payroll, Udhaar ledgers, and statutory compliance documents. Hydrotesting &amp; Safety — Coming Soon.
            </p>
          </div>
        </div>

        <div className="flex bg-slate-50 p-1 rounded-xl border border-slate-100">
          <button
            onClick={() => setActiveTab('overview')}
            className={`px-4 py-2 text-xs font-bold rounded-lg transition-colors flex items-center gap-1.5 cursor-pointer outline-none ${
              activeTab === 'overview'
                ? 'bg-white text-primary shadow-xs border border-slate-200/20'
                : 'text-slate-500 hover:text-slate-800'
            }`}
          >
            <BarChart2 className="h-4 w-4" /> Operational Stats
          </button>
          <button
            onClick={() => setActiveTab('vault')}
            className={`px-4 py-2 text-xs font-bold rounded-lg transition-colors flex items-center gap-1.5 cursor-pointer outline-none ${
              activeTab === 'vault'
                ? 'bg-white text-primary shadow-xs border border-slate-200/20'
                : 'text-slate-500 hover:text-slate-800'
            }`}
          >
            <Clock className="h-4 w-4" /> Session Exports ({exportsList.length})
          </button>
        </div>
      </div>

      {!currentPumpId ? (
        <div className="bg-amber-50 border border-amber-200 rounded-3xl p-8 flex flex-col items-center justify-center text-center max-w-2xl mx-auto gap-4 mt-6">
          <AlertCircle className="h-10 w-10 text-amber-500" />
          <h3 className="text-sm font-extrabold text-slate-800">No Station Selected</h3>
          <p className="text-xs text-slate-500 leading-relaxed max-w-md">
            Select or create a fuel station in Pumps before querying telemetry or generating exports.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
          {/* 2. PARAMETERS BUILDER */}
          <div className="lg:col-span-2 bg-white border border-slate-100 rounded-3xl p-6 shadow-sm flex flex-col justify-between min-h-[460px]">
            <form onSubmit={handleGenerateReport} className="flex flex-col gap-5 text-left text-xs h-full justify-between">
              <div className="flex flex-col gap-4">
                <span className="text-[10px] font-black text-slate-400 uppercase tracking-wider flex items-center gap-1.5 pb-2 border-b border-slate-100">
                  <Sparkles className="h-3.5 w-3.5 text-primary shrink-0" />
                  Report Configurator ({activePump?.name})
                </span>

                {/* Report target */}
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="report-type" className="text-xs font-semibold text-text-primary">
                    Ledger Target
                  </label>
                  <select
                    id="report-type"
                    value={reportType}
                    onChange={(e) => setReportType(e.target.value)}
                    disabled={isCompiling}
                    className="w-full rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-bold text-text-primary outline-none cursor-pointer focus:border-primary"
                  >
                    <option value="sales">Forecourt Sales Journal (SaleLogs + Nozzle Txns)</option>
                    <option value="inventory">Underground Fuel Inventory &amp; Tank Levels</option>
                    <option value="employees">Attendant Attendance, Sales &amp; Payroll</option>
                    <option value="compliance">Statutory Compliance Documents</option>
                    {/* <option value="hydrotesting">CNG Hydrotesting &amp; Gate Verification Log</option> */}
                    <option value="hydrotesting" disabled={!HYDROTESTING_LAUNCHED}>Hydrotesting &amp; Safety — Coming Soon</option>
                    <option value="udhaar">Corporate Fleet Credit (Udhaar Ledger)</option>
                  </select>
                </div>

                {/* Date range */}
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="report-range" className="text-xs font-semibold text-text-primary">
                    Filing Time Range
                  </label>
                  <select
                    id="report-range"
                    value={dateRange}
                    onChange={(e) => setDateRange(e.target.value)}
                    disabled={isCompiling}
                    className="w-full rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-bold text-text-primary outline-none cursor-pointer focus:border-primary"
                  >
                    <option value="today">Today (IST Daily Audit)</option>
                    <option value="7days">Last 7 Days (Weekly Summary)</option>
                    <option value="30days">Last 30 Days (Monthly Ledger)</option>
                    <option value="mtd">Current Month (MTD Ledger)</option>
                    <option value="custom">Custom Date Range</option>
                  </select>
                </div>

                {/* Custom date pickers */}
                {dateRange === 'custom' && (
                  <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="grid grid-cols-2 gap-3">
                    <div className="flex flex-col gap-1">
                      <label className="text-[10px] font-bold text-slate-400">From</label>
                      <input
                        type="date"
                        value={fromDate}
                        onChange={(e) => setFromDate(e.target.value)}
                        className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-text-primary outline-none"
                      />
                    </div>
                    <div className="flex flex-col gap-1">
                      <label className="text-[10px] font-bold text-slate-400">To</label>
                      <input
                        type="date"
                        value={toDate}
                        onChange={(e) => setToDate(e.target.value)}
                        className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-text-primary outline-none"
                      />
                    </div>
                  </motion.div>
                )}

                {/* File format */}
                <div className="flex flex-col gap-1.5">
                  <label className="text-xs font-semibold text-text-primary">Output Format</label>
                  <div className="flex bg-slate-50 p-1 rounded-xl border border-slate-200/50">
                    {[
                      { id: 'csv', label: 'CSV (.csv)', icon: <Database className="h-3.5 w-3.5" /> },
                      { id: 'xlsx', label: 'Excel (.xlsx)', icon: <FileSpreadsheet className="h-3.5 w-3.5" /> },
                      { id: 'pdf', label: 'PDF (.pdf)', icon: <FileText className="h-3.5 w-3.5" /> },
                    ].map((format) => (
                      <button
                        key={format.id}
                        type="button"
                        onClick={() => setFileFormat(format.id as any)}
                        disabled={isCompiling}
                        className={`flex-1 flex items-center justify-center gap-1 py-2 text-[10px] font-bold rounded-lg transition-all cursor-pointer outline-none ${
                          fileFormat === format.id
                            ? 'bg-white text-primary shadow-xs border border-slate-200/30'
                            : 'text-slate-500 hover:text-slate-800'
                        }`}
                      >
                        {format.icon}
                        {format.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="mt-6 border-t border-slate-100 pt-4">
                <AnimatePresence mode="wait">
                  {isCompiling ? (
                    <motion.div
                      key="compiling"
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      className="bg-slate-50 border border-slate-200 rounded-xl p-4 flex items-center justify-center gap-2.5"
                    >
                      <RefreshCw className="h-4 w-4 text-primary animate-spin" />
                      <span className="text-xs font-bold text-slate-700">Compiling &amp; streaming real data...</span>
                    </motion.div>
                  ) : (
                    <Button
                      type="submit"
                      variant="primary"
                      size="lg"
                      className="w-full font-bold shadow-md shadow-primary/20 flex items-center justify-center gap-1.5"
                    >
                      <Plus className="h-4.5 w-4.5" />
                      Compile &amp; Download File
                    </Button>
                  )}
                </AnimatePresence>
              </div>
            </form>
          </div>

          {/* 3. RIGHT PANEL */}
          <div className="lg:col-span-3 flex flex-col gap-6 w-full">
            {activeTab === 'overview' ? (
              <div className="bg-white border border-slate-100 rounded-3xl p-6 shadow-sm flex flex-col gap-5 min-h-[460px] text-left">
                <div className="flex items-center justify-between pb-2 border-b border-slate-100">
                  <span className="text-[10px] font-black text-slate-400 uppercase tracking-wider flex items-center gap-1.5">
                    <BarChart2 className="h-3.5 w-3.5 text-primary shrink-0" />
                    Operational Overview
                  </span>
                  <button
                    onClick={fetchSummary}
                    className="text-[11px] font-bold text-slate-500 hover:text-primary flex items-center gap-1 cursor-pointer"
                  >
                    <RefreshCw className={`h-3 w-3 ${summaryLoading ? 'animate-spin' : ''}`} /> Refresh
                  </button>
                </div>

                {summaryLoading ? (
                  <div className="flex flex-col items-center justify-center flex-1 py-16 gap-3">
                    <RefreshCw className="h-8 w-8 text-primary animate-spin" />
                    <span className="text-xs font-bold text-slate-400">Fetching live MongoDB summary...</span>
                  </div>
                ) : !summaryData ? (
                  <div className="flex flex-col items-center justify-center flex-1 py-16 gap-3 border border-dashed border-slate-200 rounded-2xl bg-slate-50/50">
                    <Clock className="h-9 w-9 text-slate-300" />
                    <span className="text-xs font-bold text-slate-400">No operational summary available</span>
                  </div>
                ) : (
                  <div className="flex flex-col gap-5 flex-1 justify-between">
                    {/* Sales KPIs */}
                    <div className="grid grid-cols-2 gap-4">
                      <div className="bg-slate-50/60 p-4 border border-slate-100 rounded-2xl flex flex-col gap-1">
                        <span className="text-[9px] font-bold text-slate-400 uppercase">Gross Revenue</span>
                        <span className="text-base font-extrabold text-text-primary font-mono leading-none">
                          <AnimatedCounter value={summaryData.total_sales} prefix="₹" decimals={0} />
                        </span>
                      </div>
                      <div className="bg-slate-50/60 p-4 border border-slate-100 rounded-2xl flex flex-col gap-1">
                        <span className="text-[9px] font-bold text-slate-400 uppercase">Fuel Volume Sold</span>
                        <span className="text-base font-extrabold text-text-primary font-mono leading-none">
                          <AnimatedCounter value={summaryData.total_volume} suffix=" L" decimals={1} />
                        </span>
                      </div>
                    </div>

                    {/* Hydrotesting Compliance Live Snapshot */}
                    {HYDROTESTING_LAUNCHED && hydro && (
                      <div className="rounded-2xl border border-orange-100 bg-orange-50/30 p-4 flex flex-col gap-3">
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] font-extrabold text-slate-700 uppercase flex items-center gap-1.5">
                            <ShieldCheck className="h-3.5 w-3.5 text-orange-600" />
                            CNG Hydrotesting Compliance ({hydro.total_vehicles} Vehicles / {hydro.total_cylinders} Cylinders)
                          </span>
                          <Link
                            href="/dashboard/hydrotesting"
                            className="text-[10px] font-bold text-orange-600 hover:underline"
                          >
                            Open Hydrotesting →
                          </Link>
                        </div>
                        <div className="grid grid-cols-4 gap-2 text-center">
                          <div className="bg-white rounded-xl p-2 border border-slate-100">
                            <p className="text-[9px] font-bold text-slate-400 uppercase">Compliant</p>
                            <p className="text-sm font-black text-emerald-600">{hydro.compliant_cylinders}</p>
                          </div>
                          <div className="bg-white rounded-xl p-2 border border-slate-100">
                            <p className="text-[9px] font-bold text-slate-400 uppercase">Due Soon</p>
                            <p className="text-sm font-black text-amber-600">{hydro.due_soon_cylinders}</p>
                          </div>
                          <div className="bg-white rounded-xl p-2 border border-slate-100">
                            <p className="text-[9px] font-bold text-slate-400 uppercase">Expired/Fail</p>
                            <p className="text-sm font-black text-rose-600">{hydro.expired_or_failed}</p>
                          </div>
                          <div className="bg-white rounded-xl p-2 border border-slate-100">
                            <p className="text-[9px] font-bold text-slate-400 uppercase">Gate Blocks</p>
                            <p className="text-sm font-black text-slate-800">{hydro.blocked_verifications}</p>
                          </div>
                        </div>
                      </div>
                    )}

                    {!HYDROTESTING_LAUNCHED && (
                      <Link href="/dashboard/hydrotesting" className="rounded-2xl border border-amber-100 bg-amber-50 p-4 text-xs font-bold text-amber-800 hover:bg-amber-100">
                        Hydrotesting &amp; Safety — Coming Soon →
                      </Link>
                    )}

                    {/* Sales Trend Recharts */}
                    <div className="flex flex-col gap-2">
                      <span className="text-[10px] font-bold text-slate-400 uppercase flex items-center gap-1.5">
                        <TrendingUp className="h-3.5 w-3.5 text-primary" />
                        Sales Trend ({dateRange})
                      </span>
                      <div className="h-32 w-full">
                        {mounted && (
                          <ResponsiveContainer width="100%" height="100%">
                            <AreaChart data={summaryData.sales_trend} margin={{ top: 5, right: 5, left: -25, bottom: 5 }}>
                              <defs>
                                <linearGradient id="colorRevenue" x1="0" y1="0" x2="0" y2="1">
                                  <stop offset="5%" stopColor="#f97316" stopOpacity={0.2} />
                                  <stop offset="95%" stopColor="#f97316" stopOpacity={0} />
                                </linearGradient>
                              </defs>
                              <XAxis
                                dataKey="date"
                                tickFormatter={(str) =>
                                  new Date(str).toLocaleDateString('en-US', { day: '2-digit', month: 'short' })
                                }
                                tick={{ fontSize: 9, fontWeight: 600, fill: '#94a3b8' }}
                                axisLine={false}
                                tickLine={false}
                              />
                              <YAxis tick={{ fontSize: 9, fontWeight: 600, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                              <Tooltip
                                contentStyle={{
                                  background: '#ffffff',
                                  borderRadius: '12px',
                                  border: '1px solid #f1f5f9',
                                  fontSize: '10px',
                                  fontWeight: 'bold',
                                }}
                              />
                              <Area type="monotone" dataKey="revenue" stroke="#f97316" strokeWidth={2} fillOpacity={1} fill="url(#colorRevenue)" />
                            </AreaChart>
                          </ResponsiveContainer>
                        )}
                      </div>
                    </div>

                    {/* Payment Split & Inventory */}
                    <div className="grid grid-cols-2 gap-4 border-t border-slate-100 pt-4 items-start">
                      <div className="flex flex-col gap-2">
                        <span className="text-[9px] font-bold text-slate-400 uppercase flex items-center gap-1">
                          <PieChartIcon className="h-3 w-3 text-primary" />
                          Payment Split
                        </span>
                        <div className="h-20 w-full relative">
                          {mounted && paymentModesData.length > 0 ? (
                            <ResponsiveContainer width="100%" height="100%">
                              <PieChart>
                                <Pie
                                  data={paymentModesData}
                                  cx="50%"
                                  cy="50%"
                                  innerRadius={15}
                                  outerRadius={28}
                                  paddingAngle={3}
                                  dataKey="value"
                                >
                                  {paymentModesData.map((entry, index) => (
                                    <Cell key={`cell-${index}`} fill={entry.color} />
                                  ))}
                                </Pie>
                                <Tooltip />
                              </PieChart>
                            </ResponsiveContainer>
                          ) : (
                            <span className="text-[10px] text-slate-400">No sales in selected range.</span>
                          )}
                        </div>
                      </div>

                      <div className="flex flex-col gap-2">
                        <span className="text-[9px] font-bold text-slate-400 uppercase">Tank Levels</span>
                        <div className="flex flex-col gap-1.5">
                          {summaryData.inventory_status.length === 0 ? (
                            <span className="text-[10px] text-slate-400">No tanks registered.</span>
                          ) : (
                            summaryData.inventory_status.map((tank, i) => (
                              <div key={i} className="flex flex-col gap-1 w-full">
                                <div className="flex justify-between items-center text-[8px] font-extrabold text-slate-600">
                                  <span>{tank.tank_number} ({tank.fuel_type})</span>
                                  <span>{tank.percentage}%</span>
                                </div>
                                <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                                  <div
                                    className={`h-full rounded-full transition-all duration-500 ${
                                      tank.percentage < 25 ? 'bg-rose-500' : tank.percentage < 55 ? 'bg-amber-500' : 'bg-emerald-500'
                                    }`}
                                    style={{ width: `${tank.percentage}%` }}
                                  />
                                </div>
                              </div>
                            ))
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="bg-white border border-slate-100 rounded-3xl p-6 shadow-sm flex flex-col gap-5 min-h-[460px]">
                <span className="text-[10px] font-black text-slate-400 uppercase tracking-wider flex items-center gap-1.5 pb-2 border-b border-slate-100">
                  <Calendar className="h-3.5 w-3.5 text-primary shrink-0" />
                  Compiled Reports History ({exportsList.length} files)
                </span>

                {exportsList.length === 0 ? (
                  <div className="flex flex-col items-center justify-center text-center py-20 gap-3 border border-dashed border-slate-200 rounded-2xl bg-slate-50/50 flex-1">
                    <Clock className="h-9 w-9 text-slate-300" />
                    <span className="text-xs font-bold text-slate-400">No reports generated in this session yet</span>
                    <span className="text-[10px] text-slate-400 max-w-xs">
                      Select an available module and click Compile &amp; Download File. Hydrotesting &amp; Safety — Coming Soon.
                    </span>
                  </div>
                ) : (
                  <div className="flex flex-col gap-3 max-h-[380px] overflow-y-auto pr-1 flex-1">
                    {exportsList.map((item) => (
                      <div
                        key={item.id}
                        className="flex justify-between items-center bg-slate-50/40 border border-slate-100 hover:bg-slate-50 rounded-2xl p-4 transition-colors text-xs gap-3"
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <div
                            className={`h-9 w-9 rounded-xl flex items-center justify-center shrink-0 border ${
                              item.format === 'xlsx'
                                ? 'bg-emerald-50 border-emerald-100 text-emerald-600'
                                : item.format === 'pdf'
                                  ? 'bg-rose-50 border-rose-100 text-rose-500'
                                  : 'bg-blue-50 border-blue-100 text-blue-500'
                            }`}
                          >
                            {item.format === 'pdf' ? <FileText className="h-4.5 w-4.5" /> : <FileSpreadsheet className="h-4.5 w-4.5" />}
                          </div>

                          <div className="flex flex-col gap-0.5 text-left min-w-0">
                            <span className="font-bold text-slate-700 truncate">{item.filename}</span>
                            <span className="text-[9px] font-semibold text-slate-400">
                              {item.type} · {item.size} · <span className="font-mono">{item.createdAt}</span>
                            </span>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <button
                            onClick={() => handleReDownloadExport(item)}
                            disabled={reDownloadingId === item.id}
                            title="Download live export again"
                            className="h-8 w-8 rounded-lg bg-white hover:bg-slate-100 border border-slate-200 flex items-center justify-center text-primary shadow-xs transition-colors cursor-pointer outline-none disabled:opacity-50"
                          >
                            <Download className="h-4 w-4" />
                          </button>

                          <button
                            onClick={() => handleDeleteReport(item.id)}
                            title="Remove from list"
                            className="h-8 w-8 rounded-lg bg-white hover:bg-red-50 border border-slate-200 hover:border-red-200 flex items-center justify-center text-slate-400 hover:text-red-500 shadow-xs transition-colors cursor-pointer outline-none"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
