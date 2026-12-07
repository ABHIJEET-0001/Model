import { useInvestorStore, InvestorRevenueMonth } from '@/stores/investor.store';

export const revenueService = {
  /**
   * Get recorded revenue history for the assigned investor portfolio.
   */
  async getRevenueHistory(): Promise<InvestorRevenueMonth[]> {
    return useInvestorStore.getState().data?.revenue_history || [];
  }
};
