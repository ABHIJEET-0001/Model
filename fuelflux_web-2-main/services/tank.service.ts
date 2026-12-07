import { authService } from '@/services/auth.service';

export interface Tank {
    id: string;
    pump_id: string;
    tank_number: string;
    fuel_type: string;
    capacity_liters: number;
    current_level_liters: number;
    temperature: number | null;
    last_updated: string;
    last_reading_source: 'manual' | 'delivery' | string;
}

export interface TankReconciliation {
    id: string;
    tank_id: string;
    previous_level_liters: number;
    measured_level_liters: number;
    variance_liters: number;
    note: string | null;
    reading_source: string;
    created_at: string;
}

export interface TankDelivery {
    id: string;
    tank_id: string;
    quantity_liters: number;
    supplier_name: string;
    delivery_reference: string | null;
    vehicle_number: string | null;
    notes: string | null;
    created_at: string;
}

const api = () => authService.getApi();

export async function fetchTanks(pumpId: string): Promise<Tank[]> {
    const response = await api().get<Tank[]>(`/tank/list/${encodeURIComponent(pumpId)}`);
    return response.data;
}

export async function createTank(data: {
    pump_id: string;
    tank_number: string;
    fuel_type: string;
    capacity_liters: number;
    current_level_liters: number;
}): Promise<Tank> {
    const response = await api().post<Tank>('/tank/', data);
    return response.data;
}

export async function reconcileTankLevel(
    tankId: string,
    data: { measured_level_liters: number; note?: string }
): Promise<{ tank: Tank; reconciliation: Omit<TankReconciliation, 'tank_id'> }> {
    const response = await api().post(`/tank/${encodeURIComponent(tankId)}/reconcile`, data);
    return response.data;
}

export async function fetchTankReconciliations(tankId: string): Promise<TankReconciliation[]> {
    const response = await api().get<TankReconciliation[]>(
        `/tank/${encodeURIComponent(tankId)}/reconciliations`
    );
    return response.data;
}

export async function recordTankDelivery(
    tankId: string,
    data: {
        quantity_liters: number;
        supplier_name: string;
        delivery_reference?: string;
        vehicle_number?: string;
        notes?: string;
    }
): Promise<{ tank: Tank; delivery: Omit<TankDelivery, 'tank_id'> }> {
    const response = await api().post(`/tank/${encodeURIComponent(tankId)}/deliveries`, data);
    return response.data;
}

export async function fetchTankDeliveries(tankId: string): Promise<TankDelivery[]> {
    const response = await api().get<TankDelivery[]>(
        `/tank/${encodeURIComponent(tankId)}/deliveries`
    );
    return response.data;
}
