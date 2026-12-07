import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: {
    default: "FuelFlux — Enterprise Forecourt & Fuel Management",
    template: "%s | FuelFlux",
  },
  description: "Next-generation fuel station management platform. Forecourt telemetry, ANPR dispenser synchronization, real-time credit ledger, and fuel logistics.",
};

export default function PublicLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <>{children}</>;
}
