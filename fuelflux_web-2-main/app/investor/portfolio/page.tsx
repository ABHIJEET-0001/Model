'use client';

import Link from 'next/link';
import { useInvestorStore } from '@/stores/investor.store';

const currency = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
});

export default function PortfolioPage() {
  const { data, isLoading, error } = useInvestorStore();

  if (isLoading || (!data && !error)) return <p className="p-8 text-sm text-slate-500">Loading portfolio…</p>;
  if (error || !data) return <p className="rounded-xl bg-rose-50 p-4 text-sm text-rose-800">{error || 'Portfolio data is unavailable.'}</p>;

  return (
    <div className="space-y-6 text-slate-800">
      <header className="border-b border-slate-200 pb-5">
        <h1 className="text-2xl font-extrabold">Portfolio stations</h1>
        <p className="mt-1 text-sm text-slate-500">{data.portfolio.name}</p>
      </header>

      <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 text-xs text-sky-900">
        Capital deployed, market valuation, ROI, and expansion projections are not shown because no verified investment records are configured.
      </div>

      {!data.portfolio.configured && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          This investor account has no assigned stations. Contact an administrator to configure its portfolio.
        </div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="font-bold">Assigned assets</h2>
            <p className="mt-1 text-xs text-slate-500">{data.portfolio.active_pumps} active of {data.portfolio.assigned_pumps} assigned stations</p>
          </div>
          <Link href="/investor/reports" className="text-xs font-bold text-orange-600">View reports</Link>
        </div>

        {data.pumps.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b text-xs text-slate-500">
                <tr>
                  <th className="py-3 pr-4">Station</th>
                  <th className="py-3 pr-4">Location</th>
                  <th className="py-3 pr-4">Status</th>
                  <th className="py-3 pr-4 text-right">Sales · 30 days</th>
                  <th className="py-3 text-right">Fuel sold</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.pumps.map((pump) => (
                  <tr key={pump.id}>
                    <td className="py-3 pr-4 font-bold">{pump.name}</td>
                    <td className="py-3 pr-4 text-slate-500">{pump.location}</td>
                    <td className="py-3 pr-4 capitalize">{pump.status}</td>
                    <td className="py-3 pr-4 text-right font-semibold">{currency.format(pump.revenue_last_30_days)}</td>
                    <td className="py-3 text-right">{pump.fuel_sold_liters_last_30_days.toLocaleString()} L</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="py-8 text-center text-sm text-slate-500">No station assets are assigned to this portfolio.</p>
        )}
      </section>
    </div>
  );
}
