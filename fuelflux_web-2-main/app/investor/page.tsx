'use client';

import Link from 'next/link';
import { AlertTriangle, ArrowRight, Building2, Fuel, RefreshCw, Truck } from 'lucide-react';
import { useInvestorStore } from '@/stores/investor.store';

const currency = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
});

export default function InvestorDashboard() {
  const { data, isLoading, error, initializeInvestorStore } = useInvestorStore();

  if (isLoading || (!data && !error)) {
    return <p className="p-8 text-sm text-slate-500">Loading assigned investor records…</p>;
  }

  if (error || !data) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-800">
        <p>{error || 'Investor data is unavailable.'}</p>
        <button onClick={() => void initializeInvestorStore()} className="mt-3 font-bold underline">
          Retry
        </button>
      </div>
    );
  }

  const { portfolio, summary, pumps, revenue_history: history, alerts, as_of } = data;
  const maxRevenue = Math.max(1, ...history.map((item) => item.revenue));
  const stats = [
    { label: 'Recorded sales · last 30 days', value: currency.format(summary.revenue_last_30_days), icon: Building2 },
    { label: 'Assigned active stations', value: `${portfolio.active_pumps} / ${portfolio.assigned_pumps}`, icon: Fuel },
    { label: 'Fuel sold · last 30 days', value: `${summary.fuel_sold_liters_last_30_days.toLocaleString()} L`, icon: Truck },
    { label: 'Outstanding credit', value: currency.format(summary.outstanding_credit), icon: AlertTriangle },
  ];

  return (
    <div className="space-y-6 text-slate-800">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 pb-5">
        <div>
          <h1 className="text-2xl font-extrabold">Portfolio overview</h1>
          <p className="mt-1 text-sm text-slate-500">{portfolio.name}</p>
        </div>
        <div className="flex items-center gap-3 text-xs text-slate-500">
          <span>As of {new Date(as_of).toLocaleString()}</span>
          <button
            onClick={() => void initializeInvestorStore()}
            disabled={isLoading}
            aria-label="Refresh investor data"
            className="rounded-lg border border-slate-200 p-2 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </header>

      <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 text-xs text-sky-900">
        This view uses recorded transactions and stations explicitly assigned to your investor account. It does not estimate
        investment valuation, profit, tax, or forecasts.
      </div>

      {!portfolio.configured && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          No investor portfolio is assigned yet. Ask an administrator to assign the stations you are authorized to view.
        </div>
      )}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {stats.map(({ label, value, icon: Icon }) => (
          <article key={label} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between text-slate-500">
              <p className="text-xs font-bold">{label}</p>
              <Icon className="h-4 w-4 text-orange-500" />
            </div>
            <p className="mt-3 text-xl font-extrabold text-slate-800">{value}</p>
          </article>
        ))}
      </section>

      <section className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <h2 className="font-bold">Recorded sales history</h2>
          <p className="mt-1 text-xs text-slate-500">Monthly totals from assigned station sales records.</p>
          {history.length ? (
            <div className="mt-5 space-y-3">
              {history.map((item) => (
                <div key={item.month_key} className="grid grid-cols-[5rem_1fr_auto] items-center gap-3 text-xs">
                  <span className="text-slate-500">{item.month}</span>
                  <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                    <div className="h-full rounded-full bg-orange-500" style={{ width: `${(item.revenue / maxRevenue) * 100}%` }} />
                  </div>
                  <span className="font-bold">{currency.format(item.revenue)}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-6 text-sm text-slate-500">No recorded sales for the reporting period.</p>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-bold">Assigned stations</h2>
              <p className="mt-1 text-xs text-slate-500">Only stations in your administrator-managed portfolio appear here.</p>
            </div>
            <Link href="/investor/pumps" className="flex items-center gap-1 text-xs font-bold text-orange-600">
              Details <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
          {pumps.length ? (
            <ul className="mt-4 divide-y divide-slate-100">
              {pumps.slice(0, 5).map((pump) => (
                <li key={pump.id} className="flex items-center justify-between gap-3 py-3 text-xs">
                  <div className="min-w-0">
                    <p className="truncate font-bold">{pump.name}</p>
                    <p className="truncate text-slate-500">{pump.location} · {pump.status}</p>
                  </div>
                  <span className="shrink-0 font-bold">{currency.format(pump.revenue_last_30_days)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-6 text-sm text-slate-500">No station records are assigned to this portfolio.</p>
          )}
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="font-bold">Assigned station alerts</h2>
        {alerts.length ? (
          <ul className="mt-3 space-y-2 text-sm text-amber-800">
            {alerts.map((alert) => <li key={alert}>• {alert}</li>)}
          </ul>
        ) : (
          <p className="mt-2 text-sm text-slate-500">No alert records for assigned stations.</p>
        )}
      </section>
    </div>
  );
}
