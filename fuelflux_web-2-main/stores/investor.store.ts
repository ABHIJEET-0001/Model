import { create } from 'zustand';
import { investorService } from '@/services/investor.service';

export type InvestorReportCategory = 'portfolio' | 'revenue';

export interface InvestorPortfolio {
  id: string | null;
  name: string;
  configured: boolean;
  assigned_pumps: number;
  active_pumps: number;
}

export interface InvestorSummary {
  revenue_last_30_days: number;
  previous_revenue_30_days: number;
  growth_percent: number | null;
  fuel_sold_liters_last_30_days: number;
  active_fleet_accounts: number;
  active_vehicles: number;
  outstanding_credit: number;
}

export interface InvestorPump {
  id: string;
  name: string;
  location: string;
  status: string;
  is_active: boolean;
  revenue_last_30_days: number;
  fuel_sold_liters_last_30_days: number;
  growth_percent: number | null;
  active_fleet_accounts: number;
}

export interface InvestorFleet {
  pump_id: string;
  pump_name: string;
  active_accounts: number;
  active_vehicles: number;
  monthly_credit_sales: number;
  credit_limit: number;
  outstanding_credit: number;
  credit_utilization: number | null;
}

export interface InvestorRevenueMonth {
  month: string;
  month_key: string;
  revenue: number;
  fuel_sold_liters: number;
}

export interface InvestorPortfolioData {
  portfolio: InvestorPortfolio;
  summary: InvestorSummary;
  pumps: InvestorPump[];
  fleets: InvestorFleet[];
  revenue_history: InvestorRevenueMonth[];
  alerts: string[];
  as_of: string;
}

export interface InvestorReport {
  id: string;
  name: string;
  category: InvestorReportCategory;
  created_date: string;
  file_name: string;
  file_size_bytes: number;
  status: 'available';
}

interface InvestorState {
  data: InvestorPortfolioData | null;
  reports: InvestorReport[];
  isLoading: boolean;
  isGenerating: boolean;
  error: string | null;
  initializeInvestorStore: () => Promise<void>;
  createReport: (category: InvestorReportCategory, name: string) => Promise<InvestorReport>;
  downloadReport: (reportId: string) => Promise<void>;
}

export const useInvestorStore = create<InvestorState>((set) => ({
  data: null,
  reports: [],
  isLoading: false,
  isGenerating: false,
  error: null,

  initializeInvestorStore: async () => {
    set({ isLoading: true, error: null });
    try {
      const [data, reports] = await Promise.all([
        investorService.getPortfolio(),
        investorService.getReports(),
      ]);
      set({ data, reports });
    } catch (error) {
      set({
        data: null,
        reports: [],
        error: error instanceof Error ? error.message : 'Could not load investor data.',
      });
    } finally {
      set({ isLoading: false });
    }
  },

  createReport: async (category, name) => {
    set({ isGenerating: true, error: null });
    try {
      const report = await investorService.createReport(name, category);
      set((state) => ({ reports: [report, ...state.reports] }));
      return report;
    } catch (error) {
      set({ error: error instanceof Error ? error.message : 'Could not generate the report.' });
      throw error;
    } finally {
      set({ isGenerating: false });
    }
  },

  downloadReport: (reportId) => investorService.downloadReport(reportId),
}));
