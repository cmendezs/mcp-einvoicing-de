"""Every model field reaches the XML, or the writer refuses it by name.

Each case changes exactly one field of a fully populated invoice and compares
the XML of every writer before and after. A new model field fails
``test_every_field_has_a_case`` until it gets a case here.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from lxml import etree
from mcp_einvoicing_core.exceptions import DocumentGenerationError
from pydantic import ValidationError

from mcp_einvoicing_de.models.xrechnung import XRechnungInvoice
from mcp_einvoicing_de.models.zugferd import (
    ZUGFeRDAddress,
    ZUGFeRDAllowanceCharge,
    ZUGFeRDInvoice,
    ZUGFeRDLineItem,
    ZUGFeRDParty,
    ZUGFeRDPaymentMeans,
    ZUGFeRDProfile,
    ZUGFeRDTax,
)
from mcp_einvoicing_de.serializers import (
    XRechnungUBLParser,
    XRechnungUBLSerializer,
    ZUGFeRDCIIParser,
    ZUGFeRDCIISerializer,
)
from mcp_einvoicing_de.tools.invoice_convert import invoice_convert
from mcp_einvoicing_de.tools.invoice_validate import invoice_validate

LEITWEG = "04011000-1234512345-06"
OTHER_LEITWEG = "991-33333TEST-33"


def _party(name: str, vat_id: str, endpoint: str) -> dict[str, Any]:
    return {
        "name": name,
        "address": {
            "line_one": f"{name} Strasse 1",
            "line_two": "Hinterhaus",
            "city": "Berlin",
            "postcode": "10115",
            "country_code": "DE",
            "region": "Berlin",
        },
        "vat_id": vat_id,
        "identifiers": [{"id": f"ID {name}"}],
        "legal_registration_id": f"HRB {name}",
        "legal_registration_id_scheme": "0204",
        "electronic_address": endpoint,
        "electronic_address_scheme": "EM",
        "contact_name": f"{name} Kontakt",
        "contact_phone": "+49 30 1",
        "contact_email": "kontakt@example.de",
    }


def _allowance(reason: str) -> dict[str, Any]:
    return {
        "is_charge": False,
        "amount": "10.00",
        "base_amount": "100.00",
        "percentage": "10",
        "reason": reason,
        "reason_code": "95",
        "tax_category": "S",
        "tax_rate": "19",
    }


def _invoice() -> dict[str, Any]:
    representative = _party("Vertreter GmbH", "DE123456788", "vertreter@example.de")
    for key in (
        "identifiers",
        "legal_registration_id",
        "legal_registration_id_scheme",
        "electronic_address",
        "electronic_address_scheme",
        "contact_name",
        "contact_phone",
        "contact_email",
    ):
        del representative[key]
    return {
        "profile": ZUGFeRDProfile.EN_16931.value,
        "business_process": "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0",
        "invoice_number": "RE-1",
        "invoice_date": "2026-01-15",
        "invoice_type_code": "380",
        "currency_code": "EUR",
        "vat_accounting_currency_code": "USD",
        "tax_total_in_accounting_currency": "20.00",
        "buyer_reference": OTHER_LEITWEG,
        "purchase_order_reference": "PO-1",
        "contract_reference": "C-1",
        "project_reference": "P-1",
        "note": "Hinweis",
        "delivery_date": "2026-01-10",
        "billing_period_start": "2026-01-01",
        "billing_period_end": "2026-01-31",
        "seller": _party("Muster GmbH", "DE129273398", "seller@example.de"),
        "buyer": _party("Kunde AG", "DE136695976", "buyer@example.de"),
        "tax_representative": representative,
        "sum_of_line_net_amounts": "100.00",
        "allowances_total": "10.00",
        "charges_total": "0.00",
        "tax_exclusive_amount": "90.00",
        "tax_total": "17.10",
        "tax_inclusive_amount": "107.10",
        "prepaid_amount": "7.10",
        "rounding_amount": "0.00",
        "amount_due": "100.00",
        "tax_lines": [
            {
                "category": "S",
                "rate": "19",
                "taxable_amount": "90.00",
                "tax_amount": "17.10",
                "exemption_reason": "reason",
                "exemption_reason_code": "VATEX-EU-O",
            }
        ],
        "allowances_charges": [_allowance("Rabatt")],
        "payment_means": {
            "type_code": "58",
            "iban": "DE89370400440532013000",
            "bic": "COBADEFFXXX",
            "account_name": "Muster",
            "payment_id": "RE-1",
            "mandate_reference": "M-1",
            "creditor_id": "DE98ZZZ09999999999",
            "debited_account_id": "DE02120300000000202051",
        },
        "payment_terms": "30 Tage",
        "due_date": "2026-02-15",
        "preceding_invoice_reference": "RE-0",
        "preceding_invoice_date": "2025-12-15",
        "line_items": [
            {
                "line_id": "1",
                "name": "Ware",
                "description": "Beschreibung",
                "quantity": "2",
                "unit_code": "C62",
                "unit_price": "50.00",
                "unit_price_base_quantity": "1",
                "line_net_amount": "100.00",
                "tax_category": "S",
                "tax_rate": "19",
                "buyer_accounting_reference": "KST-1",
                "seller_article_id": "S-1",
                "buyer_article_id": "B-1",
                "standard_article_id": "4012345000009",
                "standard_article_id_scheme": "0160",
                "line_allowances": [_allowance("Zeilenrabatt")],
            }
        ],
    }


def _party_cases(prefix: str) -> dict[str, Any]:
    return {
        f"{prefix}.name": "Anders GmbH",
        f"{prefix}.vat_id": "DE111111125",
        f"{prefix}.identifiers": [{"id": "4000001123452", "scheme_id": "0088"}],
        f"{prefix}.legal_registration_id": "HRB 999",
        f"{prefix}.legal_registration_id_scheme": "0002",
        f"{prefix}.electronic_address": "other@example.de",
        f"{prefix}.electronic_address_scheme": "9930",
        f"{prefix}.contact_name": "Other",
        f"{prefix}.contact_phone": "+49 30 2",
        f"{prefix}.contact_email": "other@example.de",
        f"{prefix}.tax_number": "21/815/08150",
        f"{prefix}.leitweg_id": LEITWEG,
        f"{prefix}.address.line_one": "Andere Strasse 2",
        f"{prefix}.address.line_two": "Vorderhaus",
        f"{prefix}.address.city": "Hamburg",
        f"{prefix}.address.postcode": "20095",
        f"{prefix}.address.country_code": "AT",
        f"{prefix}.address.region": "Hamburg",
    }


def _allowance_cases(prefix: str) -> dict[str, Any]:
    return {
        f"{prefix}.is_charge": True,
        f"{prefix}.amount": "11.00",
        f"{prefix}.base_amount": "110.00",
        f"{prefix}.percentage": "11",
        f"{prefix}.reason": "Anderer",
        f"{prefix}.reason_code": "100",
        f"{prefix}.tax_category": "Z",
        f"{prefix}.tax_rate": "7",
    }


CASES: dict[str, Any] = {
    "profile": ZUGFeRDProfile.EXTENDED.value,
    "business_process": "urn:other",
    "invoice_number": "RE-2",
    "invoice_date": "2026-01-16",
    "invoice_type_code": "384",
    "currency_code": "CHF",
    "vat_accounting_currency_code": "GBP",
    "tax_total_in_accounting_currency": "21.00",
    "document_uuid": "123e4567-e89b-12d3-a456-426614174000",
    "buyer_reference": "OTHER-REF",
    "purchase_order_reference": "PO-2",
    "contract_reference": "C-2",
    "project_reference": "P-2",
    "note": "Anders",
    "delivery_date": "2026-01-11",
    "billing_period_start": "2026-01-02",
    "billing_period_end": "2026-01-30",
    "tax_representative": None,
    "sum_of_line_net_amounts": "101.00",
    "allowances_total": "11.00",
    "charges_total": "1.00",
    "tax_exclusive_amount": "91.00",
    "tax_total": "17.11",
    "tax_inclusive_amount": "107.11",
    "prepaid_amount": "7.11",
    "rounding_amount": "0.01",
    "amount_due": "100.01",
    "tax_lines.0.category": "Z",
    "tax_lines.0.rate": "19.001",
    "tax_lines.0.taxable_amount": "90.01",
    "tax_lines.0.tax_amount": "17.11",
    "tax_lines.0.exemption_reason": "other",
    "tax_lines.0.exemption_reason_code": "VATEX-EU-G",
    "payment_means.type_code": "59",
    "payment_means.iban": "DE02120300000000202051",
    "payment_means.bic": "BYLADEM1001",
    "payment_means.account_name": "Other",
    "payment_means.payment_id": "RE-2",
    "payment_means.mandate_reference": "M-2",
    "payment_means.creditor_id": "DE98ZZZ09999999998",
    "payment_means.debited_account_id": "DE89370400440532013000",
    "payment_terms": "14 Tage",
    "due_date": "2026-02-16",
    "preceding_invoice_reference": "RE-00",
    "preceding_invoice_date": "2025-12-16",
    "line_items.0.line_id": "2",
    "line_items.0.name": "Dienst",
    "line_items.0.description": "Anders",
    "line_items.0.quantity": "3",
    "line_items.0.unit_code": "HUR",
    "line_items.0.unit_price": "51.00",
    "line_items.0.unit_price_base_quantity": "2",
    "line_items.0.line_net_amount": "101.00",
    "line_items.0.tax_category": "Z",
    "line_items.0.tax_rate": "7",
    "line_items.0.buyer_accounting_reference": "KST-2",
    "line_items.0.seller_article_id": "S-2",
    "line_items.0.buyer_article_id": "B-2",
    "line_items.0.standard_article_id": "4012345000016",
    "line_items.0.standard_article_id_scheme": "0088",
    **_party_cases("seller"),
    **_party_cases("buyer"),
    **_party_cases("tax_representative"),
    **_allowance_cases("allowances_charges.0"),
    **_allowance_cases("line_items.0.line_allowances.0"),
}


def _set(data: dict[str, Any], path: str, value: Any) -> None:
    *parents, leaf = path.split(".")
    node: Any = data
    for key in parents:
        node = node[int(key)] if key.isdigit() else node[key]
    node[leaf] = value


def _assert_refusal(exc: Exception, path: str) -> None:
    if isinstance(exc, ValidationError):
        # The only model-level refusal expected: a scheme without its identifier.
        assert f"{path.rsplit('.', 1)[-1]} needs" in str(exc)
    else:
        assert path.removesuffix("_scheme") in str(exc)


def _write(writer: str, data: dict[str, Any]) -> bytes:
    if writer == "zugferd_cii":
        return ZUGFeRDCIISerializer().serialize(ZUGFeRDInvoice.model_validate(data))
    model = XRechnungInvoice.model_validate(data)
    if writer == "xrechnung_cii":
        return ZUGFeRDCIISerializer().serialize(model)
    return XRechnungUBLSerializer().serialize(model)


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
@pytest.mark.parametrize("path", sorted(CASES))
def test_field_change_reaches_the_xml_or_is_refused(writer: str, path: str) -> None:
    if writer != "zugferd_cii" and path == "profile":
        pytest.skip("XRechnungInvoice forces the XRECHNUNG profile")
    base = _invoice()
    changed = copy.deepcopy(base)
    _set(changed, path, CASES[path])

    before = _write(writer, base)
    try:
        after = _write(writer, changed)
    except (DocumentGenerationError, ValidationError) as exc:
        _assert_refusal(exc, path)
        return
    assert after != before, f"{writer}: changing {path} did not change the XML"


def _minimal() -> dict[str, Any]:
    """The full invoice reduced to its required fields."""
    data = _invoice()

    def strip(node: dict[str, Any], model: type, keep: tuple[str, ...] = ()) -> None:
        for name, field in model.model_fields.items():
            if not field.is_required() and name not in keep:
                node.pop(name, None)

    for role in ("seller", "buyer", "tax_representative"):
        strip(data[role], ZUGFeRDParty, keep=("vat_id",))
        strip(data[role]["address"], ZUGFeRDAddress, keep=("country_code",))
    strip(data["payment_means"], ZUGFeRDPaymentMeans, keep=("type_code",))
    strip(data["line_items"][0], ZUGFeRDLineItem, keep=("line_allowances",))
    strip(data["line_items"][0]["line_allowances"][0], ZUGFeRDAllowanceCharge)
    strip(data["allowances_charges"][0], ZUGFeRDAllowanceCharge)
    strip(data["tax_lines"][0], ZUGFeRDTax)
    strip(
        data,
        ZUGFeRDInvoice,
        keep=(
            "tax_representative",
            "payment_means",
            "line_items",
            "allowances_charges",
            # XRechnung requires it.
            "buyer_reference",
        ),
    )
    data["buyer_reference"] = OTHER_LEITWEG
    return data


def _optional_paths() -> list[str]:
    absent = []
    data = _minimal()
    for path, value in CASES.items():
        node: Any = data
        *parents, leaf = path.split(".")
        for key in parents:
            node = node[int(key)] if key.isdigit() else node.get(key, {})
        if value is not None and leaf not in node:
            absent.append(path)
    return sorted(absent)


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
@pytest.mark.parametrize("path", _optional_paths())
def test_optional_field_on_its_own_is_written_or_refused(writer: str, path: str) -> None:
    """Catches a field written only when another optional field is set."""
    base = _minimal()
    changed = copy.deepcopy(base)
    _set(changed, path, CASES[path])
    if path == "tax_total_in_accounting_currency":
        pytest.skip("core requires vat_accounting_currency_code with it")
    if path == "vat_accounting_currency_code":
        pytest.skip("core requires tax_total_in_accounting_currency with it")

    before = _write(writer, base)
    try:
        after = _write(writer, changed)
    except (DocumentGenerationError, ValidationError) as exc:
        _assert_refusal(exc, path)
        return
    assert after != before, f"{writer}: adding {path} did not change the XML"


def test_every_field_has_a_case() -> None:
    models = {
        "": ZUGFeRDInvoice,
        "seller.": ZUGFeRDParty,
        "buyer.": ZUGFeRDParty,
        "tax_representative.": ZUGFeRDParty,
        "seller.address.": ZUGFeRDAddress,
        "tax_lines.0.": ZUGFeRDTax,
        "allowances_charges.0.": ZUGFeRDAllowanceCharge,
        "payment_means.": ZUGFeRDPaymentMeans,
        "line_items.0.": ZUGFeRDLineItem,
        "line_items.0.line_allowances.0.": ZUGFeRDAllowanceCharge,
    }
    containers = {
        "seller",
        "buyer",
        "address",
        "tax_lines",
        "allowances_charges",
        "payment_means",
        "line_items",
        "line_allowances",
    }
    missing = [
        prefix + name
        for prefix, model in models.items()
        for name in model.model_fields
        if name not in containers and prefix + name not in CASES
    ]
    assert not missing


def test_seller_tax_number_is_the_fc_registration() -> None:
    data = _invoice()
    data["seller"]["tax_number"] = "21/815/08150"
    del data["seller"]["vat_id"]

    cii = etree.fromstring(_write("zugferd_cii", data))
    assert cii.xpath(
        "//*[local-name()='SellerTradeParty']"
        "/*[local-name()='SpecifiedTaxRegistration']/*[@schemeID='FC']/text()"
    ) == ["21/815/08150"]
    ubl = etree.fromstring(_write("xrechnung_ubl", data))
    assert ubl.xpath(
        "//*[local-name()='AccountingSupplierParty']//*[local-name()='PartyTaxScheme']"
        "[*[local-name()='TaxScheme']/*[local-name()='ID']='FC']/*[local-name()='CompanyID']/text()"
    ) == ["21/815/08150"]


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
def test_buyer_leitweg_id_alone_becomes_the_buyer_reference(writer: str) -> None:
    if writer != "zugferd_cii":
        pytest.skip("XRechnungInvoice requires buyer_reference")
    data = _invoice()
    del data["buyer_reference"]
    data["buyer"]["leitweg_id"] = LEITWEG

    parsed = ZUGFeRDCIIParser().parse(_write(writer, data))

    assert parsed.buyer_reference == LEITWEG
    assert parsed.buyer.leitweg_id == LEITWEG


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
def test_new_values_are_read_back(writer: str) -> None:
    data = _invoice()
    data["seller"]["tax_number"] = "21/815/08150"
    data["buyer_reference"] = LEITWEG
    data["buyer"]["leitweg_id"] = LEITWEG
    parser = XRechnungUBLParser() if writer == "xrechnung_ubl" else ZUGFeRDCIIParser()

    parsed = parser.parse(_write(writer, data))

    assert parsed.seller.tax_number == "21/815/08150"
    assert parsed.buyer.leitweg_id == LEITWEG
    assert parsed.tax_representative is not None
    expected = ZUGFeRDParty.model_validate(data["tax_representative"])
    assert parsed.tax_representative.model_dump() == expected.model_dump()


def test_extended_cii_carries_the_representative_contact() -> None:
    data = _invoice()
    data["profile"] = ZUGFeRDProfile.EXTENDED.value
    data["tax_representative"] = _party("Vertreter GmbH", "DE123456788", "v@example.de")

    parsed = ZUGFeRDCIIParser().parse(_write("zugferd_cii", data))

    assert parsed.tax_representative is not None
    assert parsed.tax_representative.contact_name == "Vertreter GmbH Kontakt"
    assert parsed.tax_representative.electronic_address == "v@example.de"


@pytest.mark.parametrize("role", ["seller", "buyer"])
def test_leitweg_id_as_electronic_address_is_accepted(role: str) -> None:
    data = _invoice()
    data[role].update(
        leitweg_id=LEITWEG, electronic_address=LEITWEG, electronic_address_scheme="0204"
    )
    assert LEITWEG.encode() in _write("xrechnung_ubl", data)


@pytest.mark.parametrize("target_syntax", ["CII", "UBL"])
async def test_convert_keeps_tax_number_and_representative(target_syntax: str) -> None:
    data = _invoice()
    data["seller"]["tax_number"] = "21/815/08150"
    source = _write("xrechnung_ubl" if target_syntax == "CII" else "xrechnung_cii", data)

    result = await invoice_convert(
        "XRECHNUNG", xml_content=source.decode(), target_syntax=target_syntax
    )

    assert "21/815/08150" in result["xml_content"]
    assert "Vertreter GmbH" in result["xml_content"]
    assert result["source_syntax"] != result["target_syntax"]


async def test_convert_drops_representative_contact_only_with_allow_data_loss() -> None:
    data = _invoice()
    data["profile"] = ZUGFeRDProfile.EXTENDED.value
    data["tax_representative"] = _party("Vertreter GmbH", "DE123456788", "v@example.de")
    source = _write("zugferd_cii", data).decode()

    refused = await invoice_convert("XRECHNUNG", xml_content=source, target_syntax="UBL")
    allowed = await invoice_convert(
        "XRECHNUNG", xml_content=source, target_syntax="UBL", allow_data_loss=True
    )

    assert "tax_representative.contact_name" in refused["error"]
    assert "Vertreter GmbH" in allowed["xml_content"]
    assert any("contact_name" in w for w in allowed["data_loss_warnings"])


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
def test_legal_registration_is_written_and_read_back(writer: str) -> None:
    parser = XRechnungUBLParser() if writer == "xrechnung_ubl" else ZUGFeRDCIIParser()

    parsed = parser.parse(_write(writer, _invoice()))

    assert parsed.seller.legal_registration_id == "HRB Muster GmbH"
    assert parsed.buyer.legal_registration_id == "HRB Kunde AG"
    assert parsed.seller.legal_registration_id_scheme == "0204"
    assert parsed.buyer.legal_registration_id_scheme == "0204"


def test_extended_cii_carries_the_representative_legal_registration() -> None:
    data = _invoice()
    data["profile"] = ZUGFeRDProfile.EXTENDED.value
    data["tax_representative"]["legal_registration_id"] = "HRB 7"

    parsed = ZUGFeRDCIIParser().parse(_write("zugferd_cii", data))

    assert parsed.tax_representative is not None
    assert parsed.tax_representative.legal_registration_id == "HRB 7"


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
async def test_legal_registration_identifies_a_seller_without_vat_id(writer: str) -> None:
    data = _invoice()
    del data["seller"]["vat_id"]
    data["seller"]["tax_number"] = "21/815/08150"

    result = await invoice_validate(xml_content=_write(writer, data).decode())

    assert "BR-CO-26" not in {error["rule_id"] for error in result["errors"]}


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
def test_identifiers_are_written_and_read_back(writer: str) -> None:
    data = _invoice()
    data["seller"]["identifiers"] = [
        {"id": "S-1"},
        {"id": "4000001123452", "scheme_id": "0088"},
    ]
    data["buyer"]["identifiers"] = [{"id": "123456782", "scheme_id": "0060"}]
    parser = XRechnungUBLParser() if writer == "xrechnung_ubl" else ZUGFeRDCIIParser()

    parsed = parser.parse(_write(writer, data))

    for role in ("seller", "buyer"):
        read = getattr(parsed, role).identifiers
        assert [i.model_dump(exclude_none=True) for i in read] == data[role]["identifiers"]


def test_extended_cii_carries_the_representative_identifier() -> None:
    data = _invoice()
    data["profile"] = ZUGFeRDProfile.EXTENDED.value
    data["tax_representative"]["identifiers"] = [{"id": "R-1"}]

    parsed = ZUGFeRDCIIParser().parse(_write("zugferd_cii", data))

    assert parsed.tax_representative is not None
    assert [i.id for i in parsed.tax_representative.identifiers] == ["R-1"]


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
def test_a_second_buyer_identifier_is_refused(writer: str) -> None:
    data = _invoice()
    data["buyer"]["identifiers"] = [{"id": "B-1"}, {"id": "B-2"}]

    with pytest.raises(DocumentGenerationError, match="buyer.identifiers"):
        _write(writer, data)


def test_minimum_profile_refuses_identifiers() -> None:
    data = _invoice()
    data["profile"] = ZUGFeRDProfile.MINIMUM.value

    with pytest.raises(DocumentGenerationError, match="seller.identifiers"):
        _write("zugferd_cii", data)


def test_scheme_name_is_written_in_ubl_and_refused_in_cii() -> None:
    data = _invoice()
    data["seller"]["identifiers"] = [{"id": "S-1", "scheme_name": "CR"}]

    assert b'schemeName="CR"' in _write("xrechnung_ubl", data)
    with pytest.raises(DocumentGenerationError, match="seller.identifiers.0.scheme_name"):
        _write("xrechnung_cii", data)


def test_ubl_refuses_an_identifier_with_the_sepa_scheme() -> None:
    data = _invoice()
    data["seller"]["identifiers"] = [{"id": "S-1", "scheme_id": "SEPA"}]

    with pytest.raises(DocumentGenerationError, match="seller.identifiers.0.scheme_id"):
        _write("xrechnung_ubl", data)


async def test_convert_drops_only_the_scheme_name() -> None:
    data = _invoice()
    data["seller"]["identifiers"] = [{"id": "S-1", "scheme_name": "CR"}]
    source = _write("xrechnung_ubl", data).decode()

    result = await invoice_convert(
        "XRECHNUNG", xml_content=source, target_syntax="CII", allow_data_loss=True
    )

    seller = ZUGFeRDCIIParser().parse(result["xml_content"].encode()).seller
    assert [(i.id, i.scheme_name) for i in seller.identifiers] == [("S-1", None)]


@pytest.mark.parametrize("writer", ["zugferd_cii", "xrechnung_cii", "xrechnung_ubl"])
async def test_a_seller_identifier_satisfies_br_co_26(writer: str) -> None:
    data = _invoice()
    del data["seller"]["vat_id"]
    del data["seller"]["legal_registration_id"]
    del data["seller"]["legal_registration_id_scheme"]
    data["seller"]["tax_number"] = "21/815/08150"

    result = await invoice_validate(xml_content=_write(writer, data).decode())

    assert "BR-CO-26" not in {error["rule_id"] for error in result["errors"]}
