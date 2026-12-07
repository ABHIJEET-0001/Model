export const MONTHLY_PRICING = {
  core: 6000,
  allFeatures: 8000,
  companyFirstTier: 8000,
  companyAdditionalPump: 6000,
  companyFirstTierPumps: 20,
  gstRate: 18,
} as const;

export const ANNUAL_PRICING = {
  core: 64800,
  allFeatures: 86400,
  gstRate: 18,
} as const;

export function calculateAnnualSavings(monthlyBase: number, annualBase: number): number {
  return Math.max(0, Math.round((monthlyBase * 12 - annualBase) * 100) / 100);
}

export const formatInr = (amount: number): string =>
  `₹${amount.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;

export function calculateCompanyPricing(pumpCount: number) {
  if (!Number.isSafeInteger(pumpCount) || pumpCount < 1 || pumpCount > Math.floor(Number.MAX_SAFE_INTEGER / 1000000)) {
    throw new RangeError('Enter a positive whole number of pumps.');
  }
  const firstTierPumps = Math.min(pumpCount, MONTHLY_PRICING.companyFirstTierPumps);
  const additionalPumps = Math.max(0, pumpCount - MONTHLY_PRICING.companyFirstTierPumps);
  const firstTierSubtotal = firstTierPumps * MONTHLY_PRICING.companyFirstTier;
  const additionalSubtotal = additionalPumps * MONTHLY_PRICING.companyAdditionalPump;
  const subtotal = firstTierSubtotal + additionalSubtotal;
  const gst = Math.round(subtotal * MONTHLY_PRICING.gstRate) / 100;
  return { pumpCount, firstTierPumps, additionalPumps, firstTierSubtotal, additionalSubtotal, subtotal, gst, total: subtotal + gst };
}
