"""Read invoice documents into text, entirely in memory and on this machine.

* PDF  – the embedded text layer is used when a page has one (fast, exact); pages without text (scans) are rendered
         and read with OCR.
* Image (PNG, JPG, TIFF, BMP, WEBP) – read with OCR.

OCR uses RapidOCR (ONNX models bundled with the package), so no document is sent to an external service.
"""
from __future__ import annotations

import io
import logging
import threading
from dataclasses import dataclass, field

from app.core.errors import FileValidationError
from app.ingest.readers import UploadedFile

log = logging.getLogger(__name__)

PDF_EXT = {".pdf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
INVOICE_EXTENSIONS = PDF_EXT | IMAGE_EXT

MAX_PAGES = 10  # pages read per invoice
MIN_TEXT_CHARS = 40  # a page with less embedded text than this is treated as a scan
RENDER_SCALE = 200 / 72  # 200 dpi for OCR
MAX_OCR_SIDE = 2800  # larger images are scaled down before OCR (speed; accuracy is unaffected at this size)
MAX_IMAGE_PIXELS = 80_000_000  # decompression-bomb guard

_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".bmp": (b"BM",),
    ".webp": (b"RIFF",),
}


class OcrUnavailable(RuntimeError):
    pass


@dataclass
class Extraction:
    text: str = ""
    pages: int = 0
    ocr_pages: int = 0
    ocr_confidence: float | None = None  # mean confidence of OCR'd text, 0-1
    warnings: list[str] = field(default_factory=list)

    @property
    def method(self) -> str:
        if not self.pages:
            return "not read"
        if self.ocr_pages == 0:
            return "PDF text layer"
        if self.ocr_pages == self.pages:
            return "OCR"
        return "PDF text layer + OCR"


_engine = None
_engine_lock = threading.Lock()


def _ocr_engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:  # pragma: no cover - depends on the installation
                raise OcrUnavailable("The OCR engine (rapidocr_onnxruntime) is not installed on the server.") from exc
            _engine = RapidOCR()
        return _engine


def _lines_from_boxes(result) -> tuple[list[str], list[float]]:
    """Group OCR text boxes into reading-order lines (boxes whose vertical centres are close share a line)."""
    boxes = []
    for box, text, conf in result or []:
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        boxes.append({"y": sum(ys) / 4, "h": max(ys) - min(ys), "x": min(xs), "text": text, "conf": float(conf)})
    boxes.sort(key=lambda b: (b["y"], b["x"]))
    lines: list[list[dict]] = []
    for b in boxes:
        if lines and abs(lines[-1][0]["y"] - b["y"]) <= max(6.0, 0.5 * min(lines[-1][0]["h"], b["h"])):
            lines[-1].append(b)
        else:
            lines.append([b])
    # Two spaces between boxes keep separate columns apart for the field parser.
    return ["  ".join(b["text"] for b in sorted(ln, key=lambda b: b["x"])) for ln in lines], [b["conf"] for b in boxes]


def _ocr_image(img) -> tuple[str, list[float]]:
    import numpy as np

    img = img.convert("RGB")
    scale = MAX_OCR_SIDE / max(img.size)
    if scale < 1:
        img = img.resize((int(img.width * scale), int(img.height * scale)))
    engine = _ocr_engine()
    with _engine_lock:  # one OCR call at a time; the model is shared
        result, _ = engine(np.array(img))
    lines, confs = _lines_from_boxes(result)
    return "\n".join(lines), confs


def _check(f: UploadedFile) -> None:
    if f.extension not in INVOICE_EXTENSIONS:
        raise FileValidationError(
            f"'{f.name}' is not a supported invoice type. Allowed: {', '.join(sorted(INVOICE_EXTENSIONS))}."
        )
    if f.size == 0:
        raise FileValidationError(f"'{f.name}' is empty.")
    if not f.data.startswith(_SIGNATURES[f.extension]):
        raise FileValidationError(f"'{f.name}' does not look like a valid {f.extension} file.")


def _read_pdf(f: UploadedFile, out: Extraction, confs: list[float]) -> None:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(f.data)
    except pdfium.PdfiumError as exc:
        raise FileValidationError(f"'{f.name}' could not be opened as a PDF (it may be password-protected or corrupt).") from exc
    try:
        total = len(pdf)
        if total > MAX_PAGES:
            out.warnings.append(f"Only the first {MAX_PAGES} of {total} pages were read.")
        texts = []
        for i in range(min(total, MAX_PAGES)):
            page = pdf[i]
            text = page.get_textpage().get_text_range()
            if len(text.strip()) < MIN_TEXT_CHARS:
                try:
                    text, page_confs = _ocr_image(page.render(scale=RENDER_SCALE).to_pil())
                    confs += page_confs
                    out.ocr_pages += 1
                except OcrUnavailable as exc:
                    out.warnings.append(f"Page {i + 1} is scanned but could not be OCR'd: {exc}")
            texts.append(text)
            out.pages += 1
        out.text = "\n".join(texts)
    finally:
        pdf.close()


def _read_image(f: UploadedFile, out: Extraction, confs: list[float]) -> None:
    from PIL import Image, ImageSequence

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        img = Image.open(io.BytesIO(f.data))
        frames = [fr.copy() for _, fr in zip(range(MAX_PAGES), ImageSequence.Iterator(img))]
    except Exception as exc:  # noqa: BLE001 - Pillow raises many types, including DecompressionBombError
        raise FileValidationError(f"'{f.name}' could not be read as an image.") from exc
    texts = []
    for frame in frames:  # multi-page TIFFs have several frames
        try:
            text, frame_confs = _ocr_image(frame)
        except OcrUnavailable as exc:
            out.warnings.append(str(exc))
            break
        texts.append(text)
        confs += frame_confs
        out.pages += 1
        out.ocr_pages += 1
    out.text = "\n".join(texts)


def read_document(f: UploadedFile) -> Extraction:
    """Text of an invoice document. Raises FileValidationError for unsupported or unreadable files."""
    _check(f)
    out, confs = Extraction(), []
    if f.extension in PDF_EXT:
        _read_pdf(f, out, confs)
    else:
        _read_image(f, out, confs)
    if confs:
        out.ocr_confidence = round(sum(confs) / len(confs), 3)
    if not out.text.strip():
        out.warnings.append("No text could be read from the document.")
    return out
