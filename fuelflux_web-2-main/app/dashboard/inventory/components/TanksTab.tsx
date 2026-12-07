'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, ClipboardCheck, Plus, RefreshCw, Truck, X } from 'lucide-react';
import { toast } from '@/components/feedback/Toast';
import { usePumpStore } from '@/stores/pumps.store';
import {
    createTank,
    fetchTankDeliveries,
    fetchTankReconciliations,
    fetchTanks,
    recordTankDelivery,
    reconcileTankLevel,
    Tank,
    TankDelivery,
    TankReconciliation,
} from '@/services/tank.service';

type ModalKind = 'create' | 'reconcile' | 'delivery' | null;

const EMPTY_CREATE = {
    tank_number: '',
    fuel_type: 'Diesel',
    capacity_liters: '',
    current_level_liters: '0',
};

const EMPTY_DELIVERY = {
    quantity_liters: '',
    supplier_name: '',
    delivery_reference: '',
    vehicle_number: '',
    notes: '',
};

function formatLiters(value: number) {
    return `${value.toLocaleString(undefined, { maximumFractionDigits: 2 })} L`;
}

function formatDate(value: string) {
    return new Date(value).toLocaleString([], {
        dateStyle: 'medium',
        timeStyle: 'short',
    });
}

export default function TanksTab() {
    const { selectedPump } = usePumpStore();
    const [tanks, setTanks] = useState<Tank[]>([]);
    const [reconciliations, setReconciliations] = useState<Record<string, TankReconciliation[]>>({});
    const [deliveries, setDeliveries] = useState<Record<string, TankDelivery[]>>({});
    const [modal, setModal] = useState<ModalKind>(null);
    const [activeTank, setActiveTank] = useState<Tank | null>(null);
    const [createForm, setCreateForm] = useState(EMPTY_CREATE);
    const [measuredLevel, setMeasuredLevel] = useState('');
    const [reconcileNote, setReconcileNote] = useState('');
    const [deliveryForm, setDeliveryForm] = useState(EMPTY_DELIVERY);
    const [loading, setLoading] = useState(false);
    const [saving, setSaving] = useState(false);

    const deliveryRows = useMemo(
        () => tanks.flatMap(tank => (deliveries[tank.id] ?? []).map(delivery => ({ tank, delivery }))),
        [tanks, deliveries]
    );

    const load = useCallback(async () => {
        if (!selectedPump?.id) {
            setTanks([]);
            setReconciliations({});
            setDeliveries({});
            return;
        }

        setLoading(true);
        try {
            const nextTanks = await fetchTanks(selectedPump.id);
            const histories = await Promise.all(nextTanks.map(async tank => {
                const [tankReconciliations, tankDeliveries] = await Promise.all([
                    fetchTankReconciliations(tank.id),
                    fetchTankDeliveries(tank.id),
                ]);
                return { tankId: tank.id, tankReconciliations, tankDeliveries };
            }));

            setTanks(nextTanks);
            setReconciliations(Object.fromEntries(
                histories.map(history => [history.tankId, history.tankReconciliations])
            ));
            setDeliveries(Object.fromEntries(
                histories.map(history => [history.tankId, history.tankDeliveries])
            ));
        } catch {
            toast.error('Could not load persisted tank records. Check the backend connection and inventory access.');
        } finally {
            setLoading(false);
        }
    }, [selectedPump?.id]);

    useEffect(() => { void load(); }, [load]);

    const openReconcile = (tank: Tank) => {
        setActiveTank(tank);
        setMeasuredLevel(String(tank.current_level_liters));
        setReconcileNote('');
        setModal('reconcile');
    };

    const openDelivery = (tank: Tank) => {
        setActiveTank(tank);
        setDeliveryForm(EMPTY_DELIVERY);
        setModal('delivery');
    };

    const closeModal = () => {
        if (saving) return;
        setModal(null);
        setActiveTank(null);
    };

    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        if (!selectedPump?.id) return;
        setSaving(true);
        try {
            if (modal === 'create') {
                const capacity = Number(createForm.capacity_liters);
                const level = Number(createForm.current_level_liters);
                if (!createForm.tank_number.trim() || !createForm.fuel_type.trim()
                    || !Number.isFinite(capacity) || capacity <= 0
                    || !Number.isFinite(level) || level < 0 || level > capacity) {
                    toast.error('Enter a tank name, fuel type, valid capacity, and an opening level within capacity.');
                    return;
                }
                await createTank({
                    pump_id: selectedPump.id,
                    tank_number: createForm.tank_number.trim(),
                    fuel_type: createForm.fuel_type.trim(),
                    capacity_liters: capacity,
                    current_level_liters: level,
                });
                toast.success('Tank saved to the station records.');
                setCreateForm(EMPTY_CREATE);
            } else if (modal === 'reconcile' && activeTank) {
                const level = Number(measuredLevel);
                if (!Number.isFinite(level) || level < 0 || level > activeTank.capacity_liters) {
                    toast.error(`Enter a physical reading between 0 and ${formatLiters(activeTank.capacity_liters)}.`);
                    return;
                }
                await reconcileTankLevel(activeTank.id, {
                    measured_level_liters: level,
                    note: reconcileNote.trim() || undefined,
                });
                toast.success('Physical tank reading saved with an audit record.');
            } else if (modal === 'delivery' && activeTank) {
                const quantity = Number(deliveryForm.quantity_liters);
                if (!Number.isFinite(quantity) || quantity <= 0 || !deliveryForm.supplier_name.trim()) {
                    toast.error('Enter the delivered quantity and supplier.');
                    return;
                }
                await recordTankDelivery(activeTank.id, {
                    quantity_liters: quantity,
                    supplier_name: deliveryForm.supplier_name.trim(),
                    delivery_reference: deliveryForm.delivery_reference.trim() || undefined,
                    vehicle_number: deliveryForm.vehicle_number.trim() || undefined,
                    notes: deliveryForm.notes.trim() || undefined,
                });
                toast.success('Delivery saved and the tank balance updated.');
            }
            setModal(null);
            setActiveTank(null);
            await load();
        } catch (error: any) {
            const detail = error?.response?.data?.detail;
            toast.error(typeof detail === 'string' ? detail : 'Could not save this tank operation.');
        } finally {
            setSaving(false);
        }
    };

    if (!selectedPump) {
        return (
            <div className="rounded-2xl border border-slate-100 bg-white p-10 text-center text-sm text-slate-500">
                Select a pump to view its saved tank records.
            </div>
        );
    }

    return (
        <div className="flex flex-col gap-6">
            <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
                <div className="flex items-start gap-3">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
                    <div>
                        <p className="text-xs font-extrabold text-amber-900">Sensor telemetry is not connected</p>
                        <p className="mt-1 text-xs text-amber-800">
                            Levels use saved manual readings and recorded deliveries. Sales are not deducted automatically,
                            so this is not yet a full expected-versus-physical wet-stock calculation. Hardware integration
                            requires the installed sensor model and its supported gateway protocol.
                        </p>
                    </div>
                </div>
            </section>

            <section className="flex flex-col gap-5 rounded-2xl border border-slate-100 bg-white p-5 shadow-xs">
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                        <h2 className="text-sm font-extrabold text-slate-800">Saved Storage Tanks</h2>
                        <p className="mt-1 text-xs text-slate-500">
                            Physical readings and deliveries are stored against the selected pump.
                        </p>
                    </div>
                    <div className="flex gap-2">
                        <button
                            onClick={() => void load()}
                            disabled={loading}
                            aria-label="Refresh tank data"
                            className="rounded-xl border border-slate-200 p-2 text-slate-600 disabled:opacity-50"
                        >
                            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
                        </button>
                        <button
                            onClick={() => setModal('create')}
                            className="inline-flex items-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-xs font-bold text-white"
                        >
                            <Plus className="h-4 w-4" /> Add tank
                        </button>
                    </div>
                </div>

                {loading && tanks.length === 0 ? (
                    <p className="py-10 text-center text-xs text-slate-400">Loading saved tank records…</p>
                ) : tanks.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center">
                        <p className="text-sm font-bold text-slate-700">No tank records for this pump yet</p>
                        <p className="mt-1 text-xs text-slate-500">Add the station’s actual tank capacities and opening readings.</p>
                    </div>
                ) : (
                    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                        {tanks.map(tank => {
                            const percentage = tank.capacity_liters > 0
                                ? Math.min(100, Math.max(0, tank.current_level_liters / tank.capacity_liters * 100))
                                : 0;
                            const latestReconciliation = reconciliations[tank.id]?.[0];
                            const latestDelivery = deliveries[tank.id]?.[0];
                            return (
                                <article key={tank.id} className="rounded-2xl border border-slate-200 p-4">
                                    <div className="flex items-start justify-between gap-2">
                                        <div>
                                            <p className="text-[10px] font-bold uppercase tracking-wide text-slate-400">{tank.tank_number}</p>
                                            <h3 className="mt-1 text-sm font-extrabold text-slate-800">{tank.fuel_type}</h3>
                                        </div>
                                        <span className="rounded-lg bg-slate-100 px-2 py-1 text-[10px] font-bold capitalize text-slate-600">
                                            {tank.last_reading_source}
                                        </span>
                                    </div>
                                    <div className="mt-4">
                                        <div className="mb-1.5 flex justify-between text-xs">
                                            <span className="font-bold text-slate-700">{formatLiters(tank.current_level_liters)}</span>
                                            <span className="text-slate-500">of {formatLiters(tank.capacity_liters)}</span>
                                        </div>
                                        <div className="h-2.5 overflow-hidden rounded-full bg-slate-100">
                                            <div className="h-full rounded-full bg-orange-500 transition-all" style={{ width: `${percentage}%` }} />
                                        </div>
                                        <p className="mt-2 text-[10px] text-slate-500">
                                            Last updated: {formatDate(tank.last_updated)}
                                        </p>
                                    </div>
                                    <div className="mt-4 flex gap-2">
                                        <button
                                            onClick={() => openReconcile(tank)}
                                            className="flex-1 rounded-lg border border-slate-200 px-2 py-2 text-[10px] font-bold text-slate-700 hover:bg-slate-50"
                                        >
                                            <ClipboardCheck className="mr-1 inline h-3.5 w-3.5" /> Physical reading
                                        </button>
                                        <button
                                            onClick={() => openDelivery(tank)}
                                            className="flex-1 rounded-lg border border-slate-200 px-2 py-2 text-[10px] font-bold text-slate-700 hover:bg-slate-50"
                                        >
                                            <Truck className="mr-1 inline h-3.5 w-3.5" /> Record delivery
                                        </button>
                                    </div>
                                    <div className="mt-3 space-y-1 border-t border-slate-100 pt-3 text-[10px] text-slate-500">
                                        <p>
                                            Latest physical variance: {latestReconciliation
                                                ? `${latestReconciliation.variance_liters > 0 ? '+' : ''}${formatLiters(latestReconciliation.variance_liters)}`
                                                : 'No readings recorded'}
                                        </p>
                                        <p>
                                            Latest delivery: {latestDelivery
                                                ? `${formatLiters(latestDelivery.quantity_liters)} · ${latestDelivery.supplier_name}`
                                                : 'No deliveries recorded'}
                                        </p>
                                    </div>
                                </article>
                            );
                        })}
                    </div>
                )}
            </section>

            <section className="rounded-2xl border border-slate-100 bg-white p-5 shadow-xs">
                <h3 className="text-sm font-extrabold text-slate-800">Recorded Deliveries</h3>
                {deliveryRows.length === 0 ? (
                    <p className="mt-3 text-xs text-slate-500">No delivery receipts are saved for this pump.</p>
                ) : (
                    <div className="mt-3 overflow-x-auto">
                        <table className="w-full min-w-[650px] text-left text-xs">
                            <thead className="bg-slate-50 text-[10px] uppercase tracking-wide text-slate-500">
                                <tr>
                                    <th className="p-3">Received</th>
                                    <th className="p-3">Tank</th>
                                    <th className="p-3">Supplier</th>
                                    <th className="p-3">Quantity</th>
                                    <th className="p-3">Reference / Vehicle</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                                {deliveryRows.map(({ tank, delivery }) => (
                                    <tr key={delivery.id}>
                                        <td className="p-3 text-slate-600">{formatDate(delivery.created_at)}</td>
                                        <td className="p-3 font-bold text-slate-700">{tank.tank_number}</td>
                                        <td className="p-3 text-slate-600">{delivery.supplier_name}</td>
                                        <td className="p-3 font-bold text-slate-700">{formatLiters(delivery.quantity_liters)}</td>
                                        <td className="p-3 text-slate-600">
                                            {[delivery.delivery_reference, delivery.vehicle_number].filter(Boolean).join(' · ') || '—'}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </section>

            {modal && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4" role="presentation">
                    <form onSubmit={submit} className="w-full max-w-lg rounded-2xl bg-white p-5 shadow-xl" role="dialog" aria-modal="true">
                        <div className="mb-4 flex items-center justify-between">
                            <h3 className="text-sm font-extrabold text-slate-800">
                                {modal === 'create' ? 'Add storage tank' : modal === 'reconcile' ? 'Record physical tank reading' : 'Record tank delivery'}
                            </h3>
                            <button type="button" onClick={closeModal} disabled={saving} aria-label="Close dialog">
                                <X className="h-4 w-4 text-slate-500" />
                            </button>
                        </div>

                        {modal === 'create' && (
                            <div className="grid gap-3 sm:grid-cols-2">
                                <label className="text-xs font-bold text-slate-600">
                                    Tank number / name
                                    <input required maxLength={100} value={createForm.tank_number} onChange={event => setCreateForm(current => ({ ...current, tank_number: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                                <label className="text-xs font-bold text-slate-600">
                                    Fuel type
                                    <input required maxLength={100} value={createForm.fuel_type} onChange={event => setCreateForm(current => ({ ...current, fuel_type: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                                <label className="text-xs font-bold text-slate-600">
                                    Capacity (L)
                                    <input required type="number" min="0.01" step="any" value={createForm.capacity_liters} onChange={event => setCreateForm(current => ({ ...current, capacity_liters: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                                <label className="text-xs font-bold text-slate-600">
                                    Opening physical level (L)
                                    <input required type="number" min="0" step="any" value={createForm.current_level_liters} onChange={event => setCreateForm(current => ({ ...current, current_level_liters: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                            </div>
                        )}

                        {modal === 'reconcile' && activeTank && (
                            <div className="space-y-3">
                                <p className="text-xs text-slate-500">
                                    {activeTank.tank_number} · {activeTank.fuel_type} · capacity {formatLiters(activeTank.capacity_liters)}
                                </p>
                                <label className="block text-xs font-bold text-slate-600">
                                    Measured physical level (L)
                                    <input required type="number" min="0" max={activeTank.capacity_liters} step="any" value={measuredLevel} onChange={event => setMeasuredLevel(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                                <label className="block text-xs font-bold text-slate-600">
                                    Note (optional)
                                    <textarea maxLength={500} value={reconcileNote} onChange={event => setReconcileNote(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" rows={3} />
                                </label>
                                <p className="text-[11px] text-amber-700">This records a manual measurement and its variance from the last saved level; it is not a sensor reading.</p>
                            </div>
                        )}

                        {modal === 'delivery' && activeTank && (
                            <div className="grid gap-3 sm:grid-cols-2">
                                <label className="text-xs font-bold text-slate-600">
                                    Delivered quantity (L)
                                    <input required type="number" min="0.01" step="any" value={deliveryForm.quantity_liters} onChange={event => setDeliveryForm(current => ({ ...current, quantity_liters: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                                <label className="text-xs font-bold text-slate-600">
                                    Supplier
                                    <input required maxLength={150} value={deliveryForm.supplier_name} onChange={event => setDeliveryForm(current => ({ ...current, supplier_name: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                                <label className="text-xs font-bold text-slate-600">
                                    Delivery / invoice reference
                                    <input maxLength={100} value={deliveryForm.delivery_reference} onChange={event => setDeliveryForm(current => ({ ...current, delivery_reference: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                                <label className="text-xs font-bold text-slate-600">
                                    Vehicle number
                                    <input maxLength={30} value={deliveryForm.vehicle_number} onChange={event => setDeliveryForm(current => ({ ...current, vehicle_number: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" />
                                </label>
                                <label className="text-xs font-bold text-slate-600 sm:col-span-2">
                                    Notes (optional)
                                    <textarea maxLength={500} value={deliveryForm.notes} onChange={event => setDeliveryForm(current => ({ ...current, notes: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2" rows={2} />
                                </label>
                                <p className="text-[11px] text-amber-700 sm:col-span-2">
                                    The receipt is saved as entered and added to the current level. Verify the delivered quantity before saving; capacity is enforced.
                                </p>
                            </div>
                        )}

                        <div className="mt-5 flex justify-end gap-2">
                            <button type="button" onClick={closeModal} disabled={saving} className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-bold text-slate-600">Cancel</button>
                            <button type="submit" disabled={saving} className="rounded-lg bg-primary px-4 py-2 text-xs font-bold text-white disabled:opacity-50">
                                {saving ? 'Saving…' : 'Save to station records'}
                            </button>
                        </div>
                    </form>
                </div>
            )}
        </div>
    );
}
