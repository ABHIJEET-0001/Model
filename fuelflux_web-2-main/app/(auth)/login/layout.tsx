import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Sign In to FuelFlux',
  description: 'Secure role-based login for Pump Owners, Logistics Fleets, and Venture Investors.',
};

export default function LoginLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
