/**
 * Dedicated API client for the FuelFlux AI Copilot (/api/v1/copilot).
 * Uses COPILOT_API_BASE_URL (e.g. an HTTPS Ngrok tunnel during dev/testing) when
 * configured, or automatically falls back to the active backend API URL locally.
 */
import axios, { AxiosError } from 'axios';
import { getCopilotApiBaseUrl, isNgrokUrl } from '@/lib/api-config';
import { authService } from '@/services/auth.service';

export interface CopilotHistoryTurn {
  role: 'user' | 'assistant';
  content: string;
  topic?: string | null;
}

export interface CopilotPumpSummary {
  id: string;
  name: string;
  status: string;
  city?: string;
  state?: string;
}

export interface CopilotContextResponse {
  owner_name: string;
  pumps_count: number;
  focused_pump: CopilotPumpSummary | null;
  pumps: CopilotPumpSummary[];
  provider_mode: string;
  quick_stats: {
    pending_udhaar_amount: number;
    transactions_count: number;
    weekly_revenue: number;
    low_stock_alerts: number;
  };
  suggested_questions: string[];
}

export interface FrontendGeminiStatus {
  gemini_configured: boolean;
  model: string;
}

export interface CopilotChatResponse {
  reply: string;
  category: string;
  topic: string;
  is_followup: boolean;
  data_source: string;
  provider_mode: string;
  active_pump: CopilotPumpSummary | null;
  chart_type?: 'sales' | 'attendants' | 'inventory' | 'credit' | null;
  chart_data?: any;
  follow_up_suggestions: string[];
}

function getOwnerAccessToken(): string | null {
  return authService.getAccessToken();
}

const copilotAxios = axios.create({
  headers: { 'Content-Type': 'application/json' },
  timeout: 25000,
});

copilotAxios.interceptors.request.use((config) => {
  const baseUrl = getCopilotApiBaseUrl();
  config.baseURL = baseUrl;

  const token = getOwnerAccessToken();
  if (token && config.headers) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  if (isNgrokUrl(baseUrl) && config.headers) {
    config.headers['ngrok-skip-browser-warning'] = 'true';
  }
  return config;
});

copilotAxios.interceptors.response.use(
  (response) => response,
  async (error: AxiosError<any>) => {
    const originalRequest = error.config as any;

    if (error.response?.status === 401 && originalRequest && !originalRequest._retry) {
      originalRequest._retry = true;
      const refreshToken = authService.getRefreshToken();
      if (refreshToken && typeof window !== 'undefined') {
        try {
          const baseUrl = getCopilotApiBaseUrl();
          const refreshRes = await axios.post<{ accessToken?: string; refreshToken?: string }>(
            `${baseUrl}/auth/refresh`,
            { refreshToken },
            {
              headers: isNgrokUrl(baseUrl) ? { 'ngrok-skip-browser-warning': 'true' } : undefined,
              timeout: 15000,
            }
          );
          const nextAccess = refreshRes.data?.accessToken;
          if (nextAccess) {
            window.localStorage.setItem('fuelflux_accessToken', nextAccess);
            if (refreshRes.data?.refreshToken) {
              window.localStorage.setItem('fuelflux_refreshToken', refreshRes.data.refreshToken);
            }
            if (originalRequest.headers) {
              originalRequest.headers.Authorization = `Bearer ${nextAccess}`;
            }
            return copilotAxios(originalRequest);
          }
        } catch {
          // Fall through to structured 401 error
        }
      }
    }

    const detail = error.response?.data?.detail;
    if (error.response?.status === 401) {
      return Promise.reject(new Error('Your session expired. Please log in again to use AI Copilot.'));
    }
    if (error.response?.status === 403) {
      return Promise.reject(
        new Error(
          typeof detail === 'string'
            ? detail
            : 'Access denied. Pump Owner authorization is required for station telemetry.'
        )
      );
    }
    if (error.response?.status === 429) {
      return Promise.reject(
        new Error(typeof detail === 'string' ? detail : 'Too many Copilot requests. Please wait a moment and retry.')
      );
    }
    if (error.code === 'ECONNABORTED' || error.message?.toLowerCase().includes('timeout')) {
      const timeoutErr: any = new Error('Copilot request timed out. Please retry in a few seconds.');
      timeoutErr.isCopilotTransportError = true;
      return Promise.reject(timeoutErr);
    }
    if (error.code === 'ERR_NETWORK' || !error.response || error.response.status >= 502) {
      const target = getCopilotApiBaseUrl();
      const tunnelHint = isNgrokUrl(target)
        ? ' Check that your Ngrok tunnel (`ngrok http 8000`) and local FastAPI backend are running.'
        : ' Ensure the FuelFlux FastAPI backend is running on port 8000.';
      const netErr: any = new Error(`Unable to reach Copilot backend (${target}).${tunnelHint}`);
      netErr.isCopilotTransportError = true;
      return Promise.reject(netErr);
    }

    const msg =
      (typeof detail === 'string' ? detail : null) ||
      error.response?.data?.message ||
      error.message ||
      'Failed to reach FuelFlux AI Copilot.';
    return Promise.reject(new Error(msg));
  }
);

export const copilotService = {
  getEndpointBase(): string {
    return getCopilotApiBaseUrl();
  },

  async getFrontendGeminiStatus(): Promise<FrontendGeminiStatus> {
    try {
      const res = await axios.get<FrontendGeminiStatus>('/api/copilot/chat', { timeout: 5000 });
      return res.data;
    } catch {
      return { gemini_configured: false, model: 'gemini-2.5-flash' };
    }
  },

  async getContext(pumpId?: string): Promise<CopilotContextResponse> {
    const res = await copilotAxios.get<CopilotContextResponse>('/copilot/context', {
      params: pumpId ? { pump_id: pumpId } : undefined,
    });
    return res.data;
  },

  async sendMessage(params: {
    message: string;
    pump_id?: string;
    history?: CopilotHistoryTurn[];
  }): Promise<CopilotChatResponse> {
    try {
      const res = await copilotAxios.post<CopilotChatResponse>('/copilot/chat', {
        message: params.message,
        pump_id: params.pump_id || undefined,
        history: (params.history || []).slice(-10),
      });
      return res.data;
    } catch (err: any) {
      if (err?.isCopilotTransportError) {
        try {
          const token = getOwnerAccessToken();
          const fallbackRes = await axios.post<CopilotChatResponse>(
            '/api/copilot/chat',
            {
              message: params.message,
              history: (params.history || []).slice(-10),
            },
            {
              headers: token ? { Authorization: `Bearer ${token}` } : undefined,
              timeout: 25000,
            }
          );
          return fallbackRes.data;
        } catch {
          // Throw original backend transport error if server fallback also fails
        }
      }
      throw err;
    }
  },
};
