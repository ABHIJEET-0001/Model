import { create } from 'zustand';

export interface WalletTransaction {
  id: string;
  amount: number;
  processor: 'razorpay' | 'manual' | 'unknown';
  status: 'success' | 'failed' | 'processing';
  referenceId: string;
  date: string;
  paymentMethod: string;
}

export interface AutoRechargeConfig {
  enabled: boolean;
  threshold: number | null;
  rechargeAmount: number | null;
  paymentMethodId: string;
}

export interface FleetWallet {
  fleetId: string;
  balance: number;
  autoRecharge: AutoRechargeConfig | null;
  transactions: WalletTransaction[];
}

interface WalletState {
  wallets: Record<string, FleetWallet>;
  isLoading: boolean;
  error: string | null;
  initializeWalletStore: () => void;
}

export const useWalletStore = create<WalletState>((set) => ({
  wallets: {},
  isLoading: false,
  error: null,
  initializeWalletStore: () => set({ wallets: {} }),
}));
