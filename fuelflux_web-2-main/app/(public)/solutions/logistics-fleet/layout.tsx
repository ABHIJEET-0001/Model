import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Logistics & Fleet Fuel Portal',
  description: 'Enterprise transporter fleet management, credit wallet top-ups, refueling QR vouchers, and live billing statements.',
};

export default function LogisticsFleetLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
