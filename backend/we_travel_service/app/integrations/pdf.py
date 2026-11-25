import io
from datetime import datetime


class PDFClient:
    @staticmethod
    def generate_invoice(
        invoice_number: str,
        booking_id: str,
        customer_email: str,
        total_price: float,
        deposit_paid: float,
        balance_due: float,
        currency: str = "USD",
        issued_at: datetime = None,
    ) -> bytes:
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.lib import colors
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import cm
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        except ImportError:
            raise RuntimeError("reportlab not installed")

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=2 * cm, bottomMargin=2 * cm)
        styles = getSampleStyleSheet()
        # DD/MM/YYYY like the emails (client feedback 25/11 #2.4).
        issued = (issued_at or datetime.utcnow()).strftime("%d/%m/%Y")

        header_style = ParagraphStyle("header", fontSize=22, fontName="Helvetica-Bold", textColor=colors.HexColor("#111827"))
        sub_style = ParagraphStyle("sub", fontSize=10, fontName="Helvetica", textColor=colors.HexColor("#6B7280"))
        label_style = ParagraphStyle("label", fontSize=10, fontName="Helvetica-Bold", textColor=colors.HexColor("#374151"))

        story = [
            Paragraph("Artchitectours", header_style),
            Paragraph("Architecture & Cultural Travel", sub_style),
            Spacer(1, 0.5 * cm),
            Paragraph(f"<b>INVOICE</b>  {invoice_number}", ParagraphStyle("inv", fontSize=16, fontName="Helvetica-Bold", textColor=colors.HexColor("#0EA5B7"))),
            Spacer(1, 0.3 * cm),
            Paragraph(f"Issued: {issued}", sub_style),
            Paragraph(f"Booking ID: {booking_id}", sub_style),
            Paragraph(f"Customer: {customer_email}", sub_style),
            Spacer(1, 0.8 * cm),
        ]

        table_data = [
            ["Description", "Amount"],
            ["Total Trip Price", f"{currency} {total_price:,.2f}"],
            ["Deposit Paid", f"{currency} {deposit_paid:,.2f}"],
            ["Balance Due", f"{currency} {balance_due:,.2f}"],
        ]

        table = Table(table_data, colWidths=[12 * cm, 5 * cm])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111827")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 11),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F0FDFA")),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("TEXTCOLOR", (0, -1), (-1, -1), colors.HexColor("#0EA5B7")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E7EB")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#F9FAFB")]),
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ("LEFTPADDING", (0, 0), (-1, -1), 12),
            ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ]))

        story.append(table)
        story.append(Spacer(1, 1 * cm))
        story.append(Paragraph("Thank you for traveling with Artchitectours.", sub_style))
        story.append(Paragraph("For any questions, contact us at hello@artchitectours.com", sub_style))

        doc.build(story)
        return buffer.getvalue()
