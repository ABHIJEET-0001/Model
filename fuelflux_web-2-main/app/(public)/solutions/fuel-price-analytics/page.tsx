'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { PublicNavbar } from '@/components/layouts/PublicNavbar';
import { PublicFooter } from '@/components/layouts/PublicFooter';
import {
  TrendingUp,
  IndianRupee,
  BarChart3,
  Layers,
  CheckCircle,
  ArrowRight,
  Sliders,
} from 'lucide-react';

export default function FuelPriceAnalyticsPage() {
  const [selectedFuel, setSelectedFuel] = useState<'ms' | 'hsd' | 'cng'>('ms');

  const gradeStats = {
    ms: {
      name: 'MS Petrol (BS-VI)',
      retailRate: '₹96.72 / L',
      dealerMargin: '₹3.95 / L',
      dailyVolume: '14,250 L',
      estMargin: '₹56,287 / day',
    },
    hsd: {
      name: 'High-Speed Diesel (HSD)',
      retailRate: '₹89.62 / L',
      dealerMargin: '₹2.65 / L',
      dailyVolume: '28,900 L',
      estMargin: '₹76,585 / day',
    },
    cng: {
      name: 'Compressed Natural Gas (CNG)',
      retailRate: '₹76.00 / kg',
      dealerMargin: '₹5.20 / kg',
      dailyVolume: '8,400 kg',
      estMargin: '₹43,680 / day',
    },
  };

  const active = gradeStats[selectedFuel];

  return (
    <div className="min-h-screen bg-white text-slate-800 selection:bg-primary/20 selection:text-primary">
      <PublicNavbar />

      <section className="pt-32 pb-20 bg-gradient-to-b from-orange-50/70 via-white to-white border-b border-orange-100">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 text-center space-y-6">
          <span className="inline-flex items-center gap-2 bg-orange-100 border border-orange-200 px-3.5 py-1.5 rounded-full text-xs font-bold text-primary">
            <TrendingUp className="h-3.5 w-3.5" />
            Margin Intelligence &amp; Rate Synchronization
          </span>
          <h1 className="text-4xl sm:text-5xl lg:text-6xl font-extrabold text-slate-900 tracking-tight max-w-4xl mx-auto leading-tight">
            Fuel Price &amp; Margin Analytics
          </h1>
          <p className="text-slate-600 text-base sm:text-lg max-w-2xl mx-auto leading-relaxed">
            Push morning RSP rate changes across dispensers simultaneously, compare city benchmark prices, and track net realization per liter across every station.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-4 pt-2">
            <Link
              href="/register?plan=core"
              className="inline-flex items-center gap-2 px-6 py-3.5 rounded-xl bg-primary hover:bg-primary-hover text-white text-sm font-bold shadow-lg shadow-primary/25 transition-all"
            >
              Start Core Suite <ArrowRight className="h-4 w-4" />
            </Link>
            <Link
              href="/support?inquiry=company"
              className="inline-flex items-center gap-2 px-6 py-3.5 rounded-xl border border-slate-200 hover:border-primary text-slate-800 text-sm font-bold transition-all"
            >
              Request Multi-Site Demo
            </Link>
          </div>
        </div>
      </section>

      <section className="py-20 bg-white">
        <div className="max-w-5xl mx-auto px-4 sm:px-6">
          <div className="bg-slate-900 rounded-3xl p-8 text-white shadow-2xl border border-slate-800 space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
              <div>
                <p className="text-xs font-bold text-orange-400 uppercase tracking-wider">Interactive Margin Simulator</p>
                <h2 className="text-xl font-extrabold">{active.name}</h2>
              </div>
              <div className="flex gap-2 bg-slate-800 p-1 rounded-xl">
                {(['ms', 'hsd', 'cng'] as const).map((g) => (
                  <button
                    key={g}
                    type="button"
                    onClick={() => setSelectedFuel(g)}
                    className={`px-4 py-1.5 rounded-lg text-xs font-bold uppercase cursor-pointer transition-colors ${
                      selectedFuel === g ? 'bg-primary text-white' : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    {g}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="bg-slate-800/70 rounded-2xl p-4 border border-slate-700/60">
                <p className="text-[11px] font-bold text-slate-400 uppercase">Current RSP Rate</p>
                <p className="text-2xl font-black text-white mt-1">{active.retailRate}</p>
              </div>
              <div className="bg-slate-800/70 rounded-2xl p-4 border border-slate-700/60">
                <p className="text-[11px] font-bold text-slate-400 uppercase">Dealer Commission</p>
                <p className="text-2xl font-black text-emerald-400 mt-1">{active.dealerMargin}</p>
              </div>
              <div className="bg-slate-800/70 rounded-2xl p-4 border border-slate-700/60">
                <p className="text-[11px] font-bold text-slate-400 uppercase">Avg Daily Offtake</p>
                <p className="text-2xl font-black text-orange-400 mt-1">{active.dailyVolume}</p>
              </div>
              <div className="bg-slate-800/70 rounded-2xl p-4 border border-slate-700/60">
                <p className="text-[11px] font-bold text-slate-400 uppercase">Net Gross Margin</p>
                <p className="text-2xl font-black text-white mt-1">{active.estMargin}</p>
              </div>
            </div>
          </div>

          <div className="grid md:grid-cols-3 gap-6 mt-12">
            {[
              {
                icon: <Sliders className="h-5 w-5" />,
                title: 'One-Click Mid-Shift Rate Updates',
                desc: 'Publish daily 6:00 AM OMC price revisions via /api/v1/sales/rates with complete shift audit trails.',
              },
              {
                icon: <Layers className="h-5 w-5" />,
                title: 'Weighted Purchase Costing',
                desc: 'Compare locked stock purchase invoices against dispensed volume to compute accurate landed cost per liter.',
              },
              {
                icon: <BarChart3 className="h-5 w-5" />,
                title: 'Cross-Station P&L Export',
                desc: 'Download station margin & variance ledgers directly from Report Hub in CSV, Excel, or PDF.',
              },
            ].map((item, idx) => (
              <div key={idx} className="p-6 rounded-2xl border border-slate-200 bg-slate-50/40 space-y-2.5">
                <div className="h-10 w-10 rounded-xl bg-orange-100 text-primary flex items-center justify-center">
                  {item.icon}
                </div>
                <h3 className="text-sm font-extrabold text-slate-900">{item.title}</h3>
                <p className="text-xs text-slate-600 leading-relaxed">{item.desc}</p>
              </div>
            ))}
          </div>

          <div className="mt-10 rounded-2xl border border-emerald-200 bg-emerald-50/50 p-5 flex items-center gap-3 text-xs font-semibold text-emerald-800">
            <CheckCircle className="h-5 w-5 text-emerald-600 shrink-0" />
            <span>
              <IndianRupee className="h-3.5 w-3.5 inline mr-1" />
              Included in Core Station Suite (₹6,000/mo + 18% GST) and All Features Plan (₹8,000/mo + 18% GST). Infrastructure is charged extra.
            </span>
          </div>
        </div>
      </section>

      <PublicFooter />
    </div>
  );
}
