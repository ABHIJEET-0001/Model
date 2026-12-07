import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Dispenser CRM & Udhaar Khata',
  description: 'Digitized fuel dispenser point-of-sale, fleet KYC contracts, slip books, and automated cycle billing.',
};

export default function DispenserCrmLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
