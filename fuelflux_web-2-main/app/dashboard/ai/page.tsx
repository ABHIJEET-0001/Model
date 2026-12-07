'use client';

import React, { useState, useEffect, useRef, useCallback } from 'react';
import {
  Sparkles,
  Send,
  Bot,
  User,
  TrendingUp,
  Coins,
  Activity,
  Building,
  AlertCircle,
  CheckCircle,
  RotateCcw,
  Trash2,
  Fuel,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { usePumpStore } from '@/stores/pumps.store';
import { useAuthStore } from '@/stores/auth.store';
import {
  copilotService,
  CopilotContextResponse,
  CopilotHistoryTurn,
  FrontendGeminiStatus,
} from '@/services/copilot.service';

interface Message {
  id: string;
  sender: 'bot' | 'user';
  text: string;
  topic?: string;
  dataSource?: string;
  providerMode?: string;
  chartType?: 'sales' | 'attendants' | 'inventory' | 'credit' | null;
  chartData?: any;
  followUpSuggestions?: string[];
  isError?: boolean;
  retryQuery?: string;
  createdAt: string;
}

function renderInlineFormatting(text: string): React.ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith('**') && tok.endsWith('**') && tok.length > 4) {
      return (
        <strong key={i} className="font-extrabold text-slate-900">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    if (tok.startsWith('`') && tok.endsWith('`') && tok.length > 2) {
      return (
        <code
          key={i}
          className="px-1.5 py-0.5 rounded bg-slate-200/70 text-slate-800 font-mono text-[11px]"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

function FormattedBotMessage({ text }: { text: string }) {
  const lines = text.split('\n');
  return (
    <div className="space-y-1.5 text-xs leading-relaxed">
      {lines.map((rawLine, idx) => {
        const line = rawLine.trim();
        if (!line) {
          return <div key={idx} className="h-1" />;
        }
        if (line.startsWith('### ')) {
          return (
            <h4 key={idx} className="text-xs font-extrabold text-slate-900 pt-1">
              {renderInlineFormatting(line.slice(4))}
            </h4>
          );
        }
        if (line.startsWith('- ') || line.startsWith('* ')) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="mt-1.5 h-1.5 w-1.5 rounded-full bg-primary shrink-0" />
              <span>{renderInlineFormatting(line.slice(2))}</span>
            </div>
          );
        }
        const numMatch = line.match(/^(\d+)\.\s+(.*)$/);
        if (numMatch) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="font-extrabold text-primary shrink-0">{numMatch[1]}.</span>
              <span>{renderInlineFormatting(numMatch[2])}</span>
            </div>
          );
        }
        return <p key={idx}>{renderInlineFormatting(line)}</p>;
      })}
    </div>
  );
}

const DEFAULT_SUGGESTIONS = [
  { label: 'How FuelFlux works', query: 'What is FuelFlux and how does it work?', icon: <Sparkles className="h-3 w-3 text-primary" /> },
  { label: 'My pumps', query: 'How many pumps do I have?', icon: <Fuel className="h-3 w-3 text-orange-500" /> },
  { label: 'Pending Udhaar', query: 'How much money is pending from customers?', icon: <Coins className="h-3 w-3 text-rose-500" /> },
  { label: 'Recent transactions', query: 'Show my recent transactions', icon: <TrendingUp className="h-3 w-3 text-emerald-500" /> },
  { label: 'Check inventory', query: 'Check current inventory levels', icon: <Activity className="h-3 w-3 text-blue-500" /> },
];

export default function AIPage() {
  const { selectedPump } = usePumpStore();
  const { user } = useAuthStore();
  const chatEndRef = useRef<HTMLDivElement>(null);

  const [inputText, setInputText] = useState('');
  const [isTyping, setIsTyping] = useState(false);
  const [contextData, setContextData] = useState<CopilotContextResponse | null>(null);
  const [frontendGemini, setFrontendGemini] = useState<FrontendGeminiStatus | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);

  const currentPumpName = selectedPump?.name || contextData?.focused_pump?.name || 'Your Fuel Station(s)';
  const currentPumpId = selectedPump?.id || contextData?.focused_pump?.id || undefined;
  const ownerDisplayName = contextData?.owner_name || user?.name || user?.email?.split('@')[0] || 'Station Owner';
  const userInitial = ownerDisplayName.trim().charAt(0).toUpperCase() || 'U';

  const makeWelcomeMessage = useCallback(
    (name: string, pumpName: string, ctx: CopilotContextResponse | null): Message => ({
      id: 'MSG-WELCOME',
      sender: 'bot',
      topic: 'website',
      text: ctx
        ? `Hello **${name}**. I am your **FuelFlux AI Copilot**, connected to **${ctx.pumps_count}** authorized station(s) (active context: **${pumpName}**).\n\n` +
          `Ask me about how FuelFlux features work, query your real pumps, Udhaar dues, sales transactions, accounting summaries, inventory/tanks, or troubleshoot issues.`
        : `Hello **${name}**. I am your **FuelFlux AI Copilot**. Ask me about FuelFlux features, station management, Udhaar credit, sales transactions, accounting, inventory, or troubleshooting.`,
      followUpSuggestions: ctx?.suggested_questions?.slice(0, 4),
      createdAt: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    }),
    []
  );

  const [messages, setMessages] = useState<Message[]>(() => [
    makeWelcomeMessage(ownerDisplayName, currentPumpName, null),
  ]);

  const loadCopilotContext = useCallback(async () => {
    const [ctxRes, feGeminiRes] = await Promise.allSettled([
      copilotService.getContext(selectedPump?.id),
      copilotService.getFrontendGeminiStatus(),
    ]);

    if (feGeminiRes.status === 'fulfilled') {
      setFrontendGemini(feGeminiRes.value);
    }

    if (ctxRes.status === 'fulfilled') {
      const ctx = ctxRes.value;
      setConnectionError(null);
      setContextData(ctx);
      setMessages((prev) => {
        if (prev.length === 1 && prev[0].id === 'MSG-WELCOME') {
          return [makeWelcomeMessage(ctx.owner_name, selectedPump?.name || ctx.focused_pump?.name || 'Your Station(s)', ctx)];
        }
        return prev;
      });
    } else {
      const err: any = ctxRes.reason;
      setConnectionError(err?.message || 'Unable to sync Copilot context.');
    }
  }, [selectedPump?.id, selectedPump?.name, makeWelcomeMessage]);

  useEffect(() => {
    loadCopilotContext();
  }, [loadCopilotContext]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isTyping]);

  const handleClearConversation = () => {
    setMessages([makeWelcomeMessage(ownerDisplayName, currentPumpName, contextData)]);
    setConnectionError(null);
  };

  const handleSendMessage = async (textToSend: string, options?: { skipUserAppend?: boolean }) => {
    const trimmed = textToSend.trim();
    if (!trimmed || isTyping) return;

    const nowLabel = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

    const historyPayload: CopilotHistoryTurn[] = messages
      .filter((m) => !m.isError && m.id !== 'MSG-WELCOME')
      .slice(-10)
      .map((m) => ({
        role: m.sender === 'user' ? 'user' : 'assistant',
        content: m.text.slice(0, 1500),
        topic: m.topic || undefined,
      }));

    if (!options?.skipUserAppend) {
      const userMsg: Message = {
        id: 'MSG-' + Date.now() + '-' + Math.random().toString(36).slice(2, 7),
        sender: 'user',
        text: trimmed,
        createdAt: nowLabel,
      };
      setMessages((prev) => [...prev, userMsg]);
      setInputText('');
    }

    setIsTyping(true);
    setConnectionError(null);

    try {
      const res = await copilotService.sendMessage({
        message: trimmed,
        pump_id: currentPumpId,
        history: historyPayload,
      });

      const botMsg: Message = {
        id: 'BOT-' + Date.now() + '-' + Math.random().toString(36).slice(2, 7),
        sender: 'bot',
        text: res.reply,
        topic: res.topic,
        dataSource: res.data_source,
        providerMode: res.provider_mode,
        chartType: res.chart_type || null,
        chartData: res.chart_data || null,
        followUpSuggestions: res.follow_up_suggestions || [],
        createdAt: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      };
      setMessages((prev) => [...prev, botMsg]);
    } catch (err: any) {
      const errMsgText = err?.message || 'Unable to reach Copilot backend. Please retry.';
      setConnectionError(errMsgText);
      const errMsg: Message = {
        id: 'ERR-' + Date.now(),
        sender: 'bot',
        text: errMsgText,
        isError: true,
        retryQuery: trimmed,
        createdAt: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      };
      setMessages((prev) => [...prev, errMsg]);
    } finally {
      setIsTyping(false);
    }
  };

  const handleRetry = (failedMsg: Message) => {
    if (!failedMsg.retryQuery || isTyping) return;
    setMessages((prev) => prev.filter((m) => m.id !== failedMsg.id));
    handleSendMessage(failedMsg.retryQuery, { skipUserAppend: true });
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSendMessage(inputText);
    }
  };

  const latestFollowups = [...messages]
    .reverse()
    .find((m) => m.sender === 'bot' && m.followUpSuggestions && m.followUpSuggestions.length > 0)
    ?.followUpSuggestions;

  return (
    <div className="flex flex-col gap-6 w-full font-plus-jakarta text-slate-800 text-left min-h-[calc(100vh-130px)]">
      {/* 1. MODULE HEADER */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center bg-white border border-slate-100 rounded-2xl p-6 shadow-xs gap-4 shrink-0">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-orange-100 border border-orange-200 text-primary">
            <Sparkles className="h-5.5 w-5.5" />
          </div>
          <div className="flex flex-col">
            <h1 className="text-lg font-extrabold text-text-primary tracking-tight">AI Forecourt Copilot</h1>
            <p className="text-xs text-text-secondary">
              Ask about FuelFlux features, query real-time pump telemetry, audit Udhaar dues, inspect inventory, or troubleshoot workflows.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 self-end sm:self-auto">
          <span
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[11px] font-bold border ${
              connectionError
                ? 'bg-rose-50 text-rose-600 border-rose-200'
                : 'bg-emerald-50 text-emerald-700 border-emerald-200'
            }`}
          >
            {connectionError ? <WifiOff className="h-3.5 w-3.5" /> : <Wifi className="h-3.5 w-3.5" />}
            {connectionError
              ? frontendGemini?.gemini_configured
                ? `Backend Offline (Next.js Gemini Fallback)`
                : 'Backend Offline'
              : contextData?.provider_mode === 'gemini'
              ? 'Backend Gemini + Live Telemetry'
              : contextData?.provider_mode && contextData.provider_mode !== 'grounded_direct'
              ? `Live AI (${contextData.provider_mode})`
              : frontendGemini?.gemini_configured
              ? 'Live Telemetry + Next.js Gemini'
              : 'Live Telemetry Connected'}
          </span>

          <button
            onClick={handleClearConversation}
            disabled={isTyping}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[11px] font-bold bg-slate-50 hover:bg-slate-100 text-slate-600 border border-slate-200 transition-colors cursor-pointer disabled:opacity-50"
            title="Clear conversation"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear Chat
          </button>
        </div>
      </div>

      <div className="flex-grow grid grid-cols-1 lg:grid-cols-4 gap-6 items-stretch">
        {/* 2. LEFT SIDEBAR: INTEGRATIONS & LIVE SUMMARY */}
        <div className="lg:col-span-1 bg-white border border-slate-100 rounded-3xl p-5 shadow-sm flex flex-col justify-between h-full min-h-[280px]">
          <div className="flex flex-col gap-5">
            <span className="text-[10px] font-black text-slate-400 uppercase tracking-wider pb-2 border-b border-slate-100 flex items-center gap-1.5">
              <Activity className="h-3.5 w-3.5 text-primary shrink-0" />
              Copilot Capabilities
            </span>

            <div className="flex flex-col gap-4 text-xs font-medium text-slate-500">
              <div className="flex items-start gap-2.5">
                <div className="h-5.5 w-5.5 rounded-lg bg-emerald-50 text-emerald-600 flex items-center justify-center shrink-0 border border-emerald-100">
                  <CheckCircle className="h-3.5 w-3.5" />
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="font-bold text-slate-700">Live Station Data</span>
                  <span className="text-[10px] leading-relaxed">
                    Reads pumps, sales, tanks, stock & Udhaar dues strictly for your account.
                  </span>
                </div>
              </div>

              <div className="flex items-start gap-2.5">
                <div className="h-5.5 w-5.5 rounded-lg bg-emerald-50 text-emerald-600 flex items-center justify-center shrink-0 border border-emerald-100">
                  <CheckCircle className="h-3.5 w-3.5" />
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="font-bold text-slate-700">FuelFlux Knowledge Base</span>
                  <span className="text-[10px] leading-relaxed">
                    Explains portals, verification steps, accounting, inventory & troubleshooting.
                  </span>
                </div>
              </div>

              <div className="flex items-start gap-2.5">
                <div className="h-5.5 w-5.5 rounded-lg bg-emerald-50 text-emerald-600 flex items-center justify-center shrink-0 border border-emerald-100">
                  <CheckCircle className="h-3.5 w-3.5" />
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="font-bold text-slate-700">Read-Only Guardrails</span>
                  <span className="text-[10px] leading-relaxed">
                    Follows context across turns without ever mutating financial records.
                  </span>
                </div>
              </div>
            </div>

            {contextData && (
              <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100 text-[10px]">
                <div className="bg-slate-50 rounded-xl p-2.5 border border-slate-100">
                  <span className="text-slate-400 font-bold block">Pumps</span>
                  <span className="text-sm font-extrabold text-slate-800">{contextData.pumps_count}</span>
                </div>
                <div className="bg-slate-50 rounded-xl p-2.5 border border-slate-100">
                  <span className="text-slate-400 font-bold block">Pending Udhaar</span>
                  <span className="text-sm font-extrabold text-slate-800">
                    ₹{contextData.quick_stats.pending_udhaar_amount.toLocaleString('en-IN')}
                  </span>
                </div>
              </div>
            )}
          </div>

          <div className="bg-slate-50 p-4 rounded-2xl border border-slate-100 mt-6">
            <span className="text-[9px] font-bold text-slate-400 uppercase">Active Station Scope</span>
            <div className="flex items-center gap-2 mt-1">
              <Building className="h-4 w-4 text-primary shrink-0" />
              <span className="text-xs font-bold text-slate-700 truncate max-w-[170px]">{currentPumpName}</span>
            </div>
            <p className="text-[9px] text-slate-400 mt-1 leading-relaxed">
              Responses strictly respect your authenticated pump-owner permissions.
            </p>
          </div>
        </div>

        {/* 3. RIGHT PANEL: CHAT INTERFACE */}
        <div className="lg:col-span-3 bg-white border border-slate-100 rounded-3xl shadow-sm flex flex-col justify-between overflow-hidden min-h-[540px] max-h-[720px]">
          {connectionError && (
            <div className="px-4 py-2.5 bg-amber-50 border-b border-amber-200 flex items-center justify-between gap-2 text-[11px] text-amber-800 font-semibold">
              <div className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4 text-amber-600 shrink-0" />
                <span>{connectionError}</span>
              </div>
              <button
                onClick={loadCopilotContext}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-amber-300 text-amber-800 hover:bg-amber-100 font-bold shrink-0 cursor-pointer"
              >
                <RotateCcw className="h-3 w-3" />
                Reconnect
              </button>
            </div>
          )}

          {/* Scrollable messages bay */}
          <div className="flex-grow p-5 overflow-y-auto space-y-4">
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex items-start gap-3 ${msg.sender === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {msg.sender === 'bot' && (
                  <div
                    className={`h-8 w-8 rounded-xl border flex items-center justify-center shrink-0 ${
                      msg.isError
                        ? 'bg-rose-50 border-rose-200 text-rose-600'
                        : 'bg-orange-100 border-orange-200 text-primary'
                    }`}
                  >
                    {msg.isError ? <AlertCircle className="h-4.5 w-4.5" /> : <Bot className="h-4.5 w-4.5" />}
                  </div>
                )}

                <div
                  className={`flex flex-col gap-1.5 max-w-[85%] text-xs ${
                    msg.sender === 'user' ? 'items-end' : 'items-start'
                  }`}
                >
                  <div
                    className={`p-4 rounded-3xl border text-left leading-relaxed ${
                      msg.sender === 'user'
                        ? 'bg-primary text-white border-transparent shadow-xs rounded-tr-xs'
                        : msg.isError
                        ? 'bg-rose-50 border-rose-200 text-rose-700 rounded-tl-xs'
                        : 'bg-slate-50 border-slate-200/50 text-slate-700 rounded-tl-xs'
                    }`}
                  >
                    {msg.sender === 'user' ? (
                      <span className="whitespace-pre-wrap">{msg.text}</span>
                    ) : (
                      <FormattedBotMessage text={msg.text} />
                    )}

                    {msg.isError && msg.retryQuery && (
                      <button
                        onClick={() => handleRetry(msg)}
                        disabled={isTyping}
                        className="mt-3 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-[11px] font-bold transition-colors cursor-pointer disabled:opacity-50"
                      >
                        <RotateCcw className="h-3 w-3" />
                        Retry Question
                      </button>
                    )}

                    {/* LIVE DATA CARDS RENDERED FROM REAL BACKEND TELEMETRY */}
                    {msg.sender === 'bot' && msg.chartType === 'sales' && msg.chartData?.weekly_series && (
                      <div className="mt-4 p-3 bg-white border border-slate-100 rounded-2xl shadow-xs">
                        <span className="text-[10px] font-black text-slate-400 uppercase tracking-wider block mb-2 font-mono">
                          7-Day Revenue Trend (Live MongoDB)
                        </span>
                        {(() => {
                          const series = msg.chartData.weekly_series as Array<{ day: string; amount: number }>;
                          const maxAmt = Math.max(1, ...series.map((s) => s.amount));
                          return (
                            <div className="h-28 w-full flex items-end justify-between gap-2 pt-4 pb-2 border-b border-slate-100 px-2">
                              {series.map((d, i) => {
                                const heightPct = Math.max(8, Math.round((d.amount / maxAmt) * 100));
                                return (
                                  <div key={i} className="flex-1 flex flex-col items-center gap-1 group">
                                    <div
                                      className="w-6 bg-primary/20 group-hover:bg-primary border border-primary/30 rounded-t-lg transition-all relative flex justify-center"
                                      style={{ height: `${heightPct}%` }}
                                    >
                                      <span className="opacity-0 group-hover:opacity-100 absolute -top-7 bg-slate-900 text-white font-bold font-mono text-[9px] px-1.5 py-0.5 rounded-md whitespace-nowrap pointer-events-none">
                                        ₹{d.amount.toLocaleString('en-IN')}
                                      </span>
                                    </div>
                                    <span className="text-[9px] font-bold text-slate-400 font-mono">{d.day}</span>
                                  </div>
                                );
                              })}
                            </div>
                          );
                        })()}
                      </div>
                    )}

                    {msg.sender === 'bot' && msg.chartType === 'attendants' && msg.chartData?.attendants && (
                      <div className="mt-4 p-3 bg-white border border-slate-100 rounded-2xl shadow-xs w-full max-w-[320px]">
                        <span className="text-[10px] font-black text-slate-400 uppercase tracking-wider block mb-2.5 font-mono">
                          Attendant Sales Ranking
                        </span>
                        {(() => {
                          const list = msg.chartData.attendants as Array<{ name: string; volume_liters: number; revenue: number }>;
                          const maxRev = Math.max(1, ...list.map((a) => a.revenue));
                          return (
                            <div className="flex flex-col gap-2">
                              {list.map((att, i) => (
                                <div key={i} className="flex flex-col gap-1 text-[10px] font-medium text-slate-600">
                                  <div className="flex justify-between font-bold text-slate-700 gap-3">
                                    <span className="truncate">{i + 1}. {att.name}</span>
                                    <span className="font-mono text-slate-500 shrink-0">
                                      ₹{att.revenue.toLocaleString('en-IN')} ({att.volume_liters} L)
                                    </span>
                                  </div>
                                  <div className="h-1.5 w-full bg-slate-100 rounded-full overflow-hidden">
                                    <div
                                      className="h-full rounded-full bg-primary"
                                      style={{ width: `${Math.max(10, Math.round((att.revenue / maxRev) * 100))}%` }}
                                    />
                                  </div>
                                </div>
                              ))}
                            </div>
                          );
                        })()}
                      </div>
                    )}

                    {msg.sender === 'bot' && msg.chartType === 'inventory' && msg.chartData?.tanks && (
                      <div className="mt-4 p-3 bg-white border border-slate-100 rounded-2xl shadow-xs w-full max-w-[340px]">
                        <span className="text-[10px] font-black text-slate-400 uppercase tracking-wider block mb-2.5 font-mono">
                          Live Underground Tank Levels
                        </span>
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-[10px] font-semibold text-slate-600">
                          {(msg.chartData.tanks as Array<{ tank_number: string; fuel_type: string; fill_pct: number }>).map(
                            (tk, idx) => (
                              <div key={idx} className="flex flex-col items-center gap-1">
                                <span className="text-[9px] font-bold text-slate-500 truncate max-w-full">
                                  {tk.tank_number}
                                </span>
                                <div className="h-16 w-10 border border-slate-200 rounded-full relative overflow-hidden bg-slate-50 flex items-end justify-center">
                                  <div
                                    className={`w-full border-t relative ${
                                      tk.fill_pct < 30
                                        ? 'bg-rose-500/25 border-rose-500/50'
                                        : 'bg-primary/25 border-primary/50'
                                    }`}
                                    style={{ height: `${Math.min(100, Math.max(8, tk.fill_pct))}%` }}
                                  >
                                    <div className="absolute inset-0 flex items-center justify-center font-black font-mono text-[9px] text-slate-800">
                                      {tk.fill_pct}%
                                    </div>
                                  </div>
                                </div>
                                <span className="text-[8px] text-slate-400">{tk.fuel_type}</span>
                              </div>
                            )
                          )}
                        </div>
                      </div>
                    )}

                    {msg.sender === 'bot' && msg.chartType === 'credit' && msg.chartData?.items && (
                      <div className="mt-4 p-3 bg-white border border-slate-100 rounded-2xl shadow-xs w-full max-w-[320px]">
                        <span className="text-[10px] font-black text-slate-400 uppercase tracking-wider block mb-2.5 font-mono">
                          Pending Udhaar Balances
                        </span>
                        <div className="flex flex-col gap-2 text-[10px]">
                          {(msg.chartData.items as Array<{ name: string; outstanding: number; credit_limit: number }>).map(
                            (c, i) => (
                              <div
                                key={i}
                                className="flex justify-between items-center bg-slate-50 p-2 rounded-xl border border-slate-100 gap-2"
                              >
                                <span className="font-extrabold text-slate-700 truncate">{c.name}</span>
                                <span className="text-[10px] text-rose-600 font-bold font-mono shrink-0">
                                  ₹{c.outstanding.toLocaleString('en-IN')}
                                  {c.credit_limit > 0 ? ` / ₹${c.credit_limit.toLocaleString('en-IN')}` : ''}
                                </span>
                              </div>
                            )
                          )}
                        </div>
                      </div>
                    )}
                  </div>

                  <div className="flex items-center gap-2 text-[9px] text-slate-400 font-mono tracking-tight">
                    <span>{msg.createdAt}</span>
                    {msg.sender === 'bot' && msg.dataSource && msg.dataSource !== 'none' && (
                      <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">
                        {msg.dataSource === 'mongodb_live' ? 'live db' : msg.dataSource}
                      </span>
                    )}
                  </div>
                </div>

                {msg.sender === 'user' && (
                  <div className="h-8 w-8 rounded-xl bg-primary flex items-center justify-center text-white font-black text-xs shrink-0 select-none shadow-sm shadow-primary/20">
                    {userInitial}
                  </div>
                )}
              </div>
            ))}

            {isTyping && (
              <div className="flex items-start gap-3 justify-start">
                <div className="h-8 w-8 rounded-xl bg-orange-100 border border-orange-200 flex items-center justify-center text-primary shrink-0 animate-pulse">
                  <Bot className="h-4.5 w-4.5" />
                </div>
                <div className="bg-slate-50 border border-slate-200/50 p-4 rounded-3xl rounded-tl-xs flex items-center gap-1">
                  <span className="h-1.5 w-1.5 bg-slate-400 rounded-full animate-bounce" style={{ animationDelay: '0ms' }} />
                  <span className="h-1.5 w-1.5 bg-slate-400 rounded-full animate-bounce" style={{ animationDelay: '150ms' }} />
                  <span className="h-1.5 w-1.5 bg-slate-400 rounded-full animate-bounce" style={{ animationDelay: '300ms' }} />
                </div>
              </div>
            )}

            <div ref={chatEndRef} />
          </div>

          {/* Context-aware follow-ups or suggested queries row */}
          <div className="px-5 py-3 border-t border-slate-100 bg-slate-50/50 flex gap-2 overflow-x-auto select-none shrink-0 scrollbar-none">
            {latestFollowups && latestFollowups.length > 0
              ? latestFollowups.map((qText, idx) => (
                  <button
                    key={idx}
                    onClick={() => handleSendMessage(qText)}
                    disabled={isTyping}
                    className="flex items-center gap-1.5 bg-white border border-slate-200 hover:border-primary/50 text-[10px] font-bold text-slate-600 hover:text-primary rounded-xl px-3 py-1.5 shrink-0 transition-all shadow-2xs outline-none cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <Sparkles className="h-3 w-3 text-primary" />
                    {qText}
                  </button>
                ))
              : DEFAULT_SUGGESTIONS.map((sq, idx) => (
                  <button
                    key={idx}
                    onClick={() => handleSendMessage(sq.query)}
                    disabled={isTyping}
                    className="flex items-center gap-1.5 bg-white border border-slate-200 hover:border-primary/50 text-[10px] font-bold text-slate-600 hover:text-primary rounded-xl px-3 py-1.5 shrink-0 transition-all shadow-2xs outline-none cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {sq.icon}
                    {sq.label}
                  </button>
                ))}
          </div>

          {/* Input typing box */}
          <div className="p-4 border-t border-slate-100 bg-white flex gap-3 shrink-0 items-center">
            <input
              type="text"
              placeholder={`Ask FuelFlux Copilot about ${currentPumpName} or platform features...`}
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={isTyping}
              maxLength={1500}
              className="flex-grow rounded-xl bg-slate-50 border border-slate-200 pl-4 pr-3 py-3 text-xs font-semibold text-slate-700 outline-none transition-all placeholder:text-slate-400 focus:bg-white focus:border-primary focus:ring-4 focus:ring-primary/10 disabled:opacity-75"
            />

            <button
              onClick={() => handleSendMessage(inputText)}
              disabled={isTyping || !inputText.trim()}
              aria-label="Send message"
              className="h-10 w-10 rounded-xl bg-primary hover:bg-primary-hover text-white flex items-center justify-center shadow-md shadow-primary/20 hover:shadow-primary/30 transition-all outline-none cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Send className="h-4.5 w-4.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
