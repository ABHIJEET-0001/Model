import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Employee & Attendant Login — FuelFlux',
  description: 'Station attendant portal login for shift attendance, leave requests, and salary slips.',
};

export default function EmployeeLoginLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
