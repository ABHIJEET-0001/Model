import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Shift Attendance & Attendant Payroll',
  description: 'Nozzle-wise shift handover reconciliation, attendant attendance sheets, leave workflow, and salary slip management.',
};

export default function ShiftAttendanceLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
