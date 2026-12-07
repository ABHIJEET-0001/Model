import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Company Support & Sales Inquiry',
  description: 'Contact FuelFlux for Company pricing, infrastructure quotes, and product support.',
};

export default function SupportLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
