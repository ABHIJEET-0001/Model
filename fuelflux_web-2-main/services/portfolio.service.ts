import { useInvestorStore, InvestorPump } from '@/stores/investor.store';

export const portfolioService = {
  /**
   * Get station statistics for the assigned investor portfolio.
   */
  async getPumpsPerformance(): Promise<InvestorPump[]> {
    return useInvestorStore.getState().data?.pumps || [];
  }
};
