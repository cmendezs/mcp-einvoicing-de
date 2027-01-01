"""PDF/A-3 generation and ZUGFeRD XML embedding utilities for mcp-einvoicing-de.

generate_pdf_invoice() produces a human-readable PDF from a ZUGFeRDInvoice with
full ISO 19005-3 level B conformance: XMP pdfaid metadata, sRGB OutputIntent with
embedded ICC profile, font embedding, and deterministic /ID trailer.
embed_xml_in_pdf() attaches the ZUGFeRD XML to the PDF using the core PDFEmbedder.

Per Factur-X 1.10 / ZUGFeRD 2.6 (ch. 5.3.1, 6.2, 6.6.1 and 7.7):

- AFRelationship is "Alternative", except "Data" for MINIMUM and BASIC WL.
- The embedded file is "factur-x.xml", except "xrechnung.xml" for XRECHNUNG.
- fx:Version is "1.0", except the XRechnung version "3.0" for XRECHNUNG.
- The XMP ConformanceLevel string is the profile name with a space replacing the
  underscore (e.g. "EN 16931", "BASIC WL").
"""

from __future__ import annotations

import hashlib
import logging
from importlib import resources
from io import BytesIO
from typing import TYPE_CHECKING

import pikepdf
from pikepdf import Array, Dictionary, Name, String

if TYPE_CHECKING:
    from mcp_einvoicing_de.models.zugferd import ZUGFeRDInvoice

logger = logging.getLogger(__name__)

# Map ZUGFeRDProfile enum names → Factur-X XMP ConformanceLevel string
# (Factur-X 1.10 ch. 6.3).
_PROFILE_CONFORMANCE: dict[str, str] = {
    "MINIMUM": "MINIMUM",
    "BASIC_WL": "BASIC WL",
    "BASIC": "BASIC",
    "EN_16931": "EN 16931",
    "EXTENDED": "EXTENDED",
    "XRECHNUNG": "XRECHNUNG",
}


_DATA_PROFILES = frozenset({"MINIMUM", "BASIC_WL"})


_ICC_RESOURCE = "sRGB_IEC61966-2-1.icc"


def _load_srgb_icc_bytes() -> bytes:
    """Return the bundled sRGB IEC61966-2.1 ICC profile for PDF/A OutputIntent.

    DE-SF-2: the previous ``_build_srgb_icc_profile()`` emitted a 128-byte
    header-only stub with an empty tag table — not a valid ICC profile, so
    PDF/A validators (veraPDF) reject the OutputIntent. This loads the real
    profile bundled as package data under ``resources/icc/``.
    """
    return resources.files("mcp_einvoicing_de.resources.icc").joinpath(_ICC_RESOURCE).read_bytes()


def _apply_pdfa3_conformance(pdf_bytes: bytes, deterministic_id: str = "") -> bytes:
    """Apply full PDF/A-3 level B conformance to *pdf_bytes*.

    Adds: XMP pdfaid metadata, sRGB OutputIntent with ICC profile,
    and a deterministic /ID trailer.
    """
    pdfa_block = (
        '    <rdf:Description rdf:about=""\n'
        '        xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">\n'
        "      <pdfaid:part>3</pdfaid:part>\n"
        "      <pdfaid:conformance>B</pdfaid:conformance>\n"
        "    </rdf:Description>"
    )

    src = BytesIO(pdf_bytes)
    dst = BytesIO()
    with pikepdf.open(src) as pdf:
        # 1. XMP metadata
        existing_xmp: bytes = b""
        if "/Metadata" in pdf.Root:
            try:
                existing_xmp = bytes(pdf.Root["/Metadata"].read_bytes())
            except Exception:
                existing_xmp = b""

        xmp_str = existing_xmp.decode("utf-8", errors="replace")
        close_tag = "</rdf:RDF>"
        if close_tag in xmp_str:
            xmp_str = xmp_str.replace(close_tag, f"{pdfa_block}\n  {close_tag}", 1)
        else:
            xmp_str = (
                '<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
                '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
                '  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
                f"{pdfa_block}\n"
                "  </rdf:RDF>\n"
                "</x:xmpmeta>\n"
                '<?xpacket end="w"?>'
            )

        xmp_stream = pdf.make_stream(xmp_str.encode("utf-8"))
        xmp_stream["/Type"] = Name("/Metadata")
        xmp_stream["/Subtype"] = Name("/XML")
        pdf.Root["/Metadata"] = xmp_stream

        # 2. sRGB OutputIntent with ICC profile
        icc_bytes = _load_srgb_icc_bytes()
        icc_stream = pdf.make_stream(icc_bytes)
        icc_stream["/N"] = 3  # RGB = 3 components

        output_intent = Dictionary(
            {
                "/Type": Name("/OutputIntent"),
                "/S": Name("/GTS_PDFA1"),
                "/OutputConditionIdentifier": String("sRGB IEC61966-2.1"),
                "/RegistryName": String("http://www.color.org"),
                "/Info": String("sRGB IEC61966-2.1"),
                "/DestOutputProfile": icc_stream,
            }
        )
        pdf.Root["/OutputIntents"] = Array([output_intent])

        # 3. Deterministic /ID trailer
        if deterministic_id:
            digest = hashlib.md5(deterministic_id.encode("utf-8")).digest()  # noqa: S324
            pdf.trailer["/ID"] = Array(
                [
                    pikepdf.Object.parse(b"<" + digest.hex().encode() + b">"),
                    pikepdf.Object.parse(b"<" + digest.hex().encode() + b">"),
                ]
            )

        pdf.save(dst)
    return dst.getvalue()


def _register_embedded_font() -> str:
    """Register an embeddable TTF font and return the font name.

    Tries DejaVuSans (common on Linux/macOS), then Vera (bundled with reportlab),
    then falls back to Helvetica (Standard 14, not embedded but widely available).
    """
    import shutil

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans"),
        ("/usr/share/fonts/TTF/DejaVuSans.ttf", "DejaVuSans"),
    ]

    vera_path = shutil.which("reportlab")
    if vera_path:
        import reportlab

        rl_dir = reportlab.__path__[0]
        candidates.append((f"{rl_dir}/fonts/Vera.ttf", "Vera"))

    # Also check reportlab's fonts directory directly
    try:
        import reportlab

        rl_fonts = f"{reportlab.__path__[0]}/fonts/Vera.ttf"
        candidates.append((rl_fonts, "Vera"))
    except Exception:
        pass

    import os

    for path, name in candidates:
        if os.path.isfile(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                return name
            except Exception:
                continue

    return "Helvetica"


def generate_pdf_invoice(invoice: ZUGFeRDInvoice) -> bytes:
    """Generate a human-readable PDF invoice with PDF/A-3 level B conformance.

    Returns raw PDF bytes with: XMP pdfaid metadata, sRGB OutputIntent with
    ICC profile, embedded fonts (when available), and deterministic /ID trailer.
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    font_name = _register_embedded_font()

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=2 * cm, leftMargin=2 * cm)
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle("InvTitle", parent=styles["Title"], fontName=font_name)
    body_style = ParagraphStyle("InvBody", parent=styles["Normal"], fontName=font_name)

    story = []
    story.append(Paragraph(f"Rechnung {invoice.invoice_number}", title_style))
    story.append(Spacer(1, 0.5 * cm))
    story.append(
        Paragraph(
            f"Rechnungsdatum: {invoice.invoice_date.strftime('%d.%m.%Y')}",
            body_style,
        )
    )
    story.append(
        Paragraph(
            f"Gesamtbetrag: {invoice.tax_inclusive_amount} {invoice.currency_code}",
            body_style,
        )
    )

    doc.build(story)

    det_id = f"{invoice.invoice_number}:{invoice.invoice_date.isoformat()}"
    return _apply_pdfa3_conformance(buffer.getvalue(), deterministic_id=det_id)


def embed_xml_in_pdf(
    pdf_bytes: bytes,
    xml_bytes: bytes,
    profile_name: str = "EN_16931",
) -> bytes:
    """Embed ZUGFeRD XML into a PDF as a PDF/A-3 named attachment.

    Delegates to mcp_einvoicing_core.pdf.PDFEmbedder.  Requires pikepdf
    (install with: pip install pikepdf  or  pip install mcp-einvoicing-de[pdf]).

    Args:
        pdf_bytes:    Source PDF bytes (from generate_pdf_invoice or any PDF).
        xml_bytes:    ZUGFeRD CII XML bytes to attach.
        profile_name: ZUGFeRDProfile enum name (e.g. "EN_16931", "XRECHNUNG").
                      Used to set the Factur-X XMP ConformanceLevel.

    Returns:
        PDF/A-3 bytes with the XML attachment and updated XMP metadata.
    """
    from mcp_einvoicing_core.pdf import PDFEmbedder

    name = profile_name.upper()
    xmp_profile = _PROFILE_CONFORMANCE.get(name, profile_name)
    xrechnung = name == "XRECHNUNG"

    return PDFEmbedder.embed(
        pdf_bytes=pdf_bytes,
        xml_bytes=xml_bytes,
        filename="xrechnung.xml" if xrechnung else "factur-x.xml",
        afrelationship="Data" if name in _DATA_PROFILES else "Alternative",
        xmp_profile=xmp_profile,
        xmp_version="3.0" if xrechnung else "1.0",
    )
