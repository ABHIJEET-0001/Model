import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Super Admin Sign In (2FA) — FuelFlux',
  description: '2-Factor authenticated system administration console login.',
};

export default function AdminLoginLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
