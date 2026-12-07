import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'API Reference & Forecourt SDK',
  description: 'FuelFlux developer APIs for PTS-2 dispenser controllers, ATG telemetry sensors, and transporter credit webhooks.',
};

export default function ApiDocsLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
