import { PublicNavbar } from '@/components/layouts/PublicNavbar';
import { PublicFooter } from '@/components/layouts/PublicFooter';
import { FeatureComingSoon } from '@/components/shared/FeatureComingSoon';

export default function HydrotestingSafetyPreviewPage() {
  return <><PublicNavbar /><main className="bg-white pt-20"><FeatureComingSoon publicPage /></main><PublicFooter /></>;
}
