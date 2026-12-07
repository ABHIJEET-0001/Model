import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Create a FuelFlux Account',
  description: 'Register your fuel station, logistics fleet, or investor account with OTP verification and plan onboarding.',
};

export default function RegisterLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
