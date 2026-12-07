"""
Subscription & Udhaar GST Invoice Service
=========================================
Handles GST (18% = 9% CGST + 9% SGST) calculation, sequential invoice
numbering, and ReportLab A4 PDF generation for FuelFlux SaaS billing and
B2B Udhaar fleet invoices.
"""

from datetime import datetime, timezone
from io import BytesIO
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.db.models.pump import Pump
from src.db.models.subscription import (
    PumpSubscription,
    SubscriptionInvoice,
    SubscriptionPayment,
    SubscriptionPlan,
)
from src.db.models.udhaar import UdhaarCustomer, UdhaarInvoice, UdhaarTransaction
from src.db.models.user import User


def compute_gst_breakdown(base_amount: float, gst_rate: float = 18.0) -> dict:
    """Calculate GST breakdown (CGST + SGST split) cleanly in INR."""
    subtotal = round(float(base_amount or 0.0), 2)
    rate = float(gst_rate or 0.0)
    cgst_rate = round(rate / 2.0, 2)
    sgst_rate = round(rate / 2.0, 2)
    cgst_amount = round(subtotal * (cgst_rate / 100.0), 2)
    sgst_amount = round(subtotal * (sgst_rate / 100.0), 2)
    gst_amount = round(cgst_amount + sgst_amount, 2)
    total_amount = round(subtotal + gst_amount, 2)
    return {
        "subtotal_amount": subtotal,
        "gst_rate": rate,
        "cgst_rate": cgst_rate,
        "sgst_rate": sgst_rate,
        "cgst_amount": cgst_amount,
        "sgst_amount": sgst_amount,
        "gst_amount": gst_amount,
        "total_amount": total_amount,
        "amount_paise": int(round(total_amount * 100)),
    }


async def generate_subscription_invoice_number() -> str:
    """Generate sequential FuelFlux subscription invoice number FF-SUB-YYYY-XXXX."""
    year = datetime.now(timezone.utc).year
    prefix = f"FF-SUB-{year}-"
    existing = await SubscriptionInvoice.find(
        {"invoice_number": {"$regex": f"^{prefix}"}}
    ).sort("-issued_at").limit(1).to_list()
    next_seq = 1
    if existing and existing[0].invoice_number:
        try:
            next_seq = int(existing[0].invoice_number.split("-")[-1]) + 1
        except Exception:
            next_seq = (await SubscriptionInvoice.find().count()) + 1
    else:
        count = await SubscriptionInvoice.find().count()
        next_seq = count + 1
    return f"{prefix}{next_seq:04d}"


async def create_subscription_invoice(
    *,
    plan: SubscriptionPlan,
    sub: PumpSubscription,
    payment: SubscriptionPayment,
    user: User,
    pump: Optional[Pump],
) -> SubscriptionInvoice:
    """Create and persist a GST tax invoice for a verified subscription payment."""
    existing = await SubscriptionInvoice.find_one(SubscriptionInvoice.payment_id == payment.id)
    if existing:
        return existing

    gst_rate = float(getattr(plan, "gst_rate", 18.0) or 18.0)
    base_amount = payment.subtotal_amount
    if base_amount is None:
        # Derive base from total if created by legacy path
        base_amount = round(payment.amount / (1.0 + gst_rate / 100.0), 2) if gst_rate else payment.amount

    breakdown = compute_gst_breakdown(base_amount, gst_rate)
    inv_no = await generate_subscription_invoice_number()
    pay_method = getattr(payment, "payment_method", None) or ("manual_receipt" if payment.is_manual else "razorpay")
    tx_ref = getattr(payment, "transaction_reference", None) or payment.razorpay_payment_id

    invoice = SubscriptionInvoice(
        invoice_number=inv_no,
        pump_id=payment.pump_id,
        owner_id=payment.owner_id,
        pump_subscription_id=sub.id,
        payment_id=payment.id,
        plan_id=plan.id,
        plan_name=plan.name,
        billing_cycle=payment.billing_cycle,
        subtotal_amount=breakdown["subtotal_amount"],
        gst_rate=breakdown["gst_rate"],
        cgst_amount=breakdown["cgst_amount"],
        sgst_amount=breakdown["sgst_amount"],
        gst_amount=breakdown["gst_amount"],
        total_amount=breakdown["total_amount"],
        currency=payment.currency or "INR",
        infrastructure_note=getattr(
            plan,
            "infrastructure_cost_note",
            "Infrastructure (edge cameras, servers & cloud hosting) billed separately",
        ),
        razorpay_order_id=payment.razorpay_order_id,
        razorpay_payment_id=payment.razorpay_payment_id,
        payment_method=pay_method,
        transaction_reference=tx_ref,
        status="paid",
        issued_at=payment.paid_at or datetime.now(timezone.utc),
        period_start=sub.start_date,
        period_end=sub.end_date,
        recipient_name=user.full_name or user.email,
        recipient_email=user.email,
        pump_name=pump.name if pump else "Station Pump",
    )
    await invoice.insert()

    payment.invoice_id = invoice.id
    payment.subtotal_amount = breakdown["subtotal_amount"]
    payment.gst_amount = breakdown["gst_amount"]
    payment.gst_rate = breakdown["gst_rate"]
    await payment.save()

    return invoice


def subscription_invoice_to_dict(inv: SubscriptionInvoice) -> dict:
    """Serialize SubscriptionInvoice consistently across owner & admin endpoints."""
    return {
        "id": str(inv.id),
        "invoice_number": inv.invoice_number,
        "pump_id": str(inv.pump_id),
        "pump_name": inv.pump_name,
        "plan_id": str(inv.plan_id),
        "plan_name": inv.plan_name,
        "billing_cycle": inv.billing_cycle,
        "subtotal_amount": inv.subtotal_amount,
        "gst_rate": inv.gst_rate,
        "cgst_amount": inv.cgst_amount,
        "sgst_amount": inv.sgst_amount,
        "gst_amount": inv.gst_amount,
        "total_amount": inv.total_amount,
        "currency": inv.currency,
        "infrastructure_note": inv.infrastructure_note,
        "razorpay_order_id": inv.razorpay_order_id,
        "razorpay_payment_id": inv.razorpay_payment_id,
        "payment_method": getattr(inv, "payment_method", "razorpay"),
        "transaction_reference": getattr(inv, "transaction_reference", None) or inv.razorpay_payment_id,
        "status": inv.status,
        "issued_at": inv.issued_at.isoformat() if inv.issued_at else None,
        "period_start": inv.period_start.isoformat() if inv.period_start else None,
        "period_end": inv.period_end.isoformat() if inv.period_end else None,
        "recipient_name": inv.recipient_name,
        "recipient_email": inv.recipient_email,
    }


def _fmt_inr(value: float) -> str:
    return f"INR {value:,.2f}"


def _fmt_date(dt: Optional[datetime]) -> str:
    if not dt:
        return "N/A"
    return dt.strftime("%d %b %Y")


def render_subscription_invoice_pdf(inv: SubscriptionInvoice) -> bytes:
    """Render a GST-compliant A4 tax invoice PDF for a FuelFlux SaaS subscription."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("FFTitle", parent=styles["Heading1"], fontSize=18, textColor=colors.HexColor("#0f172a"), spaceAfter=4)
    sub_style = ParagraphStyle("FFSub", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#64748b"))
    section_style = ParagraphStyle("FFSec", parent=styles["Heading3"], fontSize=10, textColor=colors.HexColor("#ea580c"), spaceBefore=10, spaceAfter=4)
    normal_style = ParagraphStyle("FFBody", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#1e293b"), leading=14)

    elements = [
        Paragraph("FUELFLUX TECHNOLOGIES PRIVATE LIMITED", title_style),
        Paragraph("TAX INVOICE (SAC: 998314 — Cloud SaaS & Station Automation) · GSTIN: 24AAACF9999K1Z5", sub_style),
        Spacer(1, 8),
    ]

    pay_method_label = (
        "Manual Bank / UPI Receipt"
        if getattr(inv, "payment_method", "") == "manual_receipt"
        else "Razorpay Online"
    )
    tx_ref = getattr(inv, "transaction_reference", None) or inv.razorpay_payment_id or "-"
    meta_table = Table(
        [
            ["Invoice Number:", inv.invoice_number, "Invoice Date:", _fmt_date(inv.issued_at)],
            ["Status:", inv.status.upper(), "Billing Cycle:", inv.billing_cycle.capitalize()],
            ["Billed To:", inv.recipient_name or "-", "Email:", inv.recipient_email or "-"],
            ["Station / Pump:", inv.pump_name or str(inv.pump_id), "Service Period:", f"{_fmt_date(inv.period_start)} to {_fmt_date(inv.period_end)}"],
            ["Payment Method:", pay_method_label, "Payment Reference:", tx_ref],
        ],
        colWidths=[32 * mm, 55 * mm, 32 * mm, 55 * mm],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#1e293b")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.extend([meta_table, Spacer(1, 14), Paragraph("ITEMIZED CHARGES (INR)", section_style)])

    half_rate = round(inv.gst_rate / 2.0, 2)
    items_table = Table(
        [
            ["Description", "SAC", "Qty", "Amount (INR)"],
            [f"FuelFlux Subscription — {inv.plan_name} ({inv.billing_cycle})", "998314", "1", _fmt_inr(inv.subtotal_amount)],
            [f"CGST @ {half_rate:.1f}%", "-", "-", _fmt_inr(inv.cgst_amount)],
            [f"SGST @ {half_rate:.1f}%", "-", "-", _fmt_inr(inv.sgst_amount)],
            ["TOTAL PAYABLE (INCL. 18% GST)", "", "", _fmt_inr(inv.total_amount)],
        ],
        colWidths=[92 * mm, 24 * mm, 16 * mm, 42 * mm],
    )
    items_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#fff7ed")),
                ("TEXTCOLOR", (0, -1), (-1, -1), colors.HexColor("#c2410c")),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
                ("PADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    elements.extend([items_table, Spacer(1, 14)])

    if inv.razorpay_payment_id or inv.razorpay_order_id:
        elements.append(
            Paragraph(
                f"<b>Payment Reference:</b> Order {inv.razorpay_order_id or '-'} · Payment {inv.razorpay_payment_id or 'Verified'}",
                normal_style,
            )
        )
    elements.append(Spacer(1, 6))
    elements.append(Paragraph(f"<b>Costing Note:</b> {inv.infrastructure_note}", normal_style))
    elements.append(Spacer(1, 14))
    elements.append(Paragraph("This is a computer-generated GST tax invoice and does not require a physical signature.", sub_style))

    doc.build(elements)
    return buf.getvalue()


def render_udhaar_invoice_pdf(
    *,
    invoice: UdhaarInvoice,
    customer: Optional[UdhaarCustomer],
    transactions: list[UdhaarTransaction],
    pump_name: str,
) -> bytes:
    """Render an A4 PDF invoice for a B2B Fleet Udhaar billing cycle."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("UTitle", parent=styles["Heading1"], fontSize=17, textColor=colors.HexColor("#0f172a"), spaceAfter=4)
    sub_style = ParagraphStyle("USub", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#64748b"))

    inv_no = invoice.invoice_number or f"FF-UDH-{invoice.generated_at.year}-{str(invoice.id)[-6:].upper()}"
    elements = [
        Paragraph(f"{pump_name.upper()} — FLEET CREDIT INVOICE", title_style),
        Paragraph(f"Invoice #: {inv_no} · Generated: {_fmt_date(invoice.generated_at)} · Status: {invoice.status.upper()}", sub_style),
        Spacer(1, 8),
    ]

    info = Table(
        [
            ["Fleet Customer:", customer.name if customer else "Fleet Account", "Phone:", (customer.contact_phone if customer else None) or "-"],
            ["Billing Cycle:", f"{_fmt_date(invoice.cycle_start)} to {_fmt_date(invoice.cycle_end)}", "Email:", (customer.contact_email if customer else None) or "-"],
        ],
        colWidths=[32 * mm, 58 * mm, 24 * mm, 64 * mm],
    )
    info.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.extend([info, Spacer(1, 12)])

    txn_rows = [["Date", "Fuel / Item", "Slip #", "Qty", "Amount (INR)"]]
    for txn in transactions[:60]:
        txn_rows.append(
            [
                _fmt_date(txn.created_at),
                txn.item_name or "Fuel",
                txn.slip_number or "-",
                f"{txn.quantity:.2f}",
                _fmt_inr(txn.amount),
            ]
        )
    if len(transactions) == 0:
        txn_rows.append(["-", "Cycle Fuel Charges", "-", "-", _fmt_inr(invoice.total_amount)])

    net_due = max(
        0.0,
        round((invoice.rounded_amount or invoice.total_amount) + (invoice.late_interest_applied or 0.0) - (invoice.deposit_utilized or 0.0), 2),
    )
    txn_rows.append(["", "", "", "Subtotal", _fmt_inr(invoice.rounded_amount or invoice.total_amount)])
    if invoice.total_tax:
        txn_rows.append(["", "", "", "GST Total", _fmt_inr(invoice.total_tax)])
    if invoice.late_interest_applied:
        txn_rows.append(["", "", "", "Late Interest", _fmt_inr(invoice.late_interest_applied)])
    if invoice.deposit_utilized:
        txn_rows.append(["", "", "", "Deposit Used", f"-{_fmt_inr(invoice.deposit_utilized)}"])
    txn_rows.append(["", "", "", "NET PAYABLE", _fmt_inr(net_due)])

    tbl = Table(txn_rows, colWidths=[30 * mm, 52 * mm, 28 * mm, 28 * mm, 40 * mm])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#fff7ed")),
                ("TEXTCOLOR", (0, -1), (-1, -1), colors.HexColor("#c2410c")),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.extend([tbl, Spacer(1, 10), Paragraph("Generated by FuelFlux Billing Engine.", sub_style)])

    doc.build(elements)
    return buf.getvalue()
