import { authService } from '@/services/auth.service';

export interface HydrotestSummary {
  pump_id: string;
  totalVehicles: number;
  totalAssets: number;
  valid: number;
  dueSoon: number;
  overdue: number;
  failed: number;
  pending: number;
  noRecord: number;
  complianceRate: number;
}

export interface CngVehicleItem {
  id: string;
  pump_id: string;
  plateNumber: string;
  plateNumberNormalized: string;
  vehicleCategory: string;
  make?: string | null;
  model?: string | null;
  ownerName?: string | null;
  driverPhone?: string | null;
  notes?: string | null;
  active: boolean;
}

export interface CngAssetItem {
  id: string;
  pump_id: string;
  vehicleId: string;
  assetCode: string;
  assetType: string;
  serialNumber?: string | null;
  manufacturer?: string | null;
  installationDate?: string | null;
  computedStatus: string;
  latestTestDate?: string | null;
  latestNextDueDate?: string | null;
  latestResult?: string | null;
  vehiclePlate?: string | null;
  ownerName?: string | null;
}

export interface HydrotestRecordItem {
  id: string;
  pump_id: string;
  assetId: string;
  vehicleId: string;
  testDate: string;
  nextDueDate: string;
  performedBy: string;
  result: 'PASS' | 'FAIL' | 'PENDING';
  certificateReference?: string | null;
  notes?: string | null;
  computedStatus: string;
  assetCode?: string | null;
  vehiclePlate?: string | null;
  ownerName?: string | null;
  createdAt?: string | null;
}

export interface InterlockResult {
  id?: string;
  found?: boolean;
  detected: boolean;
  plate: string | null;
  confidence?: number | null;
  decision?: string | null;
  hydrotestStatus?: string;
  fuelingEligibility?: string;
  explanation?: string;
  message?: string;
  engine?: string;
  scannerAvailable?: boolean;
  vehicle?: CngVehicleItem | null;
  assets?: Array<{
    assetId: string;
    assetCode: string;
    assetType?: string;
    serialNumber?: string | null;
    status: string;
    test?: Record<string, string | null> | null;
  }>;
}

export interface RecentHydroCheckItem {
  id: string;
  vehicle_plate: string;
  status: string;
  decision: string;
  hydrotestStatus: string;
  fuelingEligibility: string;
  explanation: string;
  source: string;
  checked_at?: string | null;
  confidence?: number | null;
}

const api = () => authService.getApi();

export const hydrotestingService = {
  async getSummary(pumpId: string): Promise<HydrotestSummary> {
    const res = await api().get<HydrotestSummary>('/hydrotesting/summary', { params: { pump_id: pumpId } });
    return res.data;
  },

  async getVehicles(pumpId: string, q?: string): Promise<CngVehicleItem[]> {
    const res = await api().get<{ items: CngVehicleItem[] }>('/hydrotesting/vehicles', {
      params: { pump_id: pumpId, ...(q ? { q } : {}) },
    });
    return res.data.items || [];
  },

  async createVehicle(payload: {
    pump_id: string;
    plateNumber: string;
    vehicleCategory: string;
    make?: string;
    model?: string;
    ownerName?: string;
    driverPhone?: string;
  }): Promise<CngVehicleItem> {
    const res = await api().post<CngVehicleItem>('/hydrotesting/vehicles', payload);
    return res.data;
  },

  async deleteVehicle(vehicleId: string, pumpId: string): Promise<void> {
    await api().delete(`/hydrotesting/vehicles/${vehicleId}`, { params: { pump_id: pumpId } });
  },

  async getAssets(pumpId: string, q?: string, statusFilter?: string): Promise<CngAssetItem[]> {
    const res = await api().get<{ items: CngAssetItem[] }>('/hydrotesting/assets', {
      params: {
        pump_id: pumpId,
        ...(q ? { q } : {}),
        ...(statusFilter && statusFilter !== 'ALL' ? { status: statusFilter } : {}),
      },
    });
    return res.data.items || [];
  },

  async createAsset(payload: {
    pump_id: string;
    vehicleId: string;
    assetCode: string;
    assetType: string;
    serialNumber?: string;
    manufacturer?: string;
    installationDate?: string;
  }): Promise<CngAssetItem> {
    const res = await api().post<CngAssetItem>('/hydrotesting/assets', payload);
    return res.data;
  },

  async deleteAsset(assetId: string, pumpId: string): Promise<void> {
    await api().delete(`/hydrotesting/assets/${assetId}`, { params: { pump_id: pumpId } });
  },

  async getRecords(pumpId: string, q?: string, resultFilter?: string): Promise<HydrotestRecordItem[]> {
    const res = await api().get<{ items: HydrotestRecordItem[] }>('/hydrotesting/records', {
      params: {
        pump_id: pumpId,
        ...(q ? { q } : {}),
        ...(resultFilter && resultFilter !== 'ALL' ? { result: resultFilter } : {}),
      },
    });
    return res.data.items || [];
  },

  async createRecord(payload: {
    pump_id: string;
    assetId: string;
    testDate: string;
    nextDueDate: string;
    performedBy: string;
    result: 'PASS' | 'FAIL' | 'PENDING';
    certificateReference?: string;
    notes?: string;
  }): Promise<HydrotestRecordItem> {
    const res = await api().post<HydrotestRecordItem>('/hydrotesting/records', payload);
    return res.data;
  },

  async updateRecord(
    recordId: string,
    pumpId: string,
    payload: {
      testDate?: string;
      nextDueDate?: string;
      performedBy?: string;
      result?: 'PASS' | 'FAIL' | 'PENDING';
      certificateReference?: string;
      notes?: string;
    }
  ): Promise<HydrotestRecordItem> {
    const res = await api().patch<HydrotestRecordItem>(`/hydrotesting/records/${recordId}`, payload, {
      params: { pump_id: pumpId },
    });
    return res.data;
  },

  async deleteRecord(recordId: string, pumpId: string): Promise<void> {
    await api().delete(`/hydrotesting/records/${recordId}`, { params: { pump_id: pumpId } });
  },

  async lookupPlate(pumpId: string, plate: string): Promise<InterlockResult> {
    const res = await api().get<InterlockResult>('/hydrotesting/lookup', {
      params: { pump_id: pumpId, plate },
    });
    return res.data;
  },

  async verifyPlateOverride(payload: {
    pump_id: string;
    plate: string;
    confidence?: number;
    operatorConfirmed: boolean;
    reviewReason?: string;
  }): Promise<InterlockResult> {
    const res = await api().post<InterlockResult>('/hydrotesting/verify-plate', payload);
    return res.data;
  },

  async scanLiveFrame(pumpId: string, imageB64: string): Promise<InterlockResult> {
    const res = await api().post<InterlockResult>('/hydrotesting/scan/live-frame', {
      pump_id: pumpId,
      image: imageB64,
    });
    return res.data;
  },

  async scanUploadedFile(pumpId: string, file: File | null, plateHint?: string): Promise<InterlockResult> {
    const form = new FormData();
    form.append('pump_id', pumpId);
    if (plateHint) form.append('plate_hint', plateHint);
    if (file) form.append('file', file);
    const res = await api().post<InterlockResult>('/hydrotesting/scan/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return res.data;
  },

  async getRecentChecks(pumpId: string): Promise<RecentHydroCheckItem[]> {
    const res = await api().get<{ recent_checks: RecentHydroCheckItem[] }>(`/hydrotesting/recent-checks/${pumpId}`);
    return res.data.recent_checks || [];
  },
};
