import backendApi from '@/lib/backendApi';

export interface MonitoredEmployee {
  attendant_id: string;
  employee_id: string;
  name: string;
  shift: string | null;
  pump_id: string;
  pump_name: string;
  radius: number;
  gps_configured: boolean;
  inside: boolean | null;
  distance: number | null;
  minutes: number | null;
  prediction: string | null;
  confidence: number | null;
  action: string | null;
  source: string | null;
  warnings: number;
  color: 'green' | 'yellow' | 'red';
  attendance: string | null;
}

export interface PendingReviewItem {
  incident_id: string;
  attendant_id: string;
  employee_code: string;
  employee_name: string;
  started: string;
  outcome: string;
  explanation: string | null;
  has_snapshot: boolean;
}

export interface MonitoringSummary {
  mode: string;
  service_reachable: boolean;
  is_admin: boolean;
  total: number;
  inside: number;
  outside: number;
  warning1: number;
  warning2: number;
  absent: number;
  pending_reviews: PendingReviewItem[];
  employees: MonitoredEmployee[];
}

export interface EmployeeWarningItem {
  warning_id: string;
  incident_id: string;
  level: number | string;
  status: string;
  timestamp: string;
  reversed_by?: string | null;
}

export interface EmployeeIncidentItem {
  incident_id: string;
  started: string;
  ended: string | null;
  outcome: string | null;
  explanation: string | null;
  review: {
    decision: string;
    note: string;
    manager_id: string;
    timestamp: string | null;
  } | null;
}

export interface MonitoringAttendanceItem {
  id: string;
  date: string;
  status: string | null;
  raw_status: string;
  superseded: boolean;
  source: string | null;
  incident_id: string | null;
  updated_by: string | null;
  note: string | null;
  timestamp: string;
}

export const monitoringService = {
  async getSummary(pumpId?: string): Promise<MonitoringSummary> {
    const res = await backendApi.get<MonitoringSummary>('/monitoring/summary', {
      params: pumpId ? { pump_id: pumpId } : undefined,
    });
    return res.data;
  },

  async sendLocation(payload: {
    attendant_id: string;
    latitude?: number;
    longitude?: number;
    distance_m?: number;
    gps_accuracy?: number;
    timestamp?: string;
  }) {
    const res = await backendApi.post('/monitoring/location', payload);
    return res.data;
  },

  async getEmployeeWarnings(attendantId: string): Promise<{
    attendant_id: string;
    employee_id: string;
    warnings: EmployeeWarningItem[];
    incidents: EmployeeIncidentItem[];
  }> {
    const res = await backendApi.get(`/monitoring/employee/${attendantId}/warnings`);
    return res.data;
  },

  async getEmployeeAttendance(attendantId: string): Promise<{
    attendant_id: string;
    employee_id: string;
    records: MonitoringAttendanceItem[];
  }> {
    const res = await backendApi.get(`/monitoring/employee/${attendantId}/attendance`);
    return res.data;
  },

  async reviewIncident(
    attendantId: string,
    incidentId: string,
    decision: 'approve_exception' | 'uphold',
    note = ''
  ) {
    const res = await backendApi.post(`/monitoring/employee/${attendantId}/review`, {
      incident_id: incidentId,
      decision,
      note,
    });
    return res.data;
  },

  async grantBreak(attendantId: string, minutes: number) {
    const res = await backendApi.post(`/monitoring/employee/${attendantId}/break`, { minutes });
    return res.data;
  },

  async submitExplanation(attendantId: string, incidentId: string, text: string) {
    const res = await backendApi.post(`/monitoring/employee/${attendantId}/explanation`, {
      incident_id: incidentId,
      text,
    });
    return res.data;
  },

  async adminSetAttendance(
    attendantId: string,
    date: string,
    status: 'Present' | 'Absent',
    note = ''
  ) {
    const res = await backendApi.post(`/monitoring/admin/attendance/${attendantId}`, {
      date,
      status,
      note,
    });
    return res.data;
  },
};
