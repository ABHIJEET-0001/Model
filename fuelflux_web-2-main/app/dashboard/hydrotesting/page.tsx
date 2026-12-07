'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ShieldCheck,
  Search,
  CheckCircle2,
  AlertTriangle,
  Clock,
  Plus,
  Camera,
  Upload,
  RefreshCw,
  Trash2,
  Edit3,
  Car,
  Cylinder,
  FileCheck2,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import { usePumpStore } from '@/stores/pumps.store';
import {
  hydrotestingService,
  HydrotestSummary,
  HydrotestRecordItem,
  CngAssetItem,
  CngVehicleItem,
  InterlockResult,
  RecentHydroCheckItem,
} from '@/services/hydrotesting.service';
import { Modal } from '@/components/ui/Modal';
import { Button } from '@/components/ui/Button';
import { toast } from '@/components/feedback/Toast';
import { FeatureComingSoon } from '@/components/shared/FeatureComingSoon';
import { HYDROTESTING_LAUNCHED } from '@/lib/featureAvailability';

type ActiveTab = 'records' | 'assets' | 'vehicles' | 'checks';

const STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  VALID: { label: 'VALID', cls: 'bg-emerald-50 border-emerald-200 text-emerald-700' },
  DUE_SOON: { label: 'DUE SOON', cls: 'bg-amber-50 border-amber-200 text-amber-700' },
  OVERDUE: { label: 'OVERDUE', cls: 'bg-rose-50 border-rose-200 text-rose-700' },
  FAILED: { label: 'FAILED', cls: 'bg-rose-50 border-rose-200 text-rose-700' },
  PENDING: { label: 'PENDING', cls: 'bg-sky-50 border-sky-200 text-sky-700' },
  NO_RECORD: { label: 'NO RECORD', cls: 'bg-slate-100 border-slate-200 text-slate-600' },
  PASS: { label: 'PASS', cls: 'bg-emerald-50 border-emerald-200 text-emerald-700' },
  FAIL: { label: 'FAIL', cls: 'bg-rose-50 border-rose-200 text-rose-700' },
};

function StatusBadge({ status }: { status: string }) {
  const cfg = STATUS_BADGES[status] || { label: status, cls: 'bg-slate-100 border-slate-200 text-slate-600' };
  return (
    <span className={`px-2.5 py-1 border font-extrabold text-[10px] rounded-lg inline-block ${cfg.cls}`}>
      {cfg.label}
    </span>
  );
}

export default function HydrotestingPage() {
  // Original active screen is paused; retain it below for launch.
  // return <HydrotestingWorkspace />;
  return HYDROTESTING_LAUNCHED ? <HydrotestingWorkspace /> : <FeatureComingSoon />;
}

function HydrotestingWorkspace() {
  const { selectedPump, initializePumps } = usePumpStore();
  const pumpId = selectedPump?.id || '';

  const [tab, setTab] = useState<ActiveTab>('records');
  const [searchQuery, setSearchQuery] = useState('');
  const [resultFilter, setResultFilter] = useState('ALL');
  const [assetStatusFilter, setAssetStatusFilter] = useState('ALL');

  const [summary, setSummary] = useState<HydrotestSummary | null>(null);
  const [records, setRecords] = useState<HydrotestRecordItem[]>([]);
  const [assets, setAssets] = useState<CngAssetItem[]>([]);
  const [vehicles, setVehicles] = useState<CngVehicleItem[]>([]);
  const [recentChecks, setRecentChecks] = useState<RecentHydroCheckItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Plate lookup & live scanner state
  const [plateInput, setPlateInput] = useState('');
  const [checkingPlate, setCheckingPlate] = useState(false);
  const [verdict, setVerdict] = useState<InterlockResult | null>(null);
  const [cameraOpen, setCameraOpen] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [uploadFile, setUploadFile] = useState<File | null>(null);

  // Modals
  const [addRecordModal, setAddRecordModal] = useState(false);
  const [editRecord, setEditRecord] = useState<HydrotestRecordItem | null>(null);
  const [addAssetModal, setAddAssetModal] = useState(false);
  const [addVehicleModal, setAddVehicleModal] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<{ kind: 'record' | 'asset' | 'vehicle'; id: string; label: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Forms
  const [recForm, setRecForm] = useState({
    assetId: '',
    testDate: new Date().toISOString().slice(0, 10),
    nextDueDate: '',
    performedBy: '',
    result: 'PASS' as 'PASS' | 'FAIL' | 'PENDING',
    certificateReference: '',
    notes: '',
  });
  const [assetForm, setAssetForm] = useState({
    vehicleId: '',
    assetCode: '',
    assetType: 'CNG_CYLINDER',
    serialNumber: '',
    manufacturer: '',
    installationDate: '',
  });
  const [vehForm, setVehForm] = useState({
    plateNumber: '',
    vehicleCategory: 'CNG_CAR',
    make: '',
    model: '',
    ownerName: '',
    driverPhone: '',
  });

  useEffect(() => {
    initializePumps();
  }, [initializePumps]);

  const stopCamera = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setCameraOpen(false);
  }, []);

  useEffect(() => {
    return () => stopCamera();
  }, [stopCamera]);

  const loadData = useCallback(async () => {
    if (!pumpId) {
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    setLoadError(null);
    try {
      const [sumRes, recRes, astRes, vehRes, chkRes] = await Promise.all([
        hydrotestingService.getSummary(pumpId),
        hydrotestingService.getRecords(pumpId, searchQuery || undefined, resultFilter),
        hydrotestingService.getAssets(pumpId, searchQuery || undefined, assetStatusFilter),
        hydrotestingService.getVehicles(pumpId, searchQuery || undefined),
        hydrotestingService.getRecentChecks(pumpId),
      ]);
      setSummary(sumRes);
      setRecords(recRes);
      setAssets(astRes);
      setVehicles(vehRes);
      setRecentChecks(chkRes);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load hydrotesting data';
      setLoadError(msg);
      toast.error(msg);
    } finally {
      setIsLoading(false);
    }
  }, [pumpId, searchQuery, resultFilter, assetStatusFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleLookupPlate = async (plateToCheck?: string) => {
    const query = (plateToCheck ?? plateInput).trim();
    if (!pumpId || !query) {
      toast.error('Enter a vehicle registration number to check.');
      return;
    }
    setPlateInput(query.toUpperCase());
    setCheckingPlate(true);
    try {
      const res = await hydrotestingService.lookupPlate(pumpId, query);
      setVerdict(res);
      await loadData();
      if (res.decision === 'DISPENSING_ALLOWED') {
        toast.success(`Interlock OPEN: ${res.plate} verified.`);
      } else {
        toast.error(`Interlock HELD / BLOCKED: ${res.decision}`);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Lookup failed');
    } finally {
      setCheckingPlate(false);
    }
  };

  const handleStartCamera = async () => {
    try {
      const media = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      streamRef.current = media;
      setCameraOpen(true);
      setTimeout(() => {
        if (videoRef.current) videoRef.current.srcObject = media;
      }, 50);
    } catch {
      toast.error('Camera permission denied or no webcam found.');
    }
  };

  const handleCaptureFrame = async () => {
    if (!videoRef.current || !pumpId) return;
    const canvas = document.createElement('canvas');
    canvas.width = videoRef.current.videoWidth || 640;
    canvas.height = videoRef.current.videoHeight || 480;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.drawImage(videoRef.current, 0, 0, canvas.width, canvas.height);
    const dataUrl = canvas.toDataURL('image/jpeg', 0.85);
    setCheckingPlate(true);
    try {
      const res = await hydrotestingService.scanLiveFrame(pumpId, dataUrl);
      if (!res.detected) {
        toast.info(res.message || 'No plate recognized cleanly in frame. Try manual lookup.');
      } else {
        setVerdict(res);
        setPlateInput(res.plate || '');
        await loadData();
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Live camera scan failed');
    } finally {
      setCheckingPlate(false);
    }
  };

  const handleUploadScan = async () => {
    if (!pumpId || (!uploadFile && !plateInput.trim())) {
      toast.error('Select a vehicle photo/video or enter plate hint first.');
      return;
    }
    setCheckingPlate(true);
    try {
      const res = await hydrotestingService.scanUploadedFile(pumpId, uploadFile, plateInput.trim() || undefined);
      if (!res.detected) {
        toast.info(res.message || 'No plate extracted from media — enter registration number above to verify.');
      } else {
        setVerdict(res);
        setPlateInput(res.plate || '');
        await loadData();
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Media scan failed');
    } finally {
      setCheckingPlate(false);
    }
  };

  const handleSaveRecord = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pumpId) return;
    if (recForm.nextDueDate < recForm.testDate) {
      toast.error('Next due date cannot be earlier than the test date.');
      return;
    }
    setSubmitting(true);
    try {
      if (editRecord) {
        await hydrotestingService.updateRecord(editRecord.id, pumpId, {
          testDate: recForm.testDate,
          nextDueDate: recForm.nextDueDate,
          performedBy: recForm.performedBy,
          result: recForm.result,
          certificateReference: recForm.certificateReference || undefined,
          notes: recForm.notes || undefined,
        });
        toast.success('Hydrotest record updated.');
      } else {
        await hydrotestingService.createRecord({
          pump_id: pumpId,
          assetId: recForm.assetId,
          testDate: recForm.testDate,
          nextDueDate: recForm.nextDueDate,
          performedBy: recForm.performedBy,
          result: recForm.result,
          certificateReference: recForm.certificateReference || undefined,
          notes: recForm.notes || undefined,
        });
        toast.success('Hydrotest record saved.');
      }
      setAddRecordModal(false);
      setEditRecord(null);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to save record');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSaveAsset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pumpId) return;
    setSubmitting(true);
    try {
      await hydrotestingService.createAsset({
        pump_id: pumpId,
        vehicleId: assetForm.vehicleId,
        assetCode: assetForm.assetCode,
        assetType: assetForm.assetType,
        serialNumber: assetForm.serialNumber || undefined,
        manufacturer: assetForm.manufacturer || undefined,
        installationDate: assetForm.installationDate || undefined,
      });
      toast.success('CNG cylinder/asset registered.');
      setAddAssetModal(false);
      setAssetForm({ vehicleId: '', assetCode: '', assetType: 'CNG_CYLINDER', serialNumber: '', manufacturer: '', installationDate: '' });
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to register asset');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSaveVehicle = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pumpId) return;
    setSubmitting(true);
    try {
      await hydrotestingService.createVehicle({
        pump_id: pumpId,
        plateNumber: vehForm.plateNumber,
        vehicleCategory: vehForm.vehicleCategory,
        make: vehForm.make || undefined,
        model: vehForm.model || undefined,
        ownerName: vehForm.ownerName || undefined,
        driverPhone: vehForm.driverPhone || undefined,
      });
      toast.success('CNG vehicle registered.');
      setAddVehicleModal(false);
      setVehForm({ plateNumber: '', vehicleCategory: 'CNG_CAR', make: '', model: '', ownerName: '', driverPhone: '' });
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to register vehicle');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget || !pumpId) return;
    setSubmitting(true);
    try {
      if (deleteTarget.kind === 'record') {
        await hydrotestingService.deleteRecord(deleteTarget.id, pumpId);
      } else if (deleteTarget.kind === 'asset') {
        await hydrotestingService.deleteAsset(deleteTarget.id, pumpId);
      } else {
        await hydrotestingService.deleteVehicle(deleteTarget.id, pumpId);
      }
      toast.success(`Removed ${deleteTarget.label}.`);
      setDeleteTarget(null);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Delete failed');
    } finally {
      setSubmitting(false);
    }
  };

  const openNewRecordModal = () => {
    setEditRecord(null);
    const today = new Date().toISOString().slice(0, 10);
    const plusThreeYears = new Date(Date.now() + 3 * 365 * 86400000).toISOString().slice(0, 10);
    setRecForm({
      assetId: assets[0]?.id || '',
      testDate: today,
      nextDueDate: plusThreeYears,
      performedBy: '',
      result: 'PASS',
      certificateReference: '',
      notes: '',
    });
    setAddRecordModal(true);
  };

  const openEditRecordModal = (rec: HydrotestRecordItem) => {
    setEditRecord(rec);
    setRecForm({
      assetId: rec.assetId,
      testDate: rec.testDate,
      nextDueDate: rec.nextDueDate,
      performedBy: rec.performedBy,
      result: rec.result,
      certificateReference: rec.certificateReference || '',
      notes: rec.notes || '',
    });
    setAddRecordModal(true);
  };

  const blockedCount = (summary?.overdue || 0) + (summary?.failed || 0);

  return (
    <div className="flex flex-col gap-6 w-full font-plus-jakarta text-slate-800">
      {/* 1. HEADER */}
      <div className="flex flex-col lg:flex-row justify-between items-start lg:items-center bg-white border border-slate-100 rounded-2xl p-6 shadow-xs gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-orange-100 border border-orange-200 text-primary shrink-0">
            <ShieldCheck className="h-5.5 w-5.5" />
          </div>
          <div>
            <h1 className="text-lg font-extrabold text-text-primary tracking-tight">
              CNG Cylinder Hydrotesting &amp; Dispenser Interlock
            </h1>
            <p className="text-xs text-text-secondary">
              Integrated ALPR vehicle lookup, PESO cylinder hydrotest compliance, and real-time nozzle interlock checks
              {selectedPump ? ` — ${selectedPump.name}` : ''}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setAddVehicleModal(true)} disabled={!pumpId}>
            <Car className="h-3.5 w-3.5 mr-1.5" /> Add Vehicle
          </Button>
          <Button variant="outline" size="sm" onClick={() => { setAssetForm((p) => ({ ...p, vehicleId: vehicles[0]?.id || '' })); setAddAssetModal(true); }} disabled={!pumpId || vehicles.length === 0}>
            <Cylinder className="h-3.5 w-3.5 mr-1.5" /> Add Cylinder
          </Button>
          <Button variant="primary" size="sm" onClick={openNewRecordModal} disabled={!pumpId || assets.length === 0}>
            <Plus className="h-3.5 w-3.5 mr-1.5" /> Record Hydrotest
          </Button>
        </div>
      </div>

      {!pumpId && !isLoading && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-xs font-semibold text-amber-800">
          No station selected yet. Add or select a fuel station from the top navbar to manage CNG hydrotesting compliance.
        </div>
      )}

      {loadError && (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-4 flex items-center justify-between text-xs text-rose-700 font-semibold">
          <span>{loadError}</span>
          <Button variant="outline" size="sm" onClick={loadData}>Retry</Button>
        </div>
      )}

      {/* 2. KPI SUMMARY CARDS */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-5 rounded-2xl border border-slate-100 shadow-xs flex flex-col gap-1.5">
          <span className="text-[10px] font-bold text-text-secondary uppercase tracking-widest">Registered CNG Assets</span>
          <div className="text-2xl font-extrabold text-text-primary">{summary ? `${summary.totalAssets} Cylinders` : '—'}</div>
          <span className="text-[11px] text-slate-500 font-semibold">{summary?.totalVehicles ?? 0} linked vehicles</span>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-100 shadow-xs flex flex-col gap-1.5">
          <span className="text-[10px] font-bold text-text-secondary uppercase tracking-widest">Valid Compliance</span>
          <div className="text-2xl font-extrabold text-emerald-600">{summary ? `${summary.complianceRate}% Valid` : '—'}</div>
          <span className="text-[11px] text-emerald-600 font-semibold">{summary?.valid ?? 0} dispensing eligible</span>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-100 shadow-xs flex flex-col gap-1.5">
          <span className="text-[10px] font-bold text-text-secondary uppercase tracking-widest">Due Soon / Pending</span>
          <div className="text-2xl font-extrabold text-amber-600">{summary ? summary.dueSoon + summary.pending : '—'}</div>
          <span className="text-[11px] text-amber-600 font-semibold">{summary?.dueSoon ?? 0} due &le;30d &bull; {summary?.pending ?? 0} pending</span>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-100 shadow-xs flex flex-col gap-1.5">
          <span className="text-[10px] font-bold text-text-secondary uppercase tracking-widest">Dispenser Blocked</span>
          <div className="text-2xl font-extrabold text-rose-600">{summary ? `${blockedCount} Blocked` : '—'}</div>
          <span className="text-[11px] text-rose-500 font-semibold">{summary?.overdue ?? 0} overdue &bull; {summary?.failed ?? 0} failed</span>
        </div>
      </div>

      {/* 3. INTERLOCK GATE CHECK & ALPR SCANNER */}
      <div className="bg-white border border-slate-100 rounded-2xl p-6 shadow-xs flex flex-col gap-4">
        <div className="flex flex-col md:flex-row justify-between gap-4 items-start md:items-center">
          <div>
            <h2 className="text-sm font-extrabold text-slate-900">Dispenser Gate Interlock &amp; ANPR Plate Check</h2>
            <p className="text-xs text-slate-500">Verify any CNG vehicle plate manually, via webcam, or uploaded media before nozzle unlock.</p>
          </div>
          <div className="flex flex-wrap gap-1.5 text-[11px]">
            {[
              { label: 'RJ14CV0002 (Valid)', plate: 'RJ14CV0002' },
              { label: 'HR26CE7674 (Fail)', plate: 'HR26CE7674' },
              { label: 'DL3CBD3885 (Overdue)', plate: 'DL3CBD3885' },
              { label: 'GJ06QA2032 (Due Soon)', plate: 'GJ06QA2032' },
            ].map((sample) => (
              <button
                key={sample.plate}
                type="button"
                onClick={() => handleLookupPlate(sample.plate)}
                className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-orange-50 hover:text-orange-700 font-semibold transition-colors cursor-pointer"
              >
                {sample.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-col lg:flex-row gap-3 items-stretch lg:items-center">
          <div className="relative flex-1">
            <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
            <input
              type="text"
              aria-label="Enter registration plate"
              placeholder="Enter plate number e.g. RJ14CV0002 or MH12PQ3049"
              value={plateInput}
              onChange={(e) => setPlateInput(e.target.value.toUpperCase())}
              onKeyDown={(e) => e.key === 'Enter' && handleLookupPlate()}
              className="w-full bg-slate-50 border border-slate-200 rounded-xl pl-10 pr-4 py-2.5 text-xs font-bold uppercase tracking-wider outline-none focus:bg-white focus:border-primary"
            />
          </div>

          <Button variant="primary" size="md" isLoading={checkingPlate} onClick={() => handleLookupPlate()} disabled={!pumpId}>
            Verify Interlock
          </Button>

          {!cameraOpen ? (
            <Button variant="outline" size="md" onClick={handleStartCamera} disabled={!pumpId}>
              <Camera className="h-4 w-4 mr-1.5" /> Live Camera Scan
            </Button>
          ) : (
            <div className="flex gap-2">
              <Button variant="primary" size="md" onClick={handleCaptureFrame} isLoading={checkingPlate}>
                Capture &amp; Verify
              </Button>
              <Button variant="outline" size="md" onClick={stopCamera}>
                Stop Camera
              </Button>
            </div>
          )}

          <label className="inline-flex items-center gap-1.5 px-3 py-2.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-xs font-bold cursor-pointer">
            <Upload className="h-3.5 w-3.5" />
            <span>{uploadFile ? uploadFile.name.slice(0, 16) : 'Media File'}</span>
            <input
              type="file"
              accept="image/*,video/*"
              className="hidden"
              onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
            />
          </label>
          {uploadFile && (
            <Button variant="outline" size="md" onClick={handleUploadScan} isLoading={checkingPlate}>
              Scan Upload
            </Button>
          )}
        </div>

        {cameraOpen && (
          <div className="rounded-xl border border-slate-200 bg-slate-950 p-3 flex flex-col items-center">
            <video ref={videoRef} autoPlay playsInline muted className="max-h-60 rounded-lg" />
          </div>
        )}

        {verdict && (
          <div
            className={`rounded-xl border p-4 flex flex-col sm:flex-row justify-between gap-4 items-start sm:items-center ${
              verdict.decision === 'DISPENSING_ALLOWED'
                ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                : verdict.decision?.startsWith('DO_NOT_DISPENSE')
                ? 'bg-rose-50 border-rose-200 text-rose-900'
                : 'bg-amber-50 border-amber-200 text-amber-900'
            }`}
          >
            <div className="flex items-start gap-3">
              {verdict.decision === 'DISPENSING_ALLOWED' ? (
                <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
              ) : verdict.decision?.startsWith('DO_NOT_DISPENSE') ? (
                <XCircle className="h-5 w-5 text-rose-600 shrink-0 mt-0.5" />
              ) : (
                <AlertTriangle className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
              )}
              <div>
                <div className="text-xs font-extrabold uppercase tracking-wide flex flex-wrap items-center gap-2">
                  <span>{verdict.plate || 'UNKNOWN'}</span>
                  <span>&rarr;</span>
                  <span>{verdict.decision}</span>
                </div>
                <p className="text-xs mt-1">{verdict.explanation}</p>
                {verdict.vehicle && (
                  <p className="text-[11px] mt-1 font-semibold opacity-80">
                    Vehicle: {verdict.vehicle.make} {verdict.vehicle.model} &bull; Owner: {verdict.vehicle.ownerName || 'Registered'}
                  </p>
                )}
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <StatusBadge status={verdict.hydrotestStatus || 'NO_RECORD'} />
            </div>
          </div>
        )}
      </div>

      {/* 4. DIRECTORY TABS */}
      <div className="bg-white rounded-2xl border border-slate-100 p-6 shadow-xs flex flex-col gap-5">
        <div className="flex flex-col md:flex-row justify-between gap-4 items-start md:items-center border-b border-slate-100 pb-4">
          <div className="flex flex-wrap gap-2">
            {[
              { id: 'records' as ActiveTab, label: `Hydrotest Records (${records.length})`, icon: FileCheck2 },
              { id: 'assets' as ActiveTab, label: `CNG Cylinders (${assets.length})`, icon: Cylinder },
              { id: 'vehicles' as ActiveTab, label: `CNG Vehicles (${vehicles.length})`, icon: Car },
              { id: 'checks' as ActiveTab, label: `Recent Gate Checks (${recentChecks.length})`, icon: ShieldAlert },
            ].map((tItem) => {
              const Icon = tItem.icon;
              const active = tab === tItem.id;
              return (
                <button
                  key={tItem.id}
                  type="button"
                  onClick={() => setTab(tItem.id)}
                  className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold transition-colors cursor-pointer ${
                    active ? 'bg-orange-500 text-white shadow-xs' : 'bg-slate-50 text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {tItem.label}
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2 w-full md:w-auto">
            <div className="relative flex-1 md:w-64">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
              <input
                type="text"
                aria-label="Filter hydrotesting records"
                placeholder="Search plate, cert ID, lab..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full bg-slate-50 border border-slate-200 rounded-xl pl-9 pr-3 py-2 text-xs font-semibold outline-none focus:bg-white focus:border-primary"
              />
            </div>

            {tab === 'records' && (
              <select
                aria-label="Filter by test result"
                value={resultFilter}
                onChange={(e) => setResultFilter(e.target.value)}
                className="bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-xs font-bold outline-none"
              >
                <option value="ALL">All Results</option>
                <option value="PASS">PASS</option>
                <option value="FAIL">FAIL</option>
                <option value="PENDING">PENDING</option>
              </select>
            )}

            {tab === 'assets' && (
              <select
                aria-label="Filter by asset status"
                value={assetStatusFilter}
                onChange={(e) => setAssetStatusFilter(e.target.value)}
                className="bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-xs font-bold outline-none"
              >
                <option value="ALL">All Statuses</option>
                <option value="VALID">VALID</option>
                <option value="DUE_SOON">DUE SOON</option>
                <option value="OVERDUE">OVERDUE</option>
                <option value="FAILED">FAILED</option>
                <option value="PENDING">PENDING</option>
                <option value="NO_RECORD">NO RECORD</option>
              </select>
            )}

            <button
              type="button"
              onClick={loadData}
              aria-label="Refresh hydrotesting data"
              className="p-2 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-slate-600 cursor-pointer"
            >
              <RefreshCw className={`h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>

        {/* TABLES */}
        {isLoading ? (
          <div className="py-10 text-center text-xs font-semibold text-slate-500">Loading hydrotesting records...</div>
        ) : (
          <div className="overflow-x-auto border border-slate-100 rounded-xl">
            {tab === 'records' && (
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-100 font-extrabold text-text-secondary">
                    <th className="p-3.5">Vehicle / Asset</th>
                    <th className="p-3.5">Certificate Ref</th>
                    <th className="p-3.5">Testing Lab</th>
                    <th className="p-3.5">Test Date</th>
                    <th className="p-3.5">Next Due Date</th>
                    <th className="p-3.5">Result</th>
                    <th className="p-3.5">Status</th>
                    <th className="p-3.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {records.length === 0 ? (
                    <tr><td colSpan={8} className="p-6 text-center text-slate-400">No hydrotest records match your filters.</td></tr>
                  ) : (
                    records.map((r) => (
                      <tr key={r.id} className="hover:bg-slate-50/70">
                        <td className="p-3.5">
                          <div className="font-extrabold text-slate-900">{r.vehiclePlate || '—'}</div>
                          <div className="text-[11px] text-slate-500">{r.assetCode || r.assetId}</div>
                        </td>
                        <td className="p-3.5 font-mono text-[11px] font-bold">{r.certificateReference || '—'}</td>
                        <td className="p-3.5">{r.performedBy}</td>
                        <td className="p-3.5">{r.testDate}</td>
                        <td className="p-3.5 font-semibold">{r.nextDueDate}</td>
                        <td className="p-3.5"><StatusBadge status={r.result} /></td>
                        <td className="p-3.5"><StatusBadge status={r.computedStatus} /></td>
                        <td className="p-3.5 text-right">
                          <div className="inline-flex gap-1.5">
                            <button type="button" onClick={() => openEditRecordModal(r)} aria-label="Edit record" className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 cursor-pointer">
                              <Edit3 className="h-3.5 w-3.5 text-slate-600" />
                            </button>
                            <button type="button" onClick={() => setDeleteTarget({ kind: 'record', id: r.id, label: r.certificateReference || r.id })} aria-label="Delete record" className="p-1.5 rounded-lg border border-rose-200 hover:bg-rose-50 cursor-pointer">
                              <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            )}

            {tab === 'assets' && (
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-100 font-extrabold text-text-secondary">
                    <th className="p-3.5">Asset Code</th>
                    <th className="p-3.5">Vehicle Plate</th>
                    <th className="p-3.5">Type / Serial</th>
                    <th className="p-3.5">Manufacturer</th>
                    <th className="p-3.5">Next Due</th>
                    <th className="p-3.5">Computed Status</th>
                    <th className="p-3.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {assets.length === 0 ? (
                    <tr><td colSpan={7} className="p-6 text-center text-slate-400">No CNG cylinders match your filters.</td></tr>
                  ) : (
                    assets.map((a) => (
                      <tr key={a.id} className="hover:bg-slate-50/70">
                        <td className="p-3.5 font-extrabold text-slate-900">{a.assetCode}</td>
                        <td className="p-3.5 font-bold">{a.vehiclePlate || '—'}</td>
                        <td className="p-3.5">
                          <div>{a.assetType}</div>
                          <div className="text-[11px] font-mono text-slate-500">{a.serialNumber || '—'}</div>
                        </td>
                        <td className="p-3.5">{a.manufacturer || '—'}</td>
                        <td className="p-3.5">{a.latestNextDueDate || '—'}</td>
                        <td className="p-3.5"><StatusBadge status={a.computedStatus} /></td>
                        <td className="p-3.5 text-right">
                          <button type="button" onClick={() => setDeleteTarget({ kind: 'asset', id: a.id, label: a.assetCode })} aria-label="Delete cylinder" className="p-1.5 rounded-lg border border-rose-200 hover:bg-rose-50 cursor-pointer">
                            <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            )}

            {tab === 'vehicles' && (
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-100 font-extrabold text-text-secondary">
                    <th className="p-3.5">Plate Number</th>
                    <th className="p-3.5">Category</th>
                    <th className="p-3.5">Make / Model</th>
                    <th className="p-3.5">Owner / Driver</th>
                    <th className="p-3.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {vehicles.length === 0 ? (
                    <tr><td colSpan={5} className="p-6 text-center text-slate-400">No CNG vehicles registered.</td></tr>
                  ) : (
                    vehicles.map((v) => (
                      <tr key={v.id} className="hover:bg-slate-50/70">
                        <td className="p-3.5 font-extrabold text-slate-900">{v.plateNumber}</td>
                        <td className="p-3.5">{v.vehicleCategory}</td>
                        <td className="p-3.5">{[v.make, v.model].filter(Boolean).join(' ') || '—'}</td>
                        <td className="p-3.5">
                          <div>{v.ownerName || '—'}</div>
                          <div className="text-[11px] text-slate-500">{v.driverPhone || ''}</div>
                        </td>
                        <td className="p-3.5 text-right">
                          <div className="inline-flex gap-1.5">
                            <Button variant="outline" size="sm" onClick={() => handleLookupPlate(v.plateNumber)}>Check Gate</Button>
                            <button type="button" onClick={() => setDeleteTarget({ kind: 'vehicle', id: v.id, label: v.plateNumber })} aria-label="Delete vehicle" className="p-1.5 rounded-lg border border-rose-200 hover:bg-rose-50 cursor-pointer">
                              <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            )}

            {tab === 'checks' && (
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-100 font-extrabold text-text-secondary">
                    <th className="p-3.5">Plate</th>
                    <th className="p-3.5">Source</th>
                    <th className="p-3.5">Decision</th>
                    <th className="p-3.5">Status</th>
                    <th className="p-3.5">Confidence</th>
                    <th className="p-3.5">Timestamp</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {recentChecks.length === 0 ? (
                    <tr><td colSpan={6} className="p-6 text-center text-slate-400">No gate checks recorded yet.</td></tr>
                  ) : (
                    recentChecks.map((c) => (
                      <tr key={c.id} className="hover:bg-slate-50/70">
                        <td className="p-3.5 font-extrabold text-slate-900">{c.vehicle_plate}</td>
                        <td className="p-3.5">{c.source}</td>
                        <td className="p-3.5 font-mono text-[11px] font-bold">{c.decision}</td>
                        <td className="p-3.5"><StatusBadge status={c.hydrotestStatus} /></td>
                        <td className="p-3.5">{c.confidence != null ? `${c.confidence}%` : 'Manual'}</td>
                        <td className="p-3.5 text-slate-500">{c.checked_at ? new Date(c.checked_at).toLocaleString() : '—'}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>

      {/* ADD / EDIT HYDROTEST RECORD MODAL */}
      <Modal
        isOpen={addRecordModal}
        onClose={() => { setAddRecordModal(false); setEditRecord(null); }}
        title={editRecord ? 'Update Hydrotest Record' : 'Record New Hydrotest'}
      >
        <form onSubmit={handleSaveRecord} className="flex flex-col gap-3 text-xs">
          {!editRecord && (
            <label className="flex flex-col gap-1 font-bold">
              <span>CNG Cylinder / Asset *</span>
              <select
                required
                value={recForm.assetId}
                onChange={(e) => setRecForm({ ...recForm, assetId: e.target.value })}
                className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50"
              >
                <option value="">Select cylinder...</option>
                {assets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.assetCode} ({a.vehiclePlate || 'Unlinked'})
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1 font-bold">
              <span>Test Date *</span>
              <input type="date" required value={recForm.testDate} onChange={(e) => setRecForm({ ...recForm, testDate: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
            </label>
            <label className="flex flex-col gap-1 font-bold">
              <span>Next Due Date *</span>
              <input type="date" required value={recForm.nextDueDate} onChange={(e) => setRecForm({ ...recForm, nextDueDate: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1 font-bold">
              <span>Result *</span>
              <select
                value={recForm.result}
                onChange={(e) => setRecForm({ ...recForm, result: e.target.value as 'PASS' | 'FAIL' | 'PENDING' })}
                className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50"
              >
                <option value="PASS">PASS</option>
                <option value="FAIL">FAIL</option>
                <option value="PENDING">PENDING</option>
              </select>
            </label>
            <label className="flex flex-col gap-1 font-bold">
              <span>Certificate Reference</span>
              <input type="text" placeholder="PESO-CERT-..." value={recForm.certificateReference} onChange={(e) => setRecForm({ ...recForm, certificateReference: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
            </label>
          </div>
          <label className="flex flex-col gap-1 font-bold">
            <span>Testing Laboratory / Authority *</span>
            <input type="text" required placeholder="National Gas Inspection Lab" value={recForm.performedBy} onChange={(e) => setRecForm({ ...recForm, performedBy: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
          </label>
          <label className="flex flex-col gap-1 font-bold">
            <span>Inspection Notes</span>
            <textarea rows={2} placeholder="Hydrostatic stretch pressure & remarks..." value={recForm.notes} onChange={(e) => setRecForm({ ...recForm, notes: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
          </label>
          <div className="flex justify-end gap-2 mt-2">
            <Button type="button" variant="outline" size="sm" onClick={() => setAddRecordModal(false)}>Cancel</Button>
            <Button type="submit" variant="primary" size="sm" isLoading={submitting}>Save Record</Button>
          </div>
        </form>
      </Modal>

      {/* ADD CNG ASSET MODAL */}
      <Modal isOpen={addAssetModal} onClose={() => setAddAssetModal(false)} title="Register CNG Cylinder / Asset">
        <form onSubmit={handleSaveAsset} className="flex flex-col gap-3 text-xs">
          <label className="flex flex-col gap-1 font-bold">
            <span>CNG Vehicle *</span>
            <select required value={assetForm.vehicleId} onChange={(e) => setAssetForm({ ...assetForm, vehicleId: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50">
              <option value="">Select vehicle...</option>
              {vehicles.map((v) => <option key={v.id} value={v.id}>{v.plateNumber} ({v.ownerName || v.vehicleCategory})</option>)}
            </select>
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1 font-bold">
              <span>Asset Code *</span>
              <input type="text" required placeholder="CNG-CYL-009" value={assetForm.assetCode} onChange={(e) => setAssetForm({ ...assetForm, assetCode: e.target.value.toUpperCase() })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
            </label>
            <label className="flex flex-col gap-1 font-bold">
              <span>Asset Type *</span>
              <select value={assetForm.assetType} onChange={(e) => setAssetForm({ ...assetForm, assetType: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50">
                <option value="CNG_CYLINDER">CNG_CYLINDER</option>
                <option value="CNG_TANK">CNG_TANK</option>
                <option value="CNG_EQUIPMENT">CNG_EQUIPMENT</option>
              </select>
            </label>
          </div>
          <label className="flex flex-col gap-1 font-bold">
            <span>Serial Number</span>
            <input type="text" placeholder="EKC-2025-001122" value={assetForm.serialNumber} onChange={(e) => setAssetForm({ ...assetForm, serialNumber: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
          </label>
          <label className="flex flex-col gap-1 font-bold">
            <span>Manufacturer</span>
            <input type="text" placeholder="Everest Kanto Cylinder" value={assetForm.manufacturer} onChange={(e) => setAssetForm({ ...assetForm, manufacturer: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
          </label>
          <div className="flex justify-end gap-2 mt-2">
            <Button type="button" variant="outline" size="sm" onClick={() => setAddAssetModal(false)}>Cancel</Button>
            <Button type="submit" variant="primary" size="sm" isLoading={submitting}>Register Asset</Button>
          </div>
        </form>
      </Modal>

      {/* ADD CNG VEHICLE MODAL */}
      <Modal isOpen={addVehicleModal} onClose={() => setAddVehicleModal(false)} title="Register CNG Vehicle">
        <form onSubmit={handleSaveVehicle} className="flex flex-col gap-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1 font-bold">
              <span>Plate Number *</span>
              <input type="text" required placeholder="GJ01AB1234" value={vehForm.plateNumber} onChange={(e) => setVehForm({ ...vehForm, plateNumber: e.target.value.toUpperCase() })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
            </label>
            <label className="flex flex-col gap-1 font-bold">
              <span>Category</span>
              <select value={vehForm.vehicleCategory} onChange={(e) => setVehForm({ ...vehForm, vehicleCategory: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50">
                <option value="CNG_CAR">CNG_CAR</option>
                <option value="CNG_VAN">CNG_VAN</option>
                <option value="CNG_BUS">CNG_BUS</option>
                <option value="CNG_COMMERCIAL">CNG_COMMERCIAL</option>
                <option value="OTHER_CNG">OTHER_CNG</option>
              </select>
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1 font-bold">
              <span>Make</span>
              <input type="text" placeholder="Maruti Suzuki" value={vehForm.make} onChange={(e) => setVehForm({ ...vehForm, make: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
            </label>
            <label className="flex flex-col gap-1 font-bold">
              <span>Model</span>
              <input type="text" placeholder="WagonR CNG" value={vehForm.model} onChange={(e) => setVehForm({ ...vehForm, model: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
            </label>
          </div>
          <label className="flex flex-col gap-1 font-bold">
            <span>Owner / Fleet Name</span>
            <input type="text" placeholder="Rajesh Sharma" value={vehForm.ownerName} onChange={(e) => setVehForm({ ...vehForm, ownerName: e.target.value })} className="border border-slate-200 rounded-xl px-3 py-2 bg-slate-50" />
          </label>
          <div className="flex justify-end gap-2 mt-2">
            <Button type="button" variant="outline" size="sm" onClick={() => setAddVehicleModal(false)}>Cancel</Button>
            <Button type="submit" variant="primary" size="sm" isLoading={submitting}>Add Vehicle</Button>
          </div>
        </form>
      </Modal>

      {/* ACCESSIBLE DELETE CONFIRMATION MODAL */}
      <Modal isOpen={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Confirm Removal">
        <div className="flex flex-col gap-4 text-xs">
          <p className="text-slate-600">
            Are you sure you want to permanently remove <strong>{deleteTarget?.label}</strong>?
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" onClick={() => setDeleteTarget(null)}>Cancel</Button>
            <Button variant="primary" size="sm" isLoading={submitting} onClick={handleConfirmDelete}>Remove</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
