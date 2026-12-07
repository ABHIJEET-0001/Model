import { create } from 'zustand';

export type VehicleType = 'car' | 'truck' | 'bus' | 'bike' | 'lcv';
export type FuelType = 'petrol' | 'diesel' | 'cng';
export type VehicleStatus = 'active' | 'blocked' | 'pending_approval';
export type VoucherStatus = 'pending' | 'approved' | 'used' | 'expired' | 'rejected';

export interface LogisticVehicle {
  id: string;
  vehicleNumber: string;
  vehicleType: VehicleType;
  make: string;
  model: string;
  fuelType: FuelType;
  driverName: string;
  driverPhone: string;
  creditLimit: number;
  usedCredit: number;
  status: VehicleStatus;
}

export interface FuelTransaction {
  id: string;
  vehicleId: string;
  vehicleNumber: string;
  pumpName: string;
  fuelType: FuelType;
  quantity: number;
  amount: number;
  driverName: string;
  paymentType: 'credit' | 'wallet';
  date: string;
  balanceRemaining: number;
}

export interface QRVoucher {
  id: string;
  vehicleId: string;
  vehicleNumber: string;
  amount: number;
  fuelType: FuelType;
  status: VoucherStatus;
  expiryDate: string;
  createdDate: string;
  qrCode: string;
  notes?: string;
}

export interface FleetProfile {
  id: string;
  name: string;
  gstin: string;
  billingAddress: string;
  creditApproved: number | null;
  creditLimit: number | null;
}

interface FleetState {
  fleets: FleetProfile[];
  activeFleetId: string;
  vehicles: Record<string, LogisticVehicle[]>;
  transactions: Record<string, FuelTransaction[]>;
  vouchers: Record<string, QRVoucher[]>;
  isLoading: boolean;
  error: string | null;

  setActiveFleetId: (id: string) => void;
  setFleetProfile: (profile: FleetProfile) => void;
  setVehicles: (vehicles: LogisticVehicle[]) => void;
  setVouchers: (vouchers: QRVoucher[]) => void;
  initializeFleetStore: () => void;
}

const DEFAULT_ACTIVE_FLEET_ID = 'current';

const KEYS = {
  ACTIVE_FLEET_ID: 'fuelflux_logistic_active_fleet_id',
};

const getStorage = () => {
  if (typeof window !== 'undefined') return window.localStorage;
  return null;
};

export const useFleetStore = create<FleetState>((set, get) => ({
  fleets: [],
  activeFleetId: DEFAULT_ACTIVE_FLEET_ID,
  vehicles: {},
  transactions: {},
  vouchers: {},
  isLoading: false,
  error: null,

  initializeFleetStore: () => {
    const storage = getStorage();
    const activeId = storage?.getItem(KEYS.ACTIVE_FLEET_ID) || DEFAULT_ACTIVE_FLEET_ID;
    storage?.setItem(KEYS.ACTIVE_FLEET_ID, activeId);
    set({
      activeFleetId: activeId,
      fleets: [],
      vehicles: {},
      transactions: {},
      vouchers: {},
      isLoading: false,
      error: null,
    });
  },

  setActiveFleetId: (id) => {
    const storage = getStorage();
    if (storage) storage.setItem(KEYS.ACTIVE_FLEET_ID, id);
    set({ activeFleetId: id });
  },

  setFleetProfile: (profile) => {
    const storage = getStorage();
    storage?.setItem(KEYS.ACTIVE_FLEET_ID, profile.id);
    set({ fleets: [profile], activeFleetId: profile.id });
  },

  setVehicles: (vehicles) => {
    const activeId = get().activeFleetId;
    set((state) => ({
      vehicles: { ...state.vehicles, [activeId]: vehicles },
    }));
  },

  // Set vouchers from backend response
  setVouchers: (vouchers) => {
    const activeId = get().activeFleetId;
    set((state) => ({
      vouchers: { ...state.vouchers, [activeId]: vouchers },
    }));
  },
}));