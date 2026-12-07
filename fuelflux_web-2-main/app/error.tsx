'use client';

import React, { useEffect } from 'react';
import Link from 'next/link';
import { AlertTriangle, RotateCcw, Home } from 'lucide-react';

export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error('FuelFlux App Error Boundary caught:', error);
  }, [error]);

  return (
    <div className="min-h-screen bg-gradient-to-b from-orange-50/60 via-white to-white flex items-center justify-center p-6 text-slate-800">
      <div className="max-w-md w-full text-center space-y-6">
        <div className="inline-flex items-center justify-center h-16 w-16 rounded-2xl bg-red-500 shadow-xl shadow-red-200">
          <AlertTriangle className="h-8 w-8 text-white" />
        </div>
        <div className="space-y-2">
          <p className="text-xs font-bold text-red-600 uppercase tracking-widest">System Error</p>
          <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">Something went wrong</h1>
          <p className="text-sm text-slate-600 leading-relaxed">
            An unexpected error occurred while rendering this view. Our forecourt monitoring telemetry has logged this event.
          </p>
        </div>
        <div className="flex flex-col sm:flex-row items-center justify-center gap-3 pt-2">
          <button
            onClick={() => reset()}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-bold text-xs px-5 py-3 shadow-md shadow-orange-200 transition-all hover:-translate-y-0.5 cursor-pointer"
          >
            <RotateCcw className="h-4 w-4" />
            Try Again
          </button>
          <Link
            href="/"
            className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 hover:border-orange-300 text-slate-700 font-bold text-xs px-5 py-3 transition-all hover:-translate-y-0.5"
          >
            <Home className="h-4 w-4" />
            Home
          </Link>
        </div>
      </div>
    </div>
  );
}
