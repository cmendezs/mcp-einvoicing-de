"""DE-specific serializers and parsers extending mcp-einvoicing-core wire formats.

Resolved gap DE-CORE-1: wire EN16931CIISerializer, EN16931CIIParser,
EN16931UBLSerializer, and EN16931UBLParser from core into the DE package.

A model field that is set either reaches the XML or makes the serializer raise
``DocumentGenerationError`` naming it (see ``unwritable_fields``).
"""

from __future__ import annotations

from typing import Any

from lxml import etree
from mcp_einvoicing_core.exceptions import DocumentGenerationError
from mcp_einvoicing_core.routing import RoutingIdentifier
from mcp_einvoicing_core.wire_formats import (
    EN16931CIIParser,
    EN16931CIISerializer,
    EN16931ExtendedUBLSerializer,
    EN16931UBLParser,
    EN16931UBLSerializer,
)
from mcp_einvoicing_core.xml_utils import safe_fromstring

from mcp_einvoicing_de.models.xrechnung import XRechnungInvoice, XRechnungSyntax
from mcp_einvoicing_de.models.zugferd import (
    ACCOUNTING_AID_PROFILES,
    ACCOUNTING_AID_TYPE_CODE,
    ZUGFeRDInvoice,
    ZUGFeRDParty,
    ZUGFeRDProfile,
)

# CII / UBL namespaces. Kept locally to avoid importing private constants from
# mcp_einvoicing_core.wire_formats.
_RAM = "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
_RSM = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"

# Tax scheme of the seller tax number (BT-32) in both syntaxes. VAT numbers
# (BT-31) use "VA" in CII and "VAT" in UBL.
_TAX_NUMBER_SCHEME = "FC"
# EAS code under which a Leitweg-ID is an electronic address (BT-34 / BT-49).
_LEITWEG_EAS = "0204"

_REPRESENTATIVE_EXTENDED_ONLY = (
    "electronic_address",
    "electronic_address_scheme",
    "contact_name",
    "contact_phone",
    "contact_email",
    "legal_registration_id",
    "legal_registration_id_scheme",
    "identifiers",
)


def _is_leitweg_address(party: ZUGFeRDParty) -> bool:
    return (
        party.electronic_address == party.leitweg_id
        and party.electronic_address_scheme == _LEITWEG_EAS
    )


def has_german_party(invoice: ZUGFeRDInvoice) -> bool:
    """Return True when the seller or the buyer is located in Germany."""
    return "DE" in (invoice.seller.address.country_code, invoice.buyer.address.country_code)


def _check_type_code(invoice: ZUGFeRDInvoice) -> None:
    """Apply the German use of BT-3 751 (Factur-X 1.10 ch. 5.3.3)."""
    if not has_german_party(invoice):
        return
    accounting_aid = invoice.profile in ACCOUNTING_AID_PROFILES
    if accounting_aid == (invoice.invoice_type_code == ACCOUNTING_AID_TYPE_CODE):
        return
    if accounting_aid:
        raise DocumentGenerationError(
            f"invoice_type_code {invoice.invoice_type_code!r}: in Germany the "
            f"{invoice.profile.name} profile takes type code {ACCOUNTING_AID_TYPE_CODE} only. "
            "State a credit note with negative quantities and amounts."
        )
    raise DocumentGenerationError(
        f"invoice_type_code {ACCOUNTING_AID_TYPE_CODE} is only allowed in the MINIMUM and "
        f"BASIC WL profiles, not in {invoice.profile.name}."
    )


def unwritable_fields(invoice: ZUGFeRDInvoice, syntax: XRechnungSyntax) -> dict[str, str]:
    """Return ``{field path: reason}`` for each set field *syntax* cannot carry."""
    found: dict[str, str] = {}
    parties: dict[str, ZUGFeRDParty | None] = {
        "seller": invoice.seller,
        "buyer": invoice.buyer,
        "tax_representative": invoice.tax_representative,
    }
    for role, party in parties.items():
        if party is None:
            continue
        if party.electronic_address_scheme and not party.electronic_address:
            found[f"{role}.electronic_address_scheme"] = "set without electronic_address"
        if role != "seller" and party.tax_number:
            found[f"{role}.tax_number"] = "only the seller has a tax registration number (BT-32)"

    seller = invoice.seller
    if seller.leitweg_id and not _is_leitweg_address(seller):
        found["seller.leitweg_id"] = (
            "a seller Leitweg-ID is only written as the electronic address (BT-34): "
            f"set electronic_address to it with scheme {_LEITWEG_EAS}"
        )

    buyer = invoice.buyer
    if (
        buyer.leitweg_id
        and invoice.buyer_reference not in (None, buyer.leitweg_id)
        and not _is_leitweg_address(buyer)
    ):
        found["buyer.leitweg_id"] = (
            "it is written as the buyer reference (BT-10), which holds another value"
        )

    representative = invoice.tax_representative
    if representative is not None:
        if representative.leitweg_id:
            found["tax_representative.leitweg_id"] = "BG-11 has no Leitweg-ID"
        extended = syntax is XRechnungSyntax.CII and invoice.profile is ZUGFeRDProfile.EXTENDED
        if not extended:
            for name in _REPRESENTATIVE_EXTENDED_ONLY:
                if getattr(representative, name):
                    found[f"tax_representative.{name}"] = (
                        "BG-11 holds name, postal address and VAT number only "
                        "(the CII EXTENDED profile also has address, contact, legal "
                        "registration and identifiers)"
                    )

    means = invoice.payment_means
    if means is not None and not means.iban:
        if means.account_name:
            found["payment_means.account_name"] = "set without iban (BT-84)"
        if means.bic and syntax is XRechnungSyntax.UBL:
            found["payment_means.bic"] = "set without iban (BT-84)"

    for index, line in enumerate(invoice.line_items):
        if line.standard_article_id_scheme and not line.standard_article_id:
            found[f"line_items.{index}.standard_article_id_scheme"] = (
                "set without standard_article_id"
            )

    if syntax is XRechnungSyntax.CII and invoice.profile is ZUGFeRDProfile.MINIMUM:
        for role, party in (("seller", invoice.seller), ("buyer", invoice.buyer)):
            if party.identifiers:
                found[f"{role}.identifiers"] = "the MINIMUM profile has no element for them"
    if len(invoice.buyer.identifiers) > 1:
        found["buyer.identifiers"] = "the buyer may have one identifier only (BT-46)"
    for role, party in parties.items():
        for index, identifier in enumerate(party.identifiers if party else []):
            path = f"{role}.identifiers.{index}"
            if syntax is XRechnungSyntax.CII and identifier.scheme_name:
                found[f"{path}.scheme_name"] = "CII has no schemeName on identifiers"
            if syntax is XRechnungSyntax.UBL and identifier.scheme_id == "SEPA":
                found[f"{path}.scheme_id"] = "SEPA marks the creditor identifier (BT-90) in UBL"

    if syntax is XRechnungSyntax.CII and invoice.document_uuid:
        found["document_uuid"] = "CII has no element for it"
    if invoice.preceding_invoice_date and not invoice.preceding_invoice_reference:
        found["preceding_invoice_date"] = "set without preceding_invoice_reference"
    return found


def _prepare(invoice: ZUGFeRDInvoice, syntax: XRechnungSyntax) -> ZUGFeRDInvoice:
    """Refuse unwritable fields and place the buyer Leitweg-ID in BT-10."""
    refused = unwritable_fields(invoice, syntax)
    if refused:
        details = "; ".join(f"{name}: {reason}" for name, reason in refused.items())
        raise DocumentGenerationError(f"Cannot write these fields to {syntax.value}: {details}.")
    _check_type_code(invoice)
    if invoice.buyer.leitweg_id and invoice.buyer_reference is None:
        return invoice.model_copy(update={"buyer_reference": invoice.buyer.leitweg_id})
    return invoice


class ZUGFeRDCIISerializer(EN16931CIISerializer):
    """Serialize a ZUGFeRDInvoice to CII UN/CEFACT XML.

    ZUGFeRDInvoice is a subclass of EN16931Invoice; the base serializer handles
    all field mapping. The profile URN in the output is taken from
    ZUGFeRDInvoice.profile (a ZUGFeRDProfile enum value).

    Extends the base CII builder to emit BG-11 SellerTaxRepresentativeTradeParty
    when the invoice carries a `tax_representative`, and the seller tax number
    (BT-32).
    """

    def serialize(self, invoice: ZUGFeRDInvoice, pretty_print: bool = True) -> bytes:  # type: ignore[override]
        invoice = _prepare(invoice, XRechnungSyntax.CII)
        root = self._build_root(invoice)
        if invoice.tax_representative is not None:
            self._inject_tax_representative(root, invoice)
        return self._to_bytes(root, pretty_print=pretty_print)

    def _build_party_cii(self, parent: etree._Element, tag: str, party: ZUGFeRDParty) -> None:  # type: ignore[override]
        super()._build_party_cii(parent, tag, party)
        if tag == "SellerTradeParty" and party.tax_number:
            registration = etree.SubElement(parent[-1], f"{{{_RAM}}}SpecifiedTaxRegistration")
            number = etree.SubElement(registration, f"{{{_RAM}}}ID", schemeID=_TAX_NUMBER_SCHEME)
            number.text = party.tax_number

    def _inject_tax_representative(self, root: etree._Element, invoice: ZUGFeRDInvoice) -> None:
        """Insert ram:SellerTaxRepresentativeTradeParty (BG-11) into the CII tree.

        Per CII D22B HeaderTradeAgreementType sequence, BG-11 follows BuyerTradeParty
        and precedes BuyerOrderReferencedDocument and later siblings.
        """
        agreement = root.find(
            f"{{{_RSM}}}SupplyChainTradeTransaction/{{{_RAM}}}ApplicableHeaderTradeAgreement"
        )
        if agreement is None:
            return
        buyer = agreement.find(f"{{{_RAM}}}BuyerTradeParty")
        if buyer is None:
            return
        # Build the tax representative party using the same builder used for seller / buyer
        # so all party fields (name, VAT id, address, contact, electronic address) are
        # emitted consistently.
        assert invoice.tax_representative is not None  # checked by serialize
        self._build_party_cii(
            agreement, "SellerTaxRepresentativeTradeParty", invoice.tax_representative
        )
        # `_build_party_cii` appends at the end of `agreement`. Move the new element to
        # the correct position immediately after BuyerTradeParty.
        new_party = agreement[-1]
        agreement.remove(new_party)
        buyer.addnext(new_party)


class XRechnungUBLSerializer(EN16931UBLSerializer):
    """Serialize an XRechnungInvoice to UBL 2.1 XML.

    XRechnungInvoice is a subclass of EN16931Invoice. The CustomizationID
    element is populated from XRechnungInvoice.profile. Adds the seller tax
    number (BT-32) and the tax representative (BG-11) to the base output.
    """

    def serialize(self, invoice: XRechnungInvoice, pretty_print: bool = True) -> bytes:  # type: ignore[override]
        invoice = _prepare(invoice, XRechnungSyntax.UBL)  # type: ignore[assignment]
        root = self._build_root(invoice)
        if invoice.tax_representative is not None:
            # Core builds the element; UBL places it after the buyer.
            element = EN16931ExtendedUBLSerializer()._build_tax_representative(
                invoice.tax_representative
            )
            buyer = root.find(f"{{{_CAC}}}AccountingCustomerParty")
            assert buyer is not None  # core always writes it
            buyer.addnext(element)
        return self._to_bytes(root, pretty_print=pretty_print)

    def _get_party_tax_schemes(self, party: ZUGFeRDParty) -> list[tuple[str, str]]:  # type: ignore[override]
        schemes = super()._get_party_tax_schemes(party)
        if party.tax_number:
            schemes.append((party.tax_number, _TAX_NUMBER_SCHEME))
        return schemes


class ZUGFeRDCIIParser(EN16931CIIParser):
    """Parse CII UN/CEFACT XML into a ZUGFeRDInvoice.

    Extends the base CII parser by converting the EN16931Invoice result to
    ZUGFeRDInvoice, mapping the profile URN to a ZUGFeRDProfile enum value, and
    reading the seller tax number (BT-32) and tax representative (BG-11).
    Unknown profile URNs fall back to ZUGFeRDProfile.EN_16931.
    """

    def parse(self, xml_bytes: bytes) -> ZUGFeRDInvoice:  # type: ignore[override]
        root = safe_fromstring(xml_bytes)
        data = self._extract(root).model_dump()
        agreement = root.find(
            f"{{{_RSM}}}SupplyChainTradeTransaction/{{{_RAM}}}ApplicableHeaderTradeAgreement"
        )
        if agreement is not None:
            number = agreement.findtext(
                f"{{{_RAM}}}SellerTradeParty/{{{_RAM}}}SpecifiedTaxRegistration/"
                f"{{{_RAM}}}ID[@schemeID='{_TAX_NUMBER_SCHEME}']"
            )
            data["seller"]["tax_number"] = (number or "").strip() or None
            representative = agreement.find(f"{{{_RAM}}}SellerTaxRepresentativeTradeParty")
            if representative is not None:
                data["tax_representative"] = self._parse_party_cii(representative).model_dump()
        _read_leitweg_id(data)
        try:
            data["profile"] = ZUGFeRDProfile(data["profile"])
        except ValueError:
            data["profile"] = ZUGFeRDProfile.EN_16931
        return ZUGFeRDInvoice.model_validate(data)


class XRechnungUBLParser(EN16931UBLParser):
    """Parse UBL 2.1 XML into an XRechnungInvoice.

    Extends the base UBL parser by converting the EN16931Invoice result to
    XRechnungInvoice with syntax=UBL, and reading the seller tax number (BT-32)
    and tax representative (BG-11).
    """

    def parse(self, xml_bytes: bytes) -> XRechnungInvoice:  # type: ignore[override]
        root = safe_fromstring(xml_bytes)
        data = self._extract(root).model_dump()
        schemes = root.iterfind(
            f"{{{_CAC}}}AccountingSupplierParty/{{{_CAC}}}Party/{{{_CAC}}}PartyTaxScheme"
        )
        for registration in schemes:
            code = registration.findtext(f"{{{_CAC}}}TaxScheme/{{{_CBC}}}ID", "")
            if code.strip().upper() != "VAT":
                number = registration.findtext(f"{{{_CBC}}}CompanyID", "")
                data["seller"]["tax_number"] = number.strip() or None
                break
        element = root.find(f"{{{_CAC}}}TaxRepresentativeParty")
        if element is not None:
            representative = self._parse_party(element).model_dump()
            name = element.findtext(f"{{{_CAC}}}PartyName/{{{_CBC}}}Name", "")
            representative["name"] = name.strip()
            data["tax_representative"] = representative
        _read_leitweg_id(data)
        data["profile"] = ZUGFeRDProfile.XRECHNUNG
        data["syntax"] = XRechnungSyntax.UBL
        return XRechnungInvoice.model_validate(data)


def _read_leitweg_id(data: dict[str, Any]) -> None:
    """Set buyer.leitweg_id when the buyer reference (BT-10) is a valid Leitweg-ID."""
    reference = data.get("buyer_reference")
    if reference and RoutingIdentifier.validate_de_leitweg(reference).valid:
        data["buyer"]["leitweg_id"] = reference
