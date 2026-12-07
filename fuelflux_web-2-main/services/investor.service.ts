import backendApi from '@/lib/backendApi';
import type {
  InvestorPortfolioData,
  InvestorReport,
  InvestorReportCategory,
} from '@/stores/investor.store';

export const investorService = {
  async getPortfolio(): Promise<InvestorPortfolioData> {
    const response = await backendApi.get<InvestorPortfolioData>('/investor/portfolio');
    return response.data;
  },

  async getReports(): Promise<InvestorReport[]> {
    const response = await backendApi.get<InvestorReport[]>('/investor/reports');
    return response.data;
  },

  async createReport(name: string, category: InvestorReportCategory): Promise<InvestorReport> {
    const response = await backendApi.post<InvestorReport>('/investor/reports', { name, category });
    return response.data;
  },

  async downloadReport(reportId: string): Promise<void> {
    const response = await backendApi.get<Blob>(`/investor/reports/${reportId}/download`, {
      responseType: 'blob',
    });
    const fileNameMatch = response.headers['content-disposition']?.match(/filename="?([^";]+)"?/i);
    const fileName = fileNameMatch?.[1] || `investor-report-${reportId}.csv`;
    const url = URL.createObjectURL(response.data);
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
};
