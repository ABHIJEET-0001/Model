'use client';

import React, { useId, useState } from 'react';
import { ArrowUpRight, Building2, Mail } from 'lucide-react';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { calculateCompanyPricing, formatInr, MONTHLY_PRICING } from '@/lib/pricing';

export function CompanyPricing({ showContactSales = true }: { showContactSales?: boolean }) {
  const { t } = useLanguage();
  const inputId = useId();
  const [pumpCount, setPumpCount] = useState('20');
  let quote: ReturnType<typeof calculateCompanyPricing> | null = null;
  try {
    quote = calculateCompanyPricing(Number(pumpCount));
  } catch {
    // Keep the input editable while an empty or invalid count is being corrected.
  }

  return (
    <section aria-labelledby={`${inputId}-title`} className="overflow-hidden rounded-3xl border border-orange-200 bg-white text-left shadow-xl shadow-orange-950/5">
      <div className={showContactSales ? 'grid lg:grid-cols-[minmax(0,1fr)_19rem]' : ''}>
        <div className="min-w-0 p-6 sm:p-8">
          <div className="mb-7">
            <div className="flex items-start gap-3">
              <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl border border-orange-100 bg-orange-50 text-orange-600">
                <Building2 className="h-5 w-5" aria-hidden="true" />
              </span>
              <div>
                <h3 id={`${inputId}-title`} className="text-xl sm:text-2xl font-extrabold tracking-tight text-slate-900">{t('companyPricingTitle')}</h3>
                <p className="mt-2 text-sm text-slate-600 leading-relaxed">{t('companyPricingSubtitle')}</p>
              </div>
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-4">
            <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-5 sm:p-6">
              <p className="text-xs font-bold text-slate-600">{t('companyFirstTierLabel')}</p>
              <p className="mt-3 text-3xl font-extrabold tracking-tight text-slate-900">{formatInr(MONTHLY_PRICING.companyFirstTier)}</p>
              <p className="mt-1 text-xs font-medium text-slate-500">{t('companyPerPumpMonth')}</p>
            </div>
            <div className="rounded-2xl border border-orange-200 bg-gradient-to-br from-orange-50 to-amber-50/60 p-5 sm:p-6">
              <p className="text-xs font-bold text-orange-800">{t('companyAdditionalLabel')}</p>
              <p className="mt-3 text-3xl font-extrabold tracking-tight text-orange-700">{formatInr(MONTHLY_PRICING.companyAdditionalPump)}</p>
              <p className="mt-1 text-xs font-medium text-slate-500">{t('companyPerPumpMonth')}</p>
            </div>
          </div>

          <div className="mt-5 rounded-2xl border border-slate-200/80 p-5">
            <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-5">
              <div>
                <label htmlFor={inputId} className="block text-xs font-bold text-slate-700 mb-2">{t('companyPumpCount')}</label>
                <input id={inputId} type="number" min="1" step="1" inputMode="numeric" value={pumpCount} onChange={(event) => setPumpCount(event.target.value)} aria-invalid={!quote} aria-describedby={`${inputId}-note`} className="w-full sm:w-36 rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-bold text-slate-900 focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/15" />
              </div>
              <div className="sm:text-right" aria-live="polite" aria-atomic="true">
                <p className="text-xs font-bold text-slate-500">{t('companyMonthlyTotal')}</p>
                <p className="mt-1 text-3xl font-extrabold tracking-tight text-slate-900">{quote ? formatInr(quote.total) : '—'}</p>
                {quote && <p className="mt-1 text-xs text-slate-500">{formatInr(quote.subtotal)} + {MONTHLY_PRICING.gstRate}% GST ({formatInr(quote.gst)})</p>}
              </div>
            </div>
            <p id={`${inputId}-note`} className={`mt-4 text-xs leading-relaxed ${quote ? 'text-slate-500' : 'text-rose-600'}`}>
              {quote
                ? `${quote.firstTierPumps} × ${formatInr(MONTHLY_PRICING.companyFirstTier)}${quote.additionalPumps ? ` + ${quote.additionalPumps} × ${formatInr(MONTHLY_PRICING.companyAdditionalPump)}` : ''}. ${t('companyInfrastructureNote')}`
                : t('companyInvalidPumpCount')}
            </p>
          </div>
        </div>

        {showContactSales && (
          <aside className="relative flex min-w-0 flex-col justify-center gap-6 overflow-hidden border-t border-orange-200 bg-gradient-to-br from-orange-50 via-orange-50 to-amber-100/60 p-6 sm:p-8 lg:border-l lg:border-t-0">
            <span className="flex h-12 w-12 items-center justify-center rounded-2xl border border-orange-200 bg-white text-orange-700 shadow-sm">
              <Mail className="h-5 w-5" aria-hidden="true" />
            </span>
            <div>
              <h4 className="text-xl font-extrabold leading-snug tracking-tight text-slate-900">{t('companyContactTitle')}</h4>
              <p className="mt-3 text-sm leading-relaxed text-slate-600">{t('companyContactDescription')}</p>
            </div>
            <a href="mailto:marketing@fuelflux.in" className="group flex min-w-0 flex-col gap-2 rounded-2xl bg-orange-700 p-4 text-white shadow-lg shadow-orange-700/15 transition-colors hover:bg-orange-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-orange-700 focus-visible:ring-offset-4 focus-visible:ring-offset-orange-50">
              <span className="flex items-center justify-between gap-2 text-xs font-bold">
                {t('companyPricingCta')}
                <ArrowUpRight className="h-4 w-4 shrink-0 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5 motion-reduce:transform-none" aria-hidden="true" />
              </span>
              <span className="break-all text-sm font-semibold">marketing@fuelflux.in</span>
            </a>
          </aside>
        )}
      </div>
    </section>
  );
}
