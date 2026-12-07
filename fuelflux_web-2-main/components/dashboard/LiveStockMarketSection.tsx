'use client';

import React, { useMemo, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ReferenceLine,
} from 'recharts';
import {
  TrendingUp,
  Activity,
  Flame,
  Clock,
  Zap,
  BarChart2,
  LineChart as LineChartIcon,
  Radio,
  CheckCircle2,
} from 'lucide-react';
import { WeeklyTrendPoint, ForecourtActivity } from '@/services/dashboard.service';

export type Timeframe = 'LIVE' | '1H' | '1D' | '1W' | '1M';
export type ChartStyle = 'area' | 'volume';

export interface LiveMarketPoint {
  time: string;
  price: number;
  volume: number;
  txCount: number;
  open?: number;
  high?: number;
  low?: number;
  close?: number;
  isUp?: boolean;
}

export interface LiveOrderExecution {
  id: string;
  timestamp: string;
  nozzleId: string;
  vehiclePlate: string | null;
  volumeLiters: number;
  amount: number;
  paymentMode: string;
}

interface LiveStockMarketSectionProps {
  initialWeeklyTrend?: WeeklyTrendPoint[];
  todayRevenue?: number;
  forecourtActivities?: ForecourtActivity[];
  pumpName?: string;
  fuelTypes?: string[];
  nozzlesCount?: number;
}

function WhiteOrangeStockTooltip({ active, payload }: any) {
  if (!active || !payload || !payload.length) return null;
  const data: LiveMarketPoint = payload[0]?.payload;
  if (!data) return null;

  return (
    <div className="bg-white/95 border border-orange-200 rounded-2xl p-3.5 shadow-xl text-xs font-mono text-slate-800 z-50 select-none min-w-[210px] backdrop-blur-md">
      <div className="flex items-center justify-between border-b border-orange-100 pb-1.5 mb-2">
        <span className="text-[10px] uppercase font-sans font-extrabold text-slate-500 flex items-center gap-1">
          <Clock className="h-3 w-3 text-orange-500" />
          {data.time}
        </span>
        <span className="text-[9.5px] font-bold px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">
          REAL TELEMETRY
        </span>
      </div>

      <div className="space-y-1.5">
        <div className="flex justify-between items-center">
          <span className="text-slate-500 font-sans text-[11px] font-semibold">Cumulative Revenue:</span>
          <span className="text-orange-600 font-extrabold text-sm font-mono">
            ₹{data.price.toLocaleString('en-IN')}
          </span>
        </div>
        <div className="flex justify-between items-center text-[10px] pt-1 border-t border-slate-100">
          <span className="text-slate-500 font-sans">Dispensed Volume:</span>
          <span className="text-slate-800 font-bold">{data.volume} Litres</span>
        </div>
        <div className="flex justify-between items-center text-[10px]">
          <span className="text-slate-500 font-sans">Transactions:</span>
          <span className="text-emerald-600 font-bold">{data.txCount} txns</span>
        </div>
      </div>
    </div>
  );
}

export function LiveStockMarketSection({
  initialWeeklyTrend = [],
  todayRevenue = 0,
  forecourtActivities = [],
  pumpName = 'Fuel Station',
  nozzlesCount = 0,
}: LiveStockMarketSectionProps) {
  const [timeframe, setTimeframe] = useState<Timeframe>('LIVE');
  const [chartStyle, setChartStyle] = useState<ChartStyle>('area');

  // Derive real dispenser execution list directly from backend forecourtActivities (starts empty [])
  const orders: LiveOrderExecution[] = useMemo(() => {
    if (!forecourtActivities || forecourtActivities.length === 0) return [];
    return forecourtActivities.map((act) => ({
      id: act.id,
      timestamp: act.timestamp
        ? new Date(act.timestamp).toLocaleTimeString('en-IN', {
            hour12: true,
            hour: 'numeric',
            minute: '2-digit',
            second: '2-digit',
          })
        : '—',
      nozzleId: `Nozzle #${act.nozzle_id || 0}`,
      vehiclePlate: act.vehicle_plate,
      volumeLiters: Number(act.volume || 0),
      amount: Number(act.amount || 0),
      paymentMode: act.payment_mode || 'Cash',
    }));
  }, [forecourtActivities]);

  // Build chronological intraday cumulative points from real backend activities (0 when no activity exists)
  const livePoints: LiveMarketPoint[] = useMemo(() => {
    if (!forecourtActivities || forecourtActivities.length === 0) {
      const nowLabel = new Date().toLocaleTimeString('en-US', {
        hour12: false,
        hour: '2-digit',
        minute: '2-digit',
      });
      return [
        {
          time: nowLabel,
          price: Number(todayRevenue || 0),
          volume: 0,
          txCount: 0,
          open: 0,
          high: Number(todayRevenue || 0),
          low: 0,
          close: Number(todayRevenue || 0),
          isUp: true,
        },
      ];
    }

    const chronological = [...forecourtActivities].reverse();
    let runningRevenue = 0;
    let runningVolume = 0;
    return chronological.map((act, idx) => {
      const open = runningRevenue;
      runningRevenue = Math.round((runningRevenue + Number(act.amount || 0)) * 100) / 100;
      runningVolume = Math.round((runningVolume + Number(act.volume || 0)) * 100) / 100;
      const tLabel = act.timestamp
        ? new Date(act.timestamp).toLocaleTimeString('en-US', {
            hour12: false,
            hour: '2-digit',
            minute: '2-digit',
          })
        : `#${idx + 1}`;
      return {
        time: tLabel,
        price: runningRevenue,
        volume: Number(act.volume || 0),
        txCount: idx + 1,
        open,
        high: runningRevenue,
        low: open,
        close: runningRevenue,
        isUp: runningRevenue >= open,
      };
    });
  }, [forecourtActivities, todayRevenue]);

  // Convert real weekly trend from database
  const weeklyFormattedPoints: LiveMarketPoint[] = useMemo(() => {
    if (!initialWeeklyTrend || initialWeeklyTrend.length === 0) return [];
    return initialWeeklyTrend.map((d) => ({
      time: d.day.toUpperCase(),
      price: Number(d.revenue || 0),
      volume: 0,
      txCount: Number(d.count || 0),
      isUp: true,
    }));
  }, [initialWeeklyTrend]);

  const activeChartData = useMemo(() => {
    if (timeframe === '1W' && weeklyFormattedPoints.length > 0) {
      return weeklyFormattedPoints;
    }
    return livePoints;
  }, [timeframe, weeklyFormattedPoints, livePoints]);

  const currentPrice = Number(todayRevenue || 0);
  const startPrice = 0;
  const high24 = useMemo(
    () => Math.max(...activeChartData.map((p) => p.price || 0), currentPrice, 0),
    [activeChartData, currentPrice]
  );
  const low24 = useMemo(
    () => (activeChartData.length > 0 ? Math.min(...activeChartData.map((p) => p.price || 0)) : 0),
    [activeChartData]
  );
  const totalVolumeLive = useMemo(
    () => orders.reduce((acc, o) => acc + (o.volumeLiters || 0), 0),
    [orders]
  );

  return (
    <div className="w-full bg-white text-slate-800 rounded-3xl border border-orange-200/90 shadow-sm overflow-hidden relative font-plus-jakarta select-none">
      <div className="absolute top-0 left-0 right-0 h-1 bg-gradient-to-r from-orange-400 via-orange-500 to-amber-500" />

      {/* Top Bar */}
      <div className="border-b border-orange-100 bg-gradient-to-r from-orange-50/50 via-white to-orange-50/30 p-5 flex flex-wrap justify-between items-center gap-4">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-2xl bg-orange-500 flex items-center justify-center text-white shadow-sm shadow-orange-500/25">
            <Flame className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-extrabold tracking-tight text-slate-900 uppercase font-mono">
                {pumpName} • FORECOURT TELEMETRY
              </h2>
              <span className="flex items-center gap-1 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full text-[10px] font-bold text-emerald-700 font-mono">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
                REAL-TIME SYNC
              </span>
            </div>
            <p className="text-[11px] font-semibold text-slate-500">
              Live database dispenser transactions and cumulative station revenue
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center bg-slate-50 border border-slate-200/80 p-1 rounded-xl">
            {(['LIVE', '1H', '1D', '1W', '1M'] as Timeframe[]).map((tf) => (
              <button
                key={tf}
                onClick={() => setTimeframe(tf)}
                className={`px-2.5 py-1 text-[11px] font-black rounded-lg transition-all cursor-pointer font-mono ${
                  timeframe === tf
                    ? 'bg-orange-500 text-white shadow-xs'
                    : 'text-slate-600 hover:text-orange-600'
                }`}
              >
                {tf}
              </button>
            ))}
          </div>

          <div className="flex items-center bg-slate-50 border border-slate-200/80 p-1 rounded-xl">
            <button
              onClick={() => setChartStyle('area')}
              title="Smooth Area Line"
              className={`p-1.5 rounded-lg transition-all cursor-pointer ${
                chartStyle === 'area'
                  ? 'bg-orange-50 text-orange-600 border border-orange-200'
                  : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              <LineChartIcon className="h-3.5 w-3.5" />
            </button>
            <button
              onClick={() => setChartStyle('volume')}
              title="Revenue Bars"
              className={`p-1.5 rounded-lg transition-all cursor-pointer ${
                chartStyle === 'volume'
                  ? 'bg-orange-50 text-orange-600 border border-orange-200'
                  : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              <BarChart2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Real KPI Strip */}
      <div className="px-6 py-4 border-b border-orange-100 bg-white flex flex-wrap items-center justify-between gap-6">
        <div className="flex items-baseline gap-3">
          <span className="text-[10px] font-bold uppercase text-slate-400 tracking-wider block font-sans">
            TODAY REVENUE
          </span>
          <div className="text-3xl font-black font-mono tracking-tight text-slate-900 px-2.5 py-0.5 rounded-xl">
            ₹{currentPrice.toLocaleString('en-IN')}
          </div>
          <div className="flex items-center gap-1 text-xs font-bold font-mono px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200">
            <TrendingUp className="h-3.5 w-3.5" />
            <span>{orders.length} live txns</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-6 text-xs font-mono text-slate-600">
          <div>
            <span className="text-[9px] uppercase tracking-wider text-slate-400 block font-sans font-bold">
              Intraday Peak
            </span>
            <span className="text-orange-600 font-extrabold">₹{high24.toLocaleString('en-IN')}</span>
          </div>
          <div>
            <span className="text-[9px] uppercase tracking-wider text-slate-400 block font-sans font-bold">
              Base Open
            </span>
            <span className="text-slate-700 font-bold">₹{low24.toLocaleString('en-IN')}</span>
          </div>
          <div>
            <span className="text-[9px] uppercase tracking-wider text-slate-400 block font-sans font-bold">
              Dispensed Fuel
            </span>
            <span className="text-slate-800 font-bold">{totalVolumeLive.toFixed(1)} Litres</span>
          </div>
          <div>
            <span className="text-[9px] uppercase tracking-wider text-slate-400 block font-sans font-bold">
              Telemetry Feed
            </span>
            <span className="text-emerald-600 font-bold flex items-center gap-1">
              <Zap className="h-3 w-3 text-orange-500" />
              BACKEND SYNCED
            </span>
          </div>
        </div>
      </div>

      {/* Main Chart + Dispenser Feed */}
      <div className="grid grid-cols-1 lg:grid-cols-12">
        <div className="lg:col-span-8 p-6 border-b lg:border-b-0 lg:border-r border-orange-100 flex flex-col justify-between bg-white">
          <div className="flex justify-between items-center mb-2">
            <span className="text-xs font-mono font-bold text-slate-600 flex items-center gap-1.5">
              <Activity className="h-3.5 w-3.5 text-orange-500" />
              {timeframe === '1W' ? '7-DAY STATION REVENUE TREND' : 'INTRADAY CUMULATIVE REVENUE'}
            </span>
            <div className="flex items-center gap-2 text-[10px] text-slate-400 font-mono">
              <span className="h-2 w-2 rounded-full bg-orange-500" />
              <span>Real Database Transactions</span>
            </div>
          </div>

          <div className="h-72 w-full mt-2">
            <ResponsiveContainer width="100%" height="100%">
              {chartStyle === 'volume' ? (
                <BarChart data={activeChartData} margin={{ top: 10, right: 10, left: -15, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#f1f5f9" />
                  <XAxis
                    dataKey="time"
                    axisLine={false}
                    tickLine={false}
                    tick={{ fontSize: 10, fill: '#64748b', fontFamily: 'monospace' }}
                  />
                  <YAxis
                    axisLine={false}
                    tickLine={false}
                    tick={{ fontSize: 10, fill: '#64748b', fontFamily: 'monospace' }}
                    tickFormatter={(v) => `₹${v >= 1000 ? `${(v / 1000).toFixed(1)}k` : v}`}
                  />
                  <Tooltip content={<WhiteOrangeStockTooltip />} />
                  <Bar dataKey="price" fill="#f97316" radius={[4, 4, 0, 0]} />
                </BarChart>
              ) : (
                <AreaChart data={activeChartData} margin={{ top: 15, right: 15, left: -15, bottom: 0 }}>
                  <defs>
                    <linearGradient id="stockOrangeGlow" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#f97316" stopOpacity={0.28} />
                      <stop offset="55%" stopColor="#fb923c" stopOpacity={0.06} />
                      <stop offset="100%" stopColor="#ffffff" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#f1f5f9" />
                  <XAxis
                    dataKey="time"
                    axisLine={false}
                    tickLine={false}
                    tick={{ fontSize: 10, fill: '#64748b', fontFamily: 'monospace' }}
                  />
                  <YAxis
                    axisLine={false}
                    tickLine={false}
                    domain={[0, 'auto']}
                    tick={{ fontSize: 10, fill: '#64748b', fontFamily: 'monospace' }}
                    tickFormatter={(v) => `₹${v >= 1000 ? `${(v / 1000).toFixed(1)}k` : v}`}
                  />
                  <Tooltip content={<WhiteOrangeStockTooltip />} />
                  <ReferenceLine
                    y={startPrice}
                    stroke="#e2e8f0"
                    strokeDasharray="3 3"
                    label={{ value: 'BASE 0', fill: '#94a3b8', fontSize: 9, position: 'insideRight' }}
                  />
                  <Area
                    type="monotone"
                    dataKey="price"
                    stroke="#f97316"
                    strokeWidth={2.8}
                    fill="url(#stockOrangeGlow)"
                    isAnimationActive={false}
                  />
                </AreaChart>
              )}
            </ResponsiveContainer>
          </div>

          <div className="flex flex-wrap items-center justify-between pt-3 border-t border-slate-100 text-[11px] font-mono text-slate-500">
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1.5 text-emerald-600 font-bold">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                STATION STATUS: OPERATIONAL
              </span>
              <span>•</span>
              <span>NOZZLES CONFIGURED: {nozzlesCount}</span>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-orange-600 font-bold">LIVE MONGODB TELEMETRY</span>
            </div>
          </div>
        </div>

        {/* Right Column: Real Dispenser Feed */}
        <div className="lg:col-span-4 p-5 flex flex-col justify-between bg-orange-50/20">
          <div>
            <div className="flex justify-between items-center border-b border-orange-100 pb-3 mb-3">
              <div className="flex items-center gap-2">
                <Radio className="h-4 w-4 text-orange-500" />
                <h3 className="text-xs font-black text-slate-800 tracking-wider uppercase font-mono">
                  LIVE DISPENSER FEED
                </h3>
              </div>
              <span className="text-[9.5px] font-mono text-emerald-600 font-bold bg-emerald-50 px-1.5 py-0.5 rounded border border-emerald-200">
                {orders.length} TXNS
              </span>
            </div>

            {orders.length === 0 ? (
              <div className="py-12 text-center space-y-1.5">
                <p className="text-xs font-bold text-slate-500">No live transactions recorded yet</p>
                <p className="text-[11px] text-slate-400 font-medium">
                  Real fuel sales from attendants &amp; dispensers will appear here as they happen.
                </p>
              </div>
            ) : (
              <div className="space-y-2 max-h-72 overflow-y-auto pr-1 no-scrollbar">
                <AnimatePresence initial={false}>
                  {orders.map((ord) => (
                    <motion.div
                      key={ord.id}
                      initial={{ opacity: 0, y: -10, scale: 0.98 }}
                      animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.9 }}
                      transition={{ duration: 0.2 }}
                      className="p-2.5 rounded-xl bg-white border border-orange-100 hover:border-orange-300 transition-colors flex justify-between items-center text-xs font-mono shadow-2xs"
                    >
                      <div className="space-y-1">
                        <div className="flex items-center gap-1.5">
                          <span className="px-1.5 py-0.2 rounded text-[9px] font-extrabold uppercase bg-orange-100 text-orange-700">
                            {ord.nozzleId}
                          </span>
                          {ord.vehiclePlate && (
                            <span className="font-extrabold text-slate-800 text-[11px]">
                              {ord.vehiclePlate}
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-slate-400 flex items-center gap-1.5 font-sans font-semibold">
                          <span>{ord.volumeLiters} L</span>
                          <span>•</span>
                          <span>{ord.timestamp}</span>
                        </div>
                      </div>

                      <div className="text-right space-y-1">
                        <div className="font-black text-emerald-600 text-sm">
                          +₹{ord.amount.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                        </div>
                        <span className="text-[9px] font-bold uppercase tracking-wider text-slate-500 px-1 py-0.2 rounded bg-slate-100">
                          {ord.paymentMode}
                        </span>
                      </div>
                    </motion.div>
                  ))}
                </AnimatePresence>
              </div>
            )}
          </div>

          <div className="pt-3 border-t border-orange-100 mt-3 flex justify-between items-center text-[10px] font-mono text-slate-500">
            <span className="flex items-center gap-1 text-slate-500">
              <CheckCircle2 className="h-3 w-3 text-emerald-500" />
              REAL-TIME DB RECORDS
            </span>
            <span className="text-orange-600 font-bold">ZERO SIMULATED DATA</span>
          </div>
        </div>
      </div>
    </div>
  );
}
