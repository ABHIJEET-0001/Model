import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Fuel Price & Margin Analytics',
  description: 'Daily station fuel pricing sync, weighted purchase margins, and P&L variance tracking in FuelFlux.',
};

export default function FuelPriceAnalyticsLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
