'use client';

import React, { useCallback, useEffect, useState } from 'react';
import Image from 'next/image';
import { Camera, Check, Clock3, Eye, Loader2, RefreshCw, Upload, X } from 'lucide-react';
import { toast } from '@/components/feedback/Toast';
import { usePumpStore } from '@/stores/pumps.store';
import {
    fetchStockItems,
    fetchStockRegisters,
    fetchStockRegisterPhoto,
    scanShiftStockPhoto,
    submitStockRegister,
    StockItem,
    StockRegisterRecord,
    StockRegisterShift,
} from '@/services/inventory.service';
import { getActiveShift } from '@/services/salesShift.service';

const SHIFTS: StockRegisterShift[] = ['morning', 'evening', 'night', 'custom'];
const SHIFT_ORDER: Record<StockRegisterShift, number> = {
    morning: 0,
    evening: 1,
    night: 2,
    custom: 3,
};

function localDate() {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}

function openingQuantity(
    item: StockItem,
    records: StockRegisterRecord[],
    registerDate: string,
    shift: StockRegisterShift
) {
    const currentKey = [registerDate, SHIFT_ORDER[shift]] as const;
    const previousLines = records
        .filter(record => {
            const key = [record.register_date, SHIFT_ORDER[record.shift_type]] as const;
            return key[0] < currentKey[0] || (key[0] === currentKey[0] && key[1] < currentKey[1]);
        })
        .sort((a, b) => a.register_date.localeCompare(b.register_date)
            || SHIFT_ORDER[a.shift_type] - SHIFT_ORDER[b.shift_type]);

    for (let index = previousLines.length - 1; index >= 0; index--) {
        const line = previousLines[index].items.find(entry => entry.item_id === item.id);
        if (line) return line.closing_quantity;
    }
    return item.current_quantity;
}

export default function ShiftStockRegisterTab() {
    const { selectedPump } = usePumpStore();
    const [items, setItems] = useState<StockItem[]>([]);
    const [records, setRecords] = useState<StockRegisterRecord[]>([]);
    const [operator, setOperator] = useState('');
    const [shift, setShift] = useState<StockRegisterShift>('morning');
    const [registerDate, setRegisterDate] = useState(localDate);
    const [photo, setPhoto] = useState<File | null>(null);
    const [quantities, setQuantities] = useState<Record<string, string>>({});
    const [ocrQuantities, setOcrQuantities] = useState<Record<string, number | null>>({});
    const [rawLines, setRawLines] = useState<string[]>([]);
    const [activeShiftId, setActiveShiftId] = useState<string | undefined>();
    const [activeShiftType, setActiveShiftType] = useState<string | undefined>();
    const [photoPreviewUrl, setPhotoPreviewUrl] = useState<string | null>(null);
    const [loading, setLoading] = useState(false);
    const [scanning, setScanning] = useState(false);
    const [submitting, setSubmitting] = useState(false);
    const [loadingPhotoId, setLoadingPhotoId] = useState<string | null>(null);

    const load = useCallback(async () => {
        if (!selectedPump?.id) return;
        setLoading(true);
        try {
            const [stockItems, history] = await Promise.all([
                fetchStockItems(selectedPump.id),
                fetchStockRegisters(selectedPump.id),
            ]);
            setItems(stockItems);
            setRecords(history);
            try {
                const active = await getActiveShift(selectedPump.id);
                const activeShift = active.active ? active.shift : null;
                setActiveShiftId(activeShift?.shift_id);
                setActiveShiftType(activeShift?.shift_type);
            } catch {
                setActiveShiftId(undefined);
                setActiveShiftType(undefined);
                toast.error('Could not check the active sales shift; the register can still be saved without linking one.');
            }
        } catch {
            toast.error('Failed to load the shift stock register');
        } finally {
            setLoading(false);
        }
    }, [selectedPump?.id]);

    useEffect(() => { void load(); }, [load]);

    useEffect(() => {
        const initialQuantities: Record<string, string> = {};
        for (const item of items) {
            initialQuantities[item.id] = String(openingQuantity(item, records, registerDate, shift));
        }
        setQuantities(initialQuantities);
        setOcrQuantities({});
        setRawLines([]);
    }, [items, records, registerDate, shift]);

    useEffect(() => () => {
        if (photoPreviewUrl) URL.revokeObjectURL(photoPreviewUrl);
    }, [photoPreviewUrl]);

    const scanPhoto = async () => {
        if (!selectedPump?.id || !photo) {
            toast.error('Capture or select an inventory photo first');
            return;
        }
        setScanning(true);
        try {
            const result = await scanShiftStockPhoto(selectedPump.id, photo);
            setRawLines(result.raw_text_lines);
            const nextOcr: Record<string, number | null> = {};
            const nextQuantities = { ...quantities };
            for (const item of result.items) {
                nextOcr[item.item_id] = item.ocr_quantity;
                if (item.ocr_quantity != null) {
                    nextQuantities[item.item_id] = String(item.ocr_quantity);
                }
            }
            setOcrQuantities(nextOcr);
            setQuantities(nextQuantities);
            if (result.error === 'no_text_detected') {
                toast.error('No readable quantities found. Enter the closing quantities manually.');
            } else if (result.error) {
                toast.error('OCR is unavailable. Enter the closing quantities manually.');
            } else {
                toast.success('OCR suggestions ready. Review each quantity before saving.');
            }
        } catch (error: any) {
            toast.error(error?.response?.data?.detail || 'Could not read the inventory photo');
        } finally {
            setScanning(false);
        }
    };

    const saveRegister = async () => {
        if (!selectedPump?.id) return;
        if (!operator.trim()) {
            toast.error('Enter the operator name');
            return;
        }
        if (!photo) {
            toast.error('Capture or select a current inventory photo');
            return;
        }

        const lines = items.map(item => ({
            item_id: item.id,
            closing_quantity: Number(quantities[item.id]),
            ocr_quantity: ocrQuantities[item.id] ?? null,
        }));
        if (!lines.length || lines.some(line => !Number.isFinite(line.closing_quantity) || line.closing_quantity < 0)) {
            toast.error('Enter a valid closing quantity for every active stock item');
            return;
        }

        setSubmitting(true);
        try {
            await submitStockRegister({
                pump_id: selectedPump.id,
                operator_name: operator.trim(),
                shift_type: shift,
                register_date: registerDate,
                sales_shift_id: activeShiftType === shift ? activeShiftId : undefined,
                items: lines,
            }, photo);
            toast.success('Shift register saved and inventory balances updated');
            setPhoto(null);
            setOperator('');
            const input = document.getElementById('stock-register-photo') as HTMLInputElement | null;
            if (input) input.value = '';
            await load();
        } catch (error: any) {
            toast.error(error?.response?.data?.detail || 'Could not save the shift register');
        } finally {
            setSubmitting(false);
        }
    };

    const viewPhoto = async (record: StockRegisterRecord) => {
        setLoadingPhotoId(record.id);
        try {
            const blob = await fetchStockRegisterPhoto(record.id);
            setPhotoPreviewUrl(URL.createObjectURL(blob));
        } catch (error: any) {
            toast.error(error?.response?.data?.detail || 'Could not load the saved photo');
        } finally {
            setLoadingPhotoId(null);
        }
    };

    if (!selectedPump) {
        return <div className="rounded-2xl border border-slate-100 bg-white p-10 text-center text-sm text-slate-500">Select a pump to record stock.</div>;
    }

    return (
        <div className="flex flex-col gap-5">
            <section className="rounded-2xl border border-slate-100 bg-white p-5 shadow-xs">
                <div className="mb-5 flex items-center justify-between gap-3">
                    <div>
                        <h2 className="text-sm font-extrabold text-slate-800">Daily Shift Stock Register</h2>
                        <p className="mt-1 text-xs text-slate-500">Record inventory from a photo when tank sensors are unavailable. OCR suggestions are editable and never update stock until submitted.</p>
                    </div>
                    <button onClick={() => void load()} disabled={loading} className="rounded-xl bg-slate-100 p-2 text-slate-600 disabled:opacity-50" aria-label="Refresh register">
                        <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
                    </button>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                    <label className="text-xs font-bold text-slate-600">
                        Operator name
                        <input value={operator} onChange={event => setOperator(event.target.value)} maxLength={100} className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 font-medium outline-none focus:border-orange-400" placeholder="Enter operator name" />
                    </label>
                    <label className="text-xs font-bold text-slate-600">
                        Shift
                        <select value={shift} onChange={event => setShift(event.target.value as StockRegisterShift)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 capitalize outline-none focus:border-orange-400">
                            {SHIFTS.map(value => <option key={value} value={value}>{value}</option>)}
                        </select>
                    </label>
                    <label className="text-xs font-bold text-slate-600">
                        Register date
                        <input type="date" value={registerDate} max={localDate()} onChange={event => setRegisterDate(event.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 font-medium outline-none focus:border-orange-400" />
                    </label>
                </div>

                <div className="mt-4 flex flex-wrap items-center gap-3 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4">
                    <label htmlFor="stock-register-photo" className="flex cursor-pointer items-center gap-2 rounded-xl bg-white px-3 py-2.5 text-xs font-bold text-slate-700 shadow-sm">
                        <Camera className="h-4 w-4 text-orange-600" /> Capture / choose photo
                    </label>
                    <input
                        id="stock-register-photo"
                        type="file"
                        accept="image/jpeg,image/png,image/webp"
                        capture="environment"
                        className="sr-only"
                        onChange={event => {
                            setPhoto(event.target.files?.[0] ?? null);
                            setOcrQuantities({});
                            setRawLines([]);
                        }}
                    />
                    <span className="max-w-full truncate text-xs text-slate-500">{photo?.name || 'JPEG, PNG or WEBP · maximum 8 MB'}</span>
                    <button onClick={() => void scanPhoto()} disabled={!photo || scanning} className="ml-auto flex items-center gap-2 rounded-xl bg-slate-800 px-4 py-2.5 text-xs font-bold text-white disabled:opacity-50">
                        {scanning ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
                        Read photo with OCR
                    </button>
                </div>
                {activeShiftId && activeShiftType === shift && <p className="mt-2 text-[11px] text-emerald-700">Linked to the active {shift} sales shift.</p>}

                <div className="mt-5 overflow-x-auto">
                    <table className="w-full min-w-[700px] text-left text-xs">
                        <thead className="bg-slate-50 text-[10px] uppercase tracking-wide text-slate-500">
                            <tr><th className="p-3">Stock item</th><th className="p-3">Opening balance</th><th className="p-3">OCR suggestion</th><th className="p-3">Verified closing quantity</th></tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                            {items.map(item => (
                                <tr key={item.id}>
                                    <td className="p-3 font-bold text-slate-700">{item.name} <span className="font-normal text-slate-400">({item.unit})</span></td>
                                    <td className="p-3 text-slate-500">{openingQuantity(item, records, registerDate, shift)} {item.unit}</td>
                                    <td className="p-3 text-slate-500">{ocrQuantities[item.id] == null ? 'Not detected' : `${ocrQuantities[item.id]} ${item.unit}`}</td>
                                    <td className="p-3">
                                        <input aria-label={`${item.name} verified closing quantity`} inputMode="decimal" type="number" min="0" step="any" value={quantities[item.id] ?? ''} onChange={event => setQuantities(current => ({ ...current, [item.id]: event.target.value }))} className="w-40 rounded-lg border border-slate-200 px-3 py-2 outline-none focus:border-orange-400" />
                                    </td>
                                </tr>
                            ))}
                            {!items.length && <tr><td colSpan={4} className="p-6 text-center text-slate-400">{loading ? 'Loading stock items…' : 'No active stock items found.'}</td></tr>}
                        </tbody>
                    </table>
                </div>
                {rawLines.length > 0 && <p className="mt-3 text-[11px] text-slate-400">OCR read {rawLines.length} text line(s). Unmatched values need manual review.</p>}
                <div className="mt-5 flex justify-end">
                    <button onClick={() => void saveRegister()} disabled={submitting || loading || !items.length} className="flex items-center gap-2 rounded-xl bg-primary px-5 py-3 text-xs font-extrabold text-white disabled:opacity-50">
                        {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} Review &amp; submit register
                    </button>
                </div>
            </section>

            <section className="rounded-2xl border border-slate-100 bg-white p-5 shadow-xs">
                <div className="mb-4 flex items-center gap-2">
                    <Clock3 className="h-4 w-4 text-orange-600" />
                    <h3 className="text-sm font-extrabold text-slate-800">Submitted daily records</h3>
                </div>
                {records.length === 0
                    ? <p className="text-xs text-slate-400">No shift stock records submitted yet.</p>
                    : <div className="space-y-3">
                        {records.map(record => (
                            <div key={record.id} className="rounded-xl border border-slate-100 p-4">
                                <div className="flex flex-wrap justify-between gap-2 text-xs">
                                    <span className="font-extrabold capitalize text-slate-700">{record.register_date} · {record.shift_type} · {record.operator_name}</span>
                                    <button onClick={() => void viewPhoto(record)} disabled={!record.photo_uploaded || loadingPhotoId === record.id} className="inline-flex items-center gap-1 text-orange-700 disabled:opacity-50">
                                        {loadingPhotoId === record.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Eye className="h-3 w-3" />} View photo
                                    </button>
                                </div>
                                <div className="mt-3 flex flex-wrap gap-2">
                                    {record.items.map(line => (
                                        <span key={line.item_id} className="rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
                                            {line.item_name}: opening {line.opening_quantity} → closing <strong>{line.closing_quantity}</strong> {line.unit}
                                        </span>
                                    ))}
                                </div>
                            </div>
                        ))}
                    </div>}
            </section>

            {photoPreviewUrl && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true" aria-label="Saved inventory photo">
                    <div className="relative max-h-full max-w-4xl rounded-2xl bg-white p-3">
                        <button onClick={() => setPhotoPreviewUrl(null)} className="absolute right-5 top-5 rounded-full bg-white p-2 text-slate-700 shadow" aria-label="Close photo">
                            <X className="h-4 w-4" />
                        </button>
                        <Image src={photoPreviewUrl} alt="Saved inventory register" width={1200} height={900} unoptimized className="max-h-[85vh] max-w-full rounded-xl object-contain" />
                    </div>
                </div>
            )}
        </div>
    );
}
