import backendApi from '@/lib/backendApi';
import { useFleetStore } from '@/stores/fleet.store';
import { useWalletStore, FleetWallet } from '@/stores/wallet.store';

export const walletService = {
  async getWallet(): Promise<FleetWallet> {
    const activeFleetId = useFleetStore.getState().activeFleetId;
    if (!activeFleetId) {
      throw new Error('Fleet profile has not loaded yet.');
    }

    const { data } = await backendApi.get<FleetWallet>('/logistic/wallet');
    const wallet = { ...data, fleetId: activeFleetId };
    const wallets = useWalletStore.getState().wallets;
    useWalletStore.setState({
      wallets: { ...wallets, [activeFleetId]: wallet },
    });
    return wallet;
  },
};
