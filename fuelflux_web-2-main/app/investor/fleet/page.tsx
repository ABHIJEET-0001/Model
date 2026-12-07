'use client';

import { useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import { useInvestorStore } from '@/stores/investor.store';

const currency = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
});

export default function FleetAnalyticsPage() {
  const { data, isLoading, error } = useInvestorStore();
  const [search, setSearch] = useState('');

  const fleets = useMemo(
    () => (data?.fleets ?? []).filter((fleet) => fleet.pump_name.toLowerCase().includes(search.toLowerCase())),
    [data?.fleets, search]
  );

  if (isLoading || (!data && !error)) return <p className="p-8 text-sm text-slate-500">Loading portfolio fleet records…</p>;
  if (error || !data) return <p className="rounded-xl bg-rose-50 p-4 text-sm text-rose-800">{error || 'Fleet data is unavailable.'}</p>;

  const totalVehicles = data.summary.active_vehicles;
  const spend = data.fleets.reduce((total, fleet) => total + fleet.monthly_credit_sales, 0);
  const outstanding = data.fleets.reduce((total, fleet) => total + fleet.outstanding_credit, 0);

  return (
    <div className="space-y-6 text-slate-800">
      <header className="border-b border-slate-200 pb-5">
        <h1 className="text-2xl font-extrabold">Fleet credit accounts</h1>
        <p className="mt-1 text-sm text-slate-500">Aggregated Udhaar activity for stations in {data.portfolio.name}.</p>
      </header>

      <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 text-xs text-sky-900">
        Spend and outstanding credit come from recorded portfolio transactions and unpaid invoices. Voucher analytics and risk ratings are not configured.
      </div>

      <section className="grid gap-4 sm:grid-cols-3">
        <article className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-bold text-slate-500">Active fleet accounts</p>
          <p className="mt-3 text-xl font-extrabold">{data.summary.active_fleet_accounts}</p>
        </article>
        <article className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-bold text-slate-500">Registered active vehicles</p>
          <p className="mt-3 text-xl font-extrabold">{totalVehicles}</p>
        </article>
        <article className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-xs font-bold text-slate-500">Credit sales · last 30 days</p>
          <p className="mt-3 text-xl font-extrabold">{currency.format(spend)}</p>
        </article>
      </section>

      <label className="flex max-w-md items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
        <Search className="h-4 w-4 text-slate-400" />
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search assigned fleet accounts"
          className="w-full text-sm outline-none"
        />
      </label>

      <section className="overflow-x-auto rounded-2xl border border-slate-200 bg-white p-5">
        {fleets.length ? (
          <table className="w-full min-w-[700px] text-left text-sm">
            <thead className="border-b text-xs text-slate-500">
              <tr>
                <th className="py-3 pr-4">Station</th>
                <th className="py-3 pr-4 text-right">Active accounts</th>
                <th className="py-3 pr-4 text-right">Active vehicles</th>
                <th className="py-3 pr-4 text-right">Credit sales · 30 days</th>
                <th className="py-3 pr-4 text-right">Credit limit</th>
                <th className="py-3 pr-4 text-right">Unpaid invoices</th>
                <th className="py-3 text-right">Limit utilization</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {fleets.map((fleet) => (
                <tr key={fleet.pump_id}>
                  <td className="py-3 pr-4 font-bold">{fleet.pump_name}</td>
                  <td className="py-3 pr-4 text-right">{fleet.active_accounts}</td>
                  <td className="py-3 pr-4 text-right">{fleet.active_vehicles}</td>
                  <td className="py-3 pr-4 text-right">{currency.format(fleet.monthly_credit_sales)}</td>
                  <td className="py-3 pr-4 text-right">{currency.format(fleet.credit_limit)}</td>
                  <td className="py-3 pr-4 text-right">{currency.format(fleet.outstanding_credit)}</td>
                  <td className="py-3 text-right">{fleet.credit_utilization === null ? '—' : `${fleet.credit_utilization}%`}</td>
                </tr>
              ))}
            </tbody>
            <tfoot className="border-t font-bold">
              <tr>
                <td className="pt-3" colSpan={5}>Total outstanding</td>
                <td className="pt-3 text-right">{currency.format(outstanding)}</td>
                <td />
              </tr>
            </tfoot>
          </table>
        ) : (
          <p className="py-8 text-center text-sm text-slate-500">No active fleet credit accounts are linked to assigned stations.</p>
        )}
      </section>
    </div>
  );
}
