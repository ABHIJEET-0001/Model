import { api } from '@/lib/api';
import { Pump } from '@/lib/mock-db';

export const approvalsService = {
  async getPendingApprovals(): Promise<Pump[]> {
    const res = await api.get('/admin/pumps');
    const pumps = res.data?.pumps || res.data?.data?.pumps || [];
    return pumps.filter((p: Pump) => p.status === 'pending' || p.status === 'under_review');
  },

  async approvePump(id: string, actionBy: string): Promise<Pump> {
    const res = await api.patch(`/admin/pumps/${id}/status`, { status: 'approved', actionBy });
    return res.data?.pump || res.data?.data?.pump;
  },

  async rejectPump(id: string, actionBy: string): Promise<Pump> {
    const res = await api.patch(`/admin/pumps/${id}/status`, { status: 'rejected', actionBy });
    return res.data?.pump || res.data?.data?.pump;
  },

  async requestReupload(id: string, actionBy: string): Promise<Pump> {
    const res = await api.patch(`/admin/pumps/${id}/status`, { status: 'under_review', actionBy });
    return res.data?.pump || res.data?.data?.pump;
  },
};
