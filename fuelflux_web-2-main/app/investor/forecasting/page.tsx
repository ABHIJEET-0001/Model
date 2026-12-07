'use client';

import { useInvestorStore } from '@/stores/investor.store';

const currency = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
});

export default function ForecastingPage() {
  const { data, isLoading, error } = useInvestorStore();

  if (isLoading || (!data && !error)) return <p className="p-8 text-sm text-slate-500">Loading historical sales…</p>;
  if (error || !data) return <p className="rounded-xl bg-rose-50 p-4 text-sm text-rose-800">{error || 'Historical sales are unavailable.'}</p>;

  return (
    <div className="space-y-6 text-slate-800">
      <header className="border-b border-slate-200 pb-5">
        <h1 className="text-2xl font-extrabold">Forecasting status</h1>
        <p className="mt-1 text-sm text-slate-500">Historical inputs for {data.portfolio.name}.</p>
      </header>

      <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        No validated demand-forecast model is configured. The previous projected values and anomaly notices were sample content and have been removed.
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="font-bold">Recorded data available to a future model</h2>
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
          <p className="py-8 text-center text-sm text-slate-500">No historical sales are available for this assigned portfolio.</p>
        )}
      </section>
    </div>
  );
}
