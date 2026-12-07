'use client';

import React, { useMemo } from 'react';
import { Activity, Fuel, Zap } from 'lucide-react';

interface LiveMarketMarqueeProps {
  pumpName?: string;
  fuelTypes?: string[];
  nozzlesCount?: number;
  totalSalesToday?: number;
  todayRevenue?: number;
}

export function LiveMarketMarquee({
  pumpName = 'Station',
  fuelTypes = [],
  nozzlesCount = 0,
  totalSalesToday = 0,
  todayRevenue = 0,
}: LiveMarketMarqueeProps) {
  const fuelBadges = useMemo(() => {
    return fuelTypes
      .map((f) => f.trim())
      .filter(Boolean)
      .map((f) => ({
        id: f.toLowerCase(),
        label: f.toUpperCase(),
      }));
  }, [fuelTypes]);

  return (
    <div className="w-full bg-white text-slate-800 rounded-2xl border border-orange-200/80 shadow-xs overflow-hidden relative select-none">
      <div className="absolute top-0 left-0 right-0 h-[2px] bg-gradient-to-r from-orange-400 via-orange-500 to-amber-500" />

      <div className="flex items-center px-4 py-2.5 gap-4 overflow-x-auto no-scrollbar scroll-smooth">
        <div className="flex items-center gap-2 bg-orange-50 border border-orange-200/80 px-2.5 py-1 rounded-xl shrink-0 shadow-2xs">
          <span className="relative flex h-2 w-2">
            <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
          </span>
          <span className="text-[10px] font-black tracking-wider text-orange-600 uppercase font-mono">
            {pumpName} · LIVE TELEMETRY
          </span>
        </div>

        <div className="flex items-center gap-2.5 text-xs font-mono shrink-0">
          {fuelBadges.length === 0 ? (
            <div className="flex items-center gap-1.5 px-3 py-1 rounded-xl border border-slate-200 bg-slate-50 text-[10px] font-bold text-slate-500">
              <Fuel className="h-3.5 w-3.5 text-slate-400" />
              <span>NO FUELS CONFIGURED</span>
            </div>
          ) : (
            fuelBadges.map((fuel) => (
              <div
                key={fuel.id}
                className="flex items-center gap-1.5 px-3 py-1 rounded-xl border border-orange-100 bg-orange-50/40"
              >
                <Fuel className="h-3 w-3 text-orange-500" />
                <span className="text-[10px] font-black text-slate-700">{fuel.label}</span>
              </div>
            ))
          )}

          <div className="flex items-center gap-1.5 px-3 py-1 rounded-xl border border-slate-200 bg-white">
            <Activity className="h-3 w-3 text-orange-500" />
            <span className="text-[10px] font-bold text-slate-500">TODAY REVENUE:</span>
            <span className="font-extrabold text-slate-900">
              ₹{Number(todayRevenue || 0).toLocaleString('en-IN')}
            </span>
          </div>

          <div className="flex items-center gap-1.5 px-3 py-1 rounded-xl border border-slate-200 bg-white">
            <span className="text-[10px] font-bold text-slate-500">TODAY TXNS:</span>
            <span className="font-extrabold text-orange-600">{totalSalesToday}</span>
          </div>
        </div>

        <div className="ml-auto hidden lg:flex items-center gap-2.5 text-[10px] text-slate-500 font-mono shrink-0 pl-3 border-l border-slate-200">
          <Zap className="h-3.5 w-3.5 text-orange-500" />
          <span>
            NOZZLES: <strong className="text-orange-600 font-bold">{nozzlesCount}</strong>
          </span>
        </div>
      </div>
    </div>
  );
}
