import Link from 'next/link';
import { ArrowLeft, Clock3, ShieldCheck } from 'lucide-react';

export function FeatureComingSoon({ publicPage = false }: { publicPage?: boolean }) {
  return (
    <section aria-labelledby="hydrotesting-coming-soon" className="flex min-h-[65vh] items-center justify-center px-4 py-12">
      <div className="w-full max-w-2xl rounded-[2rem] border border-orange-100 bg-gradient-to-br from-white via-orange-50/60 to-white p-8 sm:p-12 text-center shadow-lg shadow-orange-900/5">
        <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-2xl border border-orange-200 bg-orange-50 text-orange-600">
          <ShieldCheck className="h-8 w-8" aria-hidden="true" />
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-bold text-amber-800">
          <Clock3 className="h-3.5 w-3.5" aria-hidden="true" /> Coming Soon
        </span>
        <h1 id="hydrotesting-coming-soon" className="mt-5 text-2xl sm:text-3xl font-extrabold tracking-tight text-slate-900">Hydrotesting &amp; Safety</h1>
        <p className="mx-auto mt-4 max-w-md text-sm leading-relaxed text-slate-600">
          We’re preparing Hydrotesting &amp; Safety for launch. Cylinder testing, verification and safety tools are not available yet.
        </p>
        <Link href={publicPage ? '/' : '/dashboard'} className="mt-8 inline-flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-5 py-3 text-sm font-bold text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-4">
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> {publicPage ? 'Back to Home' : 'Back to Dashboard'}
        </Link>
      </div>
    </section>
  );
}
