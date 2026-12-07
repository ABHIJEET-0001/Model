import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Wet-Stock ATG Tank Telemetry',
  description: 'Continuous underground storage tank dip levels, 15C density reconciliation, and automated wet-stock variance alarms.',
};

export default function WetStockTelemetryLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
