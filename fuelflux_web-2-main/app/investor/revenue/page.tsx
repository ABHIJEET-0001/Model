'use client';

import { Download } from 'lucide-react';
import { toast } from '@/components/feedback/Toast';
import { useInvestorStore } from '@/stores/investor.store';

const currency = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
});

export default function RevenueAnalytics() {
  const { data, isLoading, error, createReport, downloadReport, isGenerating } = useInvestorStore();

  const exportRevenue = async () => {
    try {
      const report = await createReport('revenue', `Revenue report ${new Date().toISOString().slice(0, 10)}`);
      await downloadReport(report.id);
      toast.success('Scoped revenue CSV generated and downloaded.');
    } catch (requestError) {
      toast.error(requestError instanceof Error ? requestError.message : 'Could not export revenue records.');
    }
  };

  if (isLoading || (!data && !error)) return <p className="p-8 text-sm text-slate-500">Loading revenue records…</p>;
  if (error || !data) return <p className="rounded-xl bg-rose-50 p-4 text-sm text-rose-800">{error || 'Revenue data is unavailable.'}</p>;

  const totalRevenue = data.revenue_history.reduce((total, item) => total + item.revenue, 0);
  const totalVolume = data.revenue_history.reduce((total, item) => total + item.fuel_sold_liters, 0);

  return (
    <div className="space-y-6 text-slate-800">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 pb-5">
        <div>
          <h1 className="text-2xl font-extrabold">Revenue analytics</h1>
          <p className="mt-1 text-sm text-slate-500">Recorded sales for {data.portfolio.name}; most recent six calendar months.</p>
        </div>
        <button
          onClick={() => void exportRevenue()}
          disabled={isGenerating || !data.portfolio.configured}
          className="inline-flex items-center gap-2 rounded-xl bg-orange-500 px-4 py-2.5 text-xs font-bold text-white disabled:opacity-50"
        >
          <Download className="h-4 w-4" /> {isGenerating ? 'Preparing…' : 'Download CSV'}
        </button>
      </header>

      <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 text-xs text-sky-900">
        These totals are recorded sales, not accounting profit or tax calculations. Operating costs and verified GST ledgers are not included.
      </div>

      <section className="grid gap-4 sm:grid-cols-3">
        <article className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-bold text-slate-500">Recorded sales · last 30 days</p>
          <p className="mt-3 text-xl font-extrabold">{currency.format(data.summary.revenue_last_30_days)}</p>
        </article>
        <article className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-bold text-slate-500">Recorded sales · six months</p>
          <p className="mt-3 text-xl font-extrabold">{currency.format(totalRevenue)}</p>
        </article>
        <article className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-bold text-slate-500">Fuel sold · six months</p>
          <p className="mt-3 text-xl font-extrabold">{totalVolume.toLocaleString()} L</p>
        </article>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="font-bold">Monthly recorded sales</h2>
        {data.revenue_history.length ? (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b text-xs text-slate-500">
                <tr>
                  <th className="py-3 pr-4">Month</th>
                  <th className="py-3 pr-4 text-right">Recorded sales</th>
                  <th className="py-3 text-right">Fuel sold</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.revenue_history.map((item) => (
                  <tr key={item.month_key}>
                    <td className="py-3 pr-4 font-semibold">{item.month}</td>
                    <td className="py-3 pr-4 text-right">{currency.format(item.revenue)}</td>
                    <td className="py-3 text-right">{item.fuel_sold_liters.toLocaleString()} L</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="py-8 text-center text-sm text-slate-500">No recorded revenue is available for this portfolio.</p>
        )}
      </section>
    </div>
  );
}
