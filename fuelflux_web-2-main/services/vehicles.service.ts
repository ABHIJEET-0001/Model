/**
 * vehicles.service.ts — REAL BACKEND CONNECTED
 * Endpoints: GET/POST /api/v1/logistic/vehicles
 */

import backendApi from '@/lib/backendApi';
import { useFleetStore, LogisticVehicle } from '@/stores/fleet.store';

export interface BackendVehicle {
  id: string;
  vehicle_plate: string;
  vehicle_type: string;
  make_model: string | null;
  fuel_type: string;
  driver_name: string | null;
  driver_phone: string | null;
  credit_limit: number;
  outstanding_amount: number;
  is_active: boolean;
  partner_id: string;
  created_at: string;
}

function toLogisticVehicle(v: BackendVehicle): LogisticVehicle {
  const parts = (v.make_model || '').split(' ');
  const make = parts[0] || '';
  const model = parts.slice(1).join(' ') || '';
  return {
    id: v.id,
    vehicleNumber: v.vehicle_plate,
    vehicleType: (v.vehicle_type?.toLowerCase() as any) || 'truck',
    make,
    model,
    fuelType: (v.fuel_type?.toLowerCase() as any) || 'diesel',
    driverName: v.driver_name || 'N/A',
    driverPhone: v.driver_phone || '',
    creditLimit: v.credit_limit,
    usedCredit: v.outstanding_amount,
    status: v.is_active ? 'active' : 'blocked',
  };
}

export const vehiclesService = {
  async getVehicles(): Promise<LogisticVehicle[]> {
    const { data } = await backendApi.get<BackendVehicle[]>('/logistic/vehicles');
    const formatted = data.map(toLogisticVehicle);
    useFleetStore.getState().setVehicles(formatted);
    return formatted;
  },

  async registerVehicle(
    vehicleData: Omit<LogisticVehicle, 'id' | 'status' | 'usedCredit'>
  ): Promise<LogisticVehicle> {
    const payload = {
      vehicle_plate: vehicleData.vehicleNumber,
      vehicle_type: vehicleData.vehicleType,
      make_model: `${vehicleData.make} ${vehicleData.model}`.trim(),
      fuel_type: vehicleData.fuelType,
      driver_name: vehicleData.driverName,
      driver_phone: vehicleData.driverPhone,
      credit_limit: vehicleData.creditLimit,
    };
    const { data } = await backendApi.post<BackendVehicle>('/logistic/vehicles', payload);
    const vehicle = toLogisticVehicle(data);
    const store = useFleetStore.getState();
    store.setVehicles([...(store.vehicles[store.activeFleetId] || []), vehicle]);
    return vehicle;
  },
};