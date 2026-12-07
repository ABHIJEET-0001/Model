'use client';

import { FormEvent, useState } from 'react';
import { Download, Plus, RefreshCw } from 'lucide-react';
import { toast } from '@/components/feedback/Toast';
import { InvestorReportCategory, useInvestorStore } from '@/stores/investor.store';

const categoryLabels: Record<InvestorReportCategory, string> = {
  portfolio: 'Portfolio stations',
  revenue: 'Recorded revenue',
};

export default function ReportsPage() {
  const {
    data,
    reports,
    isLoading,
    isGenerating,
    error,
    initializeInvestorStore,
    createReport,
    downloadReport,
  } = useInvestorStore();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [reportName, setReportName] = useState('');
  const [category, setCategory] = useState<InvestorReportCategory>('portfolio');

  const submitReport = async (event: FormEvent) => {
    event.preventDefault();
    try {
      const report = await createReport(category, reportName);
      setIsModalOpen(false);
      setReportName('');
      toast.success(`Saved ${report.name} to your report archive.`);
    } catch (requestError) {
      toast.error(requestError instanceof Error ? requestError.message : 'Could not generate the report.');
    }
  };

  const handleDownload = async (reportId: string) => {
    try {
      await downloadReport(reportId);
    } catch (requestError) {
      toast.error(requestError instanceof Error ? requestError.message : 'Could not download this report.');
    }
  };

  if (isLoading || (!data && !error)) return <p className="p-8 text-sm text-slate-500">Loading investor reports…</p>;

  return (
    <div className="space-y-6 text-slate-800">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 pb-5">
        <div>
          <h1 className="text-2xl font-extrabold">Investor reports</h1>
          <p className="mt-1 text-sm text-slate-500">Reports are generated from stations assigned to your account and saved on the backend.</p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => void initializeInvestorStore()}
            disabled={isLoading}
            aria-label="Refresh reports"
            className="rounded-xl border border-slate-200 p-2 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} />
          </button>
          <button
            onClick={() => setIsModalOpen(true)}
            disabled={!data?.portfolio.configured}
            className="inline-flex items-center gap-2 rounded-xl bg-orange-500 px-4 py-2.5 text-xs font-bold text-white disabled:opacity-50"
          >
            <Plus className="h-4 w-4" /> Generate report
          </button>
        </div>
      </header>

      <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 text-xs text-sky-900">
        Exports contain assigned station names, status, recorded sales, and volume. They do not claim to be tax filings, audited financial statements, or investment valuations.
      </div>

      {error && <p className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">{error}</p>}
      {!data?.portfolio.configured && (
        <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          No portfolio is assigned. An administrator must assign stations before reports can be generated.
        </p>
      )}

      <section className="overflow-x-auto rounded-2xl border border-slate-200 bg-white p-5">
        {reports.length ? (
          <table className="w-full min-w-[600px] text-left text-sm">
            <thead className="border-b text-xs text-slate-500">
              <tr>
                <th className="py-3 pr-4">Report</th>
                <th className="py-3 pr-4">Type</th>
                <th className="py-3 pr-4">Created</th>
                <th className="py-3 pr-4 text-right">Size</th>
                <th className="py-3 text-right">Download</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {reports.map((report) => (
                <tr key={report.id}>
                  <td className="py-3 pr-4 font-bold">{report.name}</td>
                  <td className="py-3 pr-4">{categoryLabels[report.category]}</td>
                  <td className="py-3 pr-4 text-slate-500">{new Date(report.created_date).toLocaleString()}</td>
                  <td className="py-3 pr-4 text-right text-slate-500">
                    {report.file_size_bytes < 1024
                      ? `${report.file_size_bytes} B`
                      : `${(report.file_size_bytes / 1024).toFixed(1)} KB`}
                  </td>
                  <td className="py-3 text-right">
                    <button
                      onClick={() => void handleDownload(report.id)}
                      aria-label={`Download ${report.name}`}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-50"
                    >
                      <Download className="h-3.5 w-3.5" /> CSV
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="py-8 text-center text-sm text-slate-500">No saved reports for this investor account.</p>
        )}
      </section>

      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <form onSubmit={submitReport} className="w-full max-w-md space-y-4 rounded-2xl bg-white p-6 shadow-xl">
            <div>
              <h2 className="text-lg font-extrabold">Generate a scoped CSV report</h2>
              <p className="mt-1 text-xs text-slate-500">The server stores the report and enforces investor ownership on download.</p>
            </div>
            <label className="block text-xs font-bold text-slate-600">
              Report name
              <input
                value={reportName}
                onChange={(event) => setReportName(event.target.value)}
                maxLength={120}
                required
                className="mt-1.5 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm"
              />
            </label>
            <label className="block text-xs font-bold text-slate-600">
              Report type
              <select
                value={category}
                onChange={(event) => setCategory(event.target.value as InvestorReportCategory)}
                className="mt-1.5 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm"
              >
                <option value="portfolio">Portfolio stations</option>
                <option value="revenue">Recorded revenue</option>
              </select>
            </label>
            <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
              <button type="button" onClick={() => setIsModalOpen(false)} disabled={isGenerating} className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold disabled:opacity-50">
                Cancel
              </button>
              <button type="submit" disabled={isGenerating} className="rounded-xl bg-orange-500 px-4 py-2 text-xs font-bold text-white disabled:opacity-50">
                {isGenerating ? 'Generating…' : 'Generate'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
