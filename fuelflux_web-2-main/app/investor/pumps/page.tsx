'use client';

import { useState } from 'react';
import { Search } from 'lucide-react';
import { useInvestorStore } from '@/stores/investor.store';

const currency = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
});

export default function PumpsPerformancePage() {
  const { data, isLoading, error } = useInvestorStore();
  const [search, setSearch] = useState('');

  if (isLoading || (!data && !error)) return <p className="p-8 text-sm text-slate-500">Loading assigned stations…</p>;
  if (error || !data) return <p className="rounded-xl bg-rose-50 p-4 text-sm text-rose-800">{error || 'Station data is unavailable.'}</p>;

  const pumps = data.pumps.filter((pump) =>
    `${pump.name} ${pump.location}`.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="space-y-6 text-slate-800">
      <header className="border-b border-slate-200 pb-5">
        <h1 className="text-2xl font-extrabold">Assigned station performance</h1>
        <p className="mt-1 text-sm text-slate-500">Recorded operational data for {data.portfolio.name}.</p>
      </header>

      <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 text-xs text-sky-900">
        Only administrator-assigned stations are included. Efficiency and risk scores are omitted because no validated scoring source is configured.
      </div>

      <label className="flex max-w-md items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
        <Search className="h-4 w-4 text-slate-400" />
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search assigned stations"
          className="w-full text-sm outline-none"
        />
      </label>

      <section className="overflow-x-auto rounded-2xl border border-slate-200 bg-white p-5">
        {pumps.length ? (
          <table className="w-full min-w-[700px] text-left text-sm">
            <thead className="border-b text-xs text-slate-500">
              <tr>
                <th className="py-3 pr-4">Station</th>
                <th className="py-3 pr-4">Location</th>
                <th className="py-3 pr-4">Status</th>
                <th className="py-3 pr-4 text-right">Sales · 30 days</th>
                <th className="py-3 pr-4 text-right">Fuel sold</th>
                <th className="py-3 pr-4 text-right">MoM change</th>
                <th className="py-3 text-right">Active fleet accounts</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {pumps.map((pump) => (
                <tr key={pump.id}>
                  <td className="py-3 pr-4 font-bold">{pump.name}</td>
                  <td className="py-3 pr-4 text-slate-500">{pump.location}</td>
                  <td className="py-3 pr-4 capitalize">{pump.status}</td>
                  <td className="py-3 pr-4 text-right">{currency.format(pump.revenue_last_30_days)}</td>
                  <td className="py-3 pr-4 text-right">{pump.fuel_sold_liters_last_30_days.toLocaleString()} L</td>
                  <td className="py-3 pr-4 text-right">
                    {pump.growth_percent === null ? '—' : `${pump.growth_percent > 0 ? '+' : ''}${pump.growth_percent}%`}
                  </td>
                  <td className="py-3 text-right">{pump.active_fleet_accounts}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="py-8 text-center text-sm text-slate-500">No matching assigned stations.</p>
        )}
      </section>
    </div>
  );
}
