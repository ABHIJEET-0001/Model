'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { motion } from 'framer-motion';
import { PublicNavbar } from '@/components/layouts/PublicNavbar';
import { PublicFooter } from '@/components/layouts/PublicFooter';
import {
  Code,
  Terminal,
  Key,
  Database,
  ShieldCheck,
  Copy,
  Check,
  ExternalLink,
  Layers,
  Zap,
} from 'lucide-react';

export default function ApiDocsPage() {
  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<'tanks' | 'anpr' | 'dispensers'>('tanks');

  const copyCode = (code: string, idx: number) => {
    navigator.clipboard.writeText(code);
    setCopiedIndex(idx);
    setTimeout(() => setCopiedIndex(null), 2000);
  };

  const endpoints = [
    {
      method: 'GET',
      path: '/api/v1/tank/tanks?pump_id={pump_id}',
      title: 'Get Real-Time Tank Telemetry',
      desc: 'Retrieves active fuel volume, tank capacity, temperature, and low-level alerts for configured station tanks.',
    },
    {
      method: 'COMING SOON',
      path: '/api/v1/hydrotesting/check',
      title: 'Hydrotesting & Safety — Coming Soon',
      desc: 'This module and its API are not available until launch.',
    },
    {
      method: 'GET',
      path: '/api/v1/sales/overview?pump_id={pump_id}',
      title: 'Station Sales & Dispenser Telemetry',
      desc: 'Returns fuel volume dispensed, cash/POS/UPI/credit split, and shift-wise station performance metrics.',
    },
    {
      method: 'GET',
      path: '/api/v1/reports/summary?pump_id={pump_id}',
      title: 'Operational Summary Export',
      desc: 'Aggregates sales trends, underground tank levels, attendants and Udhaar balances. Hydrotesting & Safety is Coming Soon.',
    },
  ];

  const codeSnippets = {
    tanks: `// GET /api/v1/tank/tanks?pump_id=<pump_id>
const response = await fetch('http://localhost:8000/api/v1/tank/tanks?pump_id=YOUR_PUMP_ID', {
  headers: {
    'Authorization': 'Bearer YOUR_ACCESS_TOKEN',
    'Content-Type': 'application/json'
  }
});
const tanks = await response.json();
console.log(tanks);`,
    anpr: `// Hydrotesting & Safety — Coming Soon. Original example retained for launch.
// POST /api/v1/hydrotesting/check
// const response = await fetch('http://localhost:8000/api/v1/hydrotesting/check', {
//   method: 'POST',
//   headers: {
//     'Authorization': 'Bearer YOUR_ACCESS_TOKEN',
//     'Content-Type': 'application/json'
//   },
//   body: JSON.stringify({
//     pump_id: "YOUR_PUMP_ID",
//     plate: "GJ01AB1234",
//     confidence: 0.96
//   })
// });
// const result = await response.json();
// result.decision === "DISPENSING_ALLOWED"`,
    dispensers: `// GET /api/v1/sales/overview?pump_id=<pump_id>
const response = await fetch('http://localhost:8000/api/v1/sales/overview?pump_id=YOUR_PUMP_ID', {
  headers: { 'Authorization': 'Bearer YOUR_ACCESS_TOKEN' }
});
const overview = await response.json();
console.log(overview);`,
  };

  return (
    <div className="min-h-screen bg-white text-slate-800 selection:bg-primary/20 selection:text-primary">
      <PublicNavbar />

      {/* Hero */}
      <section className="pt-32 pb-20 bg-gradient-to-b from-orange-50/70 via-white to-white border-b border-orange-100">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 text-center space-y-6">
          <span className="inline-flex items-center gap-2 bg-orange-100 border border-orange-200 px-3.5 py-1.5 rounded-full text-xs font-bold text-primary shadow-xs">
            <Terminal className="h-3.5 w-3.5" />
            FuelFlux REST & Telemetry API v2.4
          </span>
          <h1 className="text-4xl sm:text-5xl lg:text-6xl font-extrabold text-slate-900 tracking-tight max-w-3xl mx-auto leading-tight">
            Developer API Documentation
          </h1>
          <p className="text-slate-600 text-base sm:text-lg max-w-xl mx-auto leading-relaxed">
            Integrate FuelFlux IoT tank telemetry, ANPR plate recognition, and dispenser CRMs directly into your custom ERP systems.
          </p>
        </div>
      </section>

      {/* Auth & Rate Limits Section */}
      <section className="py-16 bg-white border-b border-orange-100">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 grid md:grid-cols-3 gap-6">
          <div className="bg-orange-50/50 p-6 rounded-2xl border border-orange-100 space-y-3 hover:border-orange-300 transition-colors shadow-xs">
            <div className="w-10 h-10 rounded-xl bg-orange-100 text-primary flex items-center justify-center">
              <Key className="h-5 w-5" />
            </div>
            <h3 className="text-base font-bold text-slate-900">Bearer Token Auth</h3>
            <p className="text-xs text-slate-600 leading-relaxed">
              Pass your API token in the <code className="bg-orange-100/80 text-orange-900 px-1.5 py-0.5 rounded text-[11px] font-semibold">Authorization</code> header with every request: <code className="bg-orange-100/80 text-orange-900 px-1.5 py-0.5 rounded text-[11px] font-semibold">Bearer ff_live_...</code>
            </p>
          </div>

          <div className="bg-orange-50/50 p-6 rounded-2xl border border-orange-100 space-y-3 hover:border-orange-300 transition-colors shadow-xs">
            <div className="w-10 h-10 rounded-xl bg-orange-100 text-primary flex items-center justify-center">
              <Zap className="h-5 w-5" />
            </div>
            <h3 className="text-base font-bold text-slate-900">Sub-Second Latency</h3>
            <p className="text-xs text-slate-600 leading-relaxed">
              Hydrotesting &amp; Safety APIs are Coming Soon. Available telemetry and sales endpoints can be integrated today.
            </p>
          </div>

          <div className="bg-orange-50/50 p-6 rounded-2xl border border-orange-100 space-y-3 hover:border-orange-300 transition-colors shadow-xs">
            <div className="w-10 h-10 rounded-xl bg-orange-100 text-primary flex items-center justify-center">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <h3 className="text-base font-bold text-slate-900">Rate Limiting</h3>
            <p className="text-xs text-slate-600 leading-relaxed">
              Standard tier allows up to 10,000 requests/minute. Company tier offers unlimited throughput with dedicated instances.
            </p>
          </div>
        </div>
      </section>

      {/* Code Playground Section */}
      <section className="py-20 bg-orange-50/30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6">
          <div className="text-center max-w-2xl mx-auto mb-12 space-y-3">
            <span className="text-xs font-bold text-primary tracking-widest uppercase bg-orange-100 px-3 py-1 rounded-full">LIVE CODE EXAMPLES</span>
            <h2 className="text-3xl font-extrabold text-slate-900">Explore API Code Snippets</h2>
          </div>

          <div className="bg-slate-900 rounded-3xl border-2 border-orange-200/80 shadow-2xl overflow-hidden">
            {/* Tabs */}
            <div className="flex border-b border-slate-800 bg-slate-950/80 px-6 pt-4 gap-4">
              {[
                { id: 'tanks', label: 'Tank Telemetry' },
                // { id: 'anpr', label: 'ANPR Authorization' },
                { id: 'anpr', label: 'Hydrotesting — Coming Soon' },
                { id: 'dispensers', label: 'Dispenser Speed' },
              ].map((tab) => (
                <button
                  key={tab.id}
                  onClick={() => setActiveTab(tab.id as any)}
                  className={`pb-3 text-xs font-bold transition-all relative ${
                    activeTab === tab.id
                      ? 'text-primary border-b-2 border-primary'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {/* Code view */}
            <div className="p-6 relative">
              <button
                type="button"
                onClick={() => copyCode(codeSnippets[activeTab], 99)}
                className="absolute top-8 right-8 flex items-center gap-1.5 text-xs text-slate-400 hover:text-white bg-slate-800 border border-slate-700 px-3 py-1.5 rounded-lg transition-colors"
              >
                {copiedIndex === 99 ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copiedIndex === 99 ? 'Copied!' : 'Copy Code'}</span>
              </button>

              <pre className="font-mono text-xs sm:text-sm text-slate-300 overflow-x-auto p-4 bg-slate-950 rounded-xl leading-relaxed">
                <code>{codeSnippets[activeTab]}</code>
              </pre>
            </div>
          </div>
        </div>
      </section>

      {/* Endpoints List */}
      <section className="py-20 bg-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6">
          <div className="text-center max-w-xl mx-auto mb-12 space-y-2">
            <h2 className="text-2xl sm:text-3xl font-bold text-slate-900">Core REST Endpoints</h2>
            <p className="text-slate-600 text-sm">Comprehensive list of available JSON API endpoints.</p>
          </div>

          <div className="space-y-4 max-w-4xl mx-auto">
            {endpoints.map((ep, idx) => (
              <div
                key={idx}
                className="p-6 rounded-2xl border border-orange-100 bg-white shadow-xs hover:shadow-md hover:border-orange-300 transition-all space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <span
                      className={`px-3 py-1 rounded-lg text-xs font-black tracking-wider ${
                        ep.method === 'GET'
                          ? 'bg-emerald-100 text-emerald-800 border border-emerald-200'
                          : 'bg-orange-100 text-orange-800 border border-orange-200'
                      }`}
                    >
                      {ep.method}
                    </span>
                    <code className="font-mono text-xs sm:text-sm font-bold text-slate-900">{ep.path}</code>
                  </div>
                  <button
                    type="button"
                    onClick={() => copyCode(ep.path, idx)}
                    className="text-slate-400 hover:text-primary transition-colors p-1"
                    title="Copy endpoint path"
                  >
                    {copiedIndex === idx ? <Check className="h-4 w-4 text-emerald-500" /> : <Copy className="h-4 w-4" />}
                  </button>
                </div>
                <h4 className="text-sm font-bold text-slate-900">{ep.title}</h4>
                <p className="text-xs text-slate-600 leading-relaxed">{ep.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <PublicFooter />
    </div>
  );
}
