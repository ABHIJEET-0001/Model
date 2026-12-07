import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'About Us — Engineering & Mission',
  description: 'FuelFlux forecourt automation platform engineering, mission, architecture, and core enterprise leadership.',
};

export default function AboutLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
