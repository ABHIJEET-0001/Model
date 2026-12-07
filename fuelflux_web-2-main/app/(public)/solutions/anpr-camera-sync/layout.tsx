import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'ANPR Camera Sync & CNG Interlock',
  description: 'Automated vehicle number-plate recognition integrated with PESO CNG hydrotesting and B2B fleet credit verification.',
};

export default function AnprCameraSyncLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
