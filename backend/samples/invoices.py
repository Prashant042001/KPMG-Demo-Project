"""Synthetic invoice documents for testing and demonstrating invoice validation.

The invoices refer to rows of the synthetic source file (``samples/synthetic.py``: invoice ``INV-000i`` is paid to
'Synthetic Vendor {i % 5 + 1}' for ``1000 + 10 * i``). Bank details come from the same deterministic vendor master
the Master Database uses. Each invoice demonstrates one outcome:

=====================  ===========================================  =============================
File                   Scenario                                     Expected result
=====================  ===========================================  =============================
INV-0002.pdf           everything agrees                            Matched
INV-0003.pdf           invoice total R 900.00, R 1,030.00 paid      Exception: overpaid R 130.00
INV-0004.pdf           issued by a different vendor                 Exception: vendor
INV-0005.pdf           different bank account on the invoice        Exception: bank details
INV-0099.pdf           invoice number not in the payment data       Not in data
INV-0006_scan.tif      2-page black-and-white scan (CCITT G4 TIFF)  Matched (read with OCR)
=====================  ===========================================  =============================

Run ``python -m samples.invoices`` from the ``backend`` folder to write them to ``samples/output/invoices``.
"""
from __future__ import annotations

import io
from pathlib import Path

from app.output.master_layout import vendor_values

PAGE_W, PAGE_H = 595, 842  # A4 in points


def _paid(i: int) -> tuple[str, float]:
    return f"Synthetic Vendor {i % 5 + 1}", 1000.0 + 10 * i


def _money(v: float) -> str:
    return f"R {v:,.2f}"


def invoice_lines(number: str, vendor: str, total: float, bank: dict, date: str = "15 March 2025") -> list[tuple]:
    """(x, y, size, bold, text) items of a one-page invoice, y measured from the top."""
    net = round(total / 1.15, 2)
    vat = round(total - net, 2)
    return [
        (50, 60, 16, True, f"{vendor} (Pty) Ltd"),
        (50, 80, 9, False, "12 Synthetic Road, Johannesburg, 2001"),
        (50, 94, 9, False, "VAT Reg No: 4000000000"),
        (400, 60, 18, True, "TAX INVOICE"),
        (400, 84, 10, False, f"Invoice No: {number}"),
        (400, 100, 10, False, f"Invoice Date: {date}"),
        (50, 150, 10, True, "Bill To:"),
        (50, 166, 10, False, "Synthetic Network Operator"),
        (50, 180, 10, False, "1 Example Street, Sandton"),
        (50, 240, 10, True, "Description"),
        (450, 240, 10, True, "Amount"),
        (50, 262, 10, False, "Site rental and services - March 2025"),
        (450, 262, 10, False, f"{net:,.2f}"),
        (330, 310, 10, False, f"Sub Total:  {_money(net)}"),
        (330, 326, 10, False, f"VAT @ 15%:  {_money(vat)}"),
        (330, 346, 12, True, f"Total Due:  {_money(total)}"),
        (50, 420, 11, True, "Banking Details"),
        (50, 438, 10, False, f"Bank: {bank['Bank Name']}"),
        (50, 452, 10, False, f"Branch Code: {bank['Bank Num']}"),
        (50, 466, 10, False, f"Account Number: {bank['Bank Account Num']}"),
        (50, 480, 10, False, f"Account Name: {vendor} (Pty) Ltd"),
        (50, 520, 9, False, f"Please use {number} as the payment reference."),
    ]


def _pdf_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text_pdf(items: list[tuple]) -> bytes:
    """A minimal one-page PDF with a real text layer (Helvetica), written without any PDF library."""
    ops = ["0.0 0.2 0.553 rg 0 0 595 6 re f 0 836 595 6 re f 0 0 0 rg"]  # thin blue bars top and bottom
    for x, y, size, bold, text in items:
        ops.append(f"BT /{'F2' if bold else 'F1'} {size} Tf {x} {PAGE_H - y} Td ({_pdf_escape(text)}) Tj ET")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
        "/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{n} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def scanned_png(items: list[tuple], scale: float = 2.0) -> bytes:
    """The same layout rendered as an image (no text layer), like a scanned paper invoice."""
    buf = io.BytesIO()
    _scan_image(items, scale).save(buf, "PNG")
    return buf.getvalue()


def scanned_tiff(pages: list[list[tuple]], dpi: tuple[int, int] = (204, 196)) -> bytes:
    """A multi-page, black-and-white, CCITT Group 4 TIFF - the format most document scanners and fax servers produce.

    Pages are rendered at the horizontal resolution and resampled vertically, so a non-square ``dpi`` (fax 'normal'
    mode is 204 x 98) gives the squashed pixels real fax images have.
    """
    from PIL import Image

    images = []
    for items in pages:
        img = _scan_image(items, dpi[0] / 72).convert("L")
        img = img.resize((img.width, round(img.height * dpi[1] / dpi[0])), Image.LANCZOS)
        images.append(img.point(lambda v: 255 if v > 150 else 0).convert("1"))
    buf = io.BytesIO()
    images[0].save(buf, "TIFF", compression="group4", dpi=dpi, save_all=True, append_images=images[1:])
    return buf.getvalue()


def remittance_lines(number: str) -> list[tuple]:
    """Second page of a scanned invoice: remittance instructions, no amounts."""
    return [
        (50, 60, 14, True, "Remittance Advice"),
        (50, 90, 10, False, f"Quote reference {number} on all payments."),
        (50, 106, 10, False, "Send proof of payment to accounts@synthetic.example"),
        (50, 122, 10, False, "Queries: Accounts Receivable, Monday to Friday."),
        (450, 800, 9, False, "Page 2 of 2"),
    ]


def _scan_image(items: list[tuple], scale: float):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    img = Image.new("RGB", (int(PAGE_W * scale), int(PAGE_H * scale)), (250, 249, 245))
    draw = ImageDraw.Draw(img)

    def font(size: float, bold: bool):
        for name in (("arialbd.ttf" if bold else "arial.ttf"), ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")):
            try:
                return ImageFont.truetype(name, int(size * scale))
            except OSError:
                continue
        return ImageFont.load_default()

    for x, y, size, bold, text in items:
        draw.text((x * scale, (y - size) * scale), text, fill=(25, 25, 30), font=font(size, bold))
    return img.filter(ImageFilter.GaussianBlur(0.6))


def demo_invoices() -> dict[str, bytes]:
    files: dict[str, bytes] = {}

    v, amt = _paid(2)
    files["INV-0002.pdf"] = text_pdf(invoice_lines("INV-0002", v, amt, vendor_values(v)))

    v, _ = _paid(3)
    files["INV-0003.pdf"] = text_pdf(invoice_lines("INV-0003", v, 900.00, vendor_values(v)))

    v, amt = _paid(4)
    files["INV-0004.pdf"] = text_pdf(invoice_lines("INV-0004", "Synthetic Holdings", amt, vendor_values("Synthetic Holdings")))

    v, amt = _paid(5)
    bank = {**vendor_values(v), "Bank Account Num": "62000011112"}
    files["INV-0005.pdf"] = text_pdf(invoice_lines("INV-0005", v, amt, bank))

    files["INV-0099.pdf"] = text_pdf(invoice_lines("INV-0099", "Synthetic Vendor 2", 4500.00, vendor_values("Synthetic Vendor 2")))

    v, amt = _paid(6)
    files["INV-0006_scan.tif"] = scanned_tiff([invoice_lines("INV-0006", v, amt, vendor_values(v)), remittance_lines("INV-0006")])
    return files


if __name__ == "__main__":
    target = Path(__file__).resolve().parent / "output" / "invoices"
    target.mkdir(parents=True, exist_ok=True)
    for name, content in demo_invoices().items():
        (target / name).write_bytes(content)
        print(target / name)
