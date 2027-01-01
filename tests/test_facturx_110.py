"""Factur-X 1.10 / ZUGFeRD 2.6 behaviour, checked against the release examples."""

from __future__ import annotations

import importlib.util
from io import BytesIO
from pathlib import Path

import pytest
from lxml import etree
from mcp_einvoicing_core.exceptions import DocumentGenerationError

from mcp_einvoicing_de.models.zugferd import (
    GermanTaxCategory,
    ZUGFeRDInvoice,
    ZUGFeRDLineItem,
    ZUGFeRDProfile,
)
from mcp_einvoicing_de.serializers import (
    ZUGFeRDCIIParser,
    ZUGFeRDCIISerializer,
)
from mcp_einvoicing_de.tools.invoice_convert import invoice_convert
from mcp_einvoicing_de.tools.invoice_create import invoice_create
from mcp_einvoicing_de.tools.invoice_validate import invoice_validate

_SPECS = Path(__file__).parent.parent / "specs"
_EXAMPLES = _SPECS / "examples" / "zugferd"
_saxon_required = pytest.mark.skipif(
    importlib.util.find_spec("saxonche") is None, reason="saxonche (xslt2 extra) not installed"
)


def _with(invoice: ZUGFeRDInvoice, **changes: object) -> ZUGFeRDInvoice:
    data = invoice.model_dump(exclude={"invoice_type_code"})
    return ZUGFeRDInvoice.model_validate({**data, **changes})


@_saxon_required
@pytest.mark.parametrize(
    "name",
    [
        "MINIMUM/MINIMUM_Buchungshilfe.xml",
        "BASIC_WL/BASIC-WL_Buchungshilfe.xml",
        "BASIC/BASIC_Einfach.xml",
        "EN16931/E05_01_Einfach.xml",
        "XRECHNUNG/XR02_01_Einfach.xml",
    ],
)
async def test_release_example_validates(name: str) -> None:
    result = await invoice_validate(xml_content=(_EXAMPLES / name).read_text(encoding="utf-8-sig"))
    assert result["errors"] == []


@_saxon_required
async def test_accounting_aid_validation_warns_not_e_rechnung() -> None:
    xml = (_EXAMPLES / "MINIMUM/MINIMUM_Buchungshilfe.xml").read_text(encoding="utf-8-sig")
    result = await invoice_validate(xml_content=xml)
    assert "BR-HYBRID-DE-01" in [w["rule_id"] for w in result["warnings"]]


def test_accounting_aid_defaults_to_751(minimal_invoice: ZUGFeRDInvoice) -> None:
    assert minimal_invoice.invoice_type_code == "751"
    assert _with(minimal_invoice, profile=ZUGFeRDProfile.EN_16931).invoice_type_code == "380"
    xml = ZUGFeRDCIISerializer().serialize(minimal_invoice)
    assert ZUGFeRDCIIParser().parse(xml).invoice_type_code == "751"


@pytest.mark.parametrize(
    ("profile", "code"),
    [(ZUGFeRDProfile.MINIMUM, "380"), (ZUGFeRDProfile.EN_16931, "751")],
)
def test_wrong_type_code_for_profile_is_refused(
    minimal_invoice: ZUGFeRDInvoice, profile: ZUGFeRDProfile, code: str
) -> None:
    invoice = _with(minimal_invoice, profile=profile, invoice_type_code=code)
    with pytest.raises(DocumentGenerationError, match="751"):
        ZUGFeRDCIISerializer().serialize(invoice)


async def test_create_states_accounting_aid_limit(minimal_invoice: ZUGFeRDInvoice) -> None:
    data = minimal_invoice.model_dump(mode="json", exclude={"invoice_type_code"})
    result = await invoice_create(data)
    assert "not an E-Rechnung" in result["notes"][0]


async def test_convert_switches_type_code(minimal_invoice: ZUGFeRDInvoice) -> None:
    full = _with(minimal_invoice, profile=ZUGFeRDProfile.EN_16931)
    xml = ZUGFeRDCIISerializer().serialize(full).decode()
    down = await invoice_convert("BASIC_WL", xml_content=xml, allow_data_loss=True)
    assert ">751<" in down["xml_content"]
    up = await invoice_convert("EN_16931", xml_content=down["xml_content"])
    assert ">380<" in up["xml_content"]


async def test_convert_refuses_credit_note_to_accounting_aid(
    minimal_invoice: ZUGFeRDInvoice,
) -> None:
    credit = _with(minimal_invoice, profile=ZUGFeRDProfile.EN_16931, invoice_type_code="381")
    xml = ZUGFeRDCIISerializer().serialize(credit).decode()
    result = await invoice_convert("MINIMUM", xml_content=xml, allow_data_loss=True)
    assert "381" in result["error"]


@pytest.mark.parametrize(
    ("profile", "filename", "relationship", "version"),
    [
        ("MINIMUM", "factur-x.xml", "/Data", "1.0"),
        ("BASIC_WL", "factur-x.xml", "/Data", "1.0"),
        ("EN_16931", "factur-x.xml", "/Alternative", "1.0"),
        ("XRECHNUNG", "xrechnung.xml", "/Alternative", "3.0"),
    ],
)
def test_hybrid_pdf_attachment(
    minimal_invoice: ZUGFeRDInvoice,
    profile: str,
    filename: str,
    relationship: str,
    version: str,
) -> None:
    pikepdf = pytest.importorskip("pikepdf")
    from mcp_einvoicing_core.pdf import PDFEmbedder

    from mcp_einvoicing_de.utils.pdf import embed_xml_in_pdf, generate_pdf_invoice

    hybrid = embed_xml_in_pdf(generate_pdf_invoice(minimal_invoice), b"<x/>", profile)
    with pikepdf.open(BytesIO(hybrid)) as pdf:
        spec = pdf.Root.AF[0]
        assert (str(spec.F), str(spec.AFRelationship)) == (filename, relationship)
    info = PDFEmbedder.identify(hybrid)
    assert (info["document_filename"], info["version"]) == (filename, version)


async def test_pdf_with_ubl_is_refused(minimal_invoice: ZUGFeRDInvoice) -> None:
    xrechnung = _with(minimal_invoice, profile=ZUGFeRDProfile.XRECHNUNG, buyer_reference="PO-1")
    data = xrechnung.model_dump(mode="json")
    result = await invoice_create(data, output_format="pdf", syntax="UBL")
    assert "CII" in result["error"]


@pytest.mark.parametrize("profile", [ZUGFeRDProfile.BASIC, ZUGFeRDProfile.EN_16931])
def test_output_fits_110_schema(minimal_invoice: ZUGFeRDInvoice, profile: ZUGFeRDProfile) -> None:
    folder = "BASIC" if profile is ZUGFeRDProfile.BASIC else "EN16931"
    schema = etree.XMLSchema(
        etree.parse(str(_SPECS / "zugferd" / folder / f"Factur-X_1.10.0_{folder}.xsd"))
    )
    line = ZUGFeRDLineItem(
        line_id="1",
        name="Beratung",
        quantity=1,
        unit_code="HUR",
        unit_price=100,
        line_net_amount=100,
        tax_category=GermanTaxCategory.STANDARD,
        tax_rate=19,
    )
    invoice = _with(minimal_invoice, profile=profile, payment_means=None, line_items=[line])
    schema.assertValid(etree.fromstring(ZUGFeRDCIISerializer().serialize(invoice)))
