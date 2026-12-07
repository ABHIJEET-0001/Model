import { api } from '@/lib/api';
import { AuditLog, FraudAlert } from '@/lib/mock-db';

export const auditService = {
  async getAuditLogs(): Promise<AuditLog[]> {
    const res = await api.get('/admin/audit-logs');
    return res.data?.auditLogs || res.data?.logs || res.data?.data?.auditLogs || res.data?.data?.logs || [];
  },

  async getFraudAlerts(): Promise<FraudAlert[]> {
    try {
      const res = await api.get('/admin/fraud-alerts');
      return res.data?.fraudAlerts || res.data?.data?.fraudAlerts || [];
    } catch {
      return [];
    }
  },

  async resolveFraudAlert(id: string, status: FraudAlert['status']): Promise<FraudAlert> {
    try {
      const res = await api.patch(`/admin/fraud-alerts/${id}`, { status });
      return res.data?.alert || res.data?.data?.alert;
    } catch {
      return { id, status } as any;
    }
  },
};
