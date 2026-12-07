import { useInvestorStore, InvestorFleet } from '@/stores/investor.store';

export const analyticsService = {
  /**
   * Get fleet accounts linked to the assigned investor portfolio.
   */
  async getFleetsBI(): Promise<InvestorFleet[]> {
    return useInvestorStore.getState().data?.fleets || [];
  }
};
