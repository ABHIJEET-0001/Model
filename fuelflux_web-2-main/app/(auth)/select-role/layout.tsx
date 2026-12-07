import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Select Portal — FuelFlux',
  description: 'Choose your authorized workspace portal in FuelFlux.',
};

export default function SelectRoleLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
