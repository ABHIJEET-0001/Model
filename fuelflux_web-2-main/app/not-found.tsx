import Link from 'next/link';
import { Fuel, ArrowLeft } from 'lucide-react';

export default function NotFound() {
  return (
    <div className="min-h-screen bg-gradient-to-b from-orange-50/60 via-white to-white flex items-center justify-center p-6 text-slate-800">
      <div className="max-w-md w-full text-center space-y-6">
        <div className="inline-flex items-center justify-center h-16 w-16 rounded-2xl bg-orange-500 shadow-xl shadow-orange-200">
          <Fuel className="h-8 w-8 text-white" />
        </div>
        <div className="space-y-2">
          <p className="text-xs font-bold text-orange-600 uppercase tracking-widest">404 Error</p>
          <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">Page Not Found</h1>
          <p className="text-sm text-slate-600 leading-relaxed">
            The page or forecourt resource you are looking for has been moved, archived, or is temporarily unavailable.
          </p>
        </div>
        <div className="pt-2">
          <Link
            href="/"
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-bold text-xs px-6 py-3 shadow-md shadow-orange-200 transition-all hover:-translate-y-0.5"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to FuelFlux Home
          </Link>
        </div>
      </div>
    </div>
  );
}
