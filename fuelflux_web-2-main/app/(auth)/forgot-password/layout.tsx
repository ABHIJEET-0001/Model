import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Reset Password — FuelFlux',
  description: 'Reset your FuelFlux account password via OTP verification.',
};

export default function ForgotPasswordLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
