import backendApi from '@/lib/backendApi';
import { useFleetStore, FuelTransaction } from '@/stores/fleet.store';

export const transactionsService = {
  /**
   * Get all fuel ledger transactions for the active fleet
   */
  async getTransactions(): Promise<FuelTransaction[]> {
    const { data } = await backendApi.get<FuelTransaction[]>('/logistic/transactions');
    const store = useFleetStore.getState();
    useFleetStore.setState({
      transactions: {
        ...store.transactions,
        [store.activeFleetId]: data
      }
    });
    return data;
  }
};
