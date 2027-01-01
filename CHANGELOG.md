# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

---

## [0.13.0] - 2027-01-01

Factur-X 1.10 / ZUGFeRD 2.6, which applies from 2027-01-04.

### Changed
- The bundled Factur-X Schematron stylesheets and code databases for all five profiles are those of Factur-X 1.10.
- The MINIMUM and BASIC WL profiles take invoice type code `751`, which is now their default. When the seller or buyer is in Germany, the writers refuse any other code for these profiles, and `751` for every other profile. State a credit note in these two profiles with negative quantities and amounts.
- `invoice_convert` replaces `380` with `751` (and `751` with `380`) when the target profile requires it, and refuses any other type code for MINIMUM and BASIC WL.
- Hybrid PDF: MINIMUM and BASIC WL attach the XML with AFRelationship `Data`. XRECHNUNG attaches it as `xrechnung.xml` with XMP version `3.0`.
- `invoice_create` refuses a hybrid PDF with UBL syntax: a hybrid PDF embeds CII only.
- Requires `mcp-einvoicing-core>=1.45.0`.

### Added
- `invoice_create` returns `notes` stating that MINIMUM and BASIC WL are accounting aids and not an E-Rechnung; `invoice_validate` warns with `BR-HYBRID-DE-01` / `BR-HYBRID-DE-02`.

---

## [0.12.1] - 2026-12-31

### Added
- The legal registration identifier of the seller and buyer (`legal_registration_id` and its scheme, BT-30 / BT-47) is written and read back in CII and XRechnung UBL. A seller with a tax number and no VAT ID can now satisfy `BR-CO-26`.
- The seller and buyer identifiers (`identifiers`, BT-29 / BT-46) are written and read back in CII and XRechnung UBL.

### Changed
- A legal registration identifier on the tax representative is written in CII EXTENDED only and refused elsewhere, like the representative's contact details.
- Identifiers are refused where the output cannot carry them: more than one on the buyer, any in the MINIMUM profile, `scheme_name` in CII, scheme `SEPA` in UBL, and on the tax representative outside CII EXTENDED.
- Requires `mcp-einvoicing-core>=1.44.1`.

---

## [0.12.0] - 2026-12-31

Every invoice field that is set now reaches the XML, or the writer refuses the invoice and names the field. Input that was accepted and silently incomplete can now return an error.

### Fixed
- The seller tax number (`seller.tax_number`, BT-32) is written in CII and XRechnung UBL, under tax scheme `FC`. A seller with only a tax number produced XML without any tax identifier.
- `buyer.leitweg_id` is written as the buyer reference (BT-10) when `buyer_reference` is empty.
- XRechnung UBL writes the tax representative (BG-11).
- The CII and UBL parsers read back the seller tax number, the tax representative and, from a buyer reference that is a valid Leitweg-ID, `buyer.leitweg_id`.
- `invoice_convert` between CII and UBL keeps the seller tax number and the tax representative, and reports the source syntax correctly.

### Changed
- The writers now return an error for: a buyer or tax representative `tax_number`; a `leitweg_id` that would not appear in the XML; tax representative electronic address or contact outside CII EXTENDED; `document_uuid` in CII; `electronic_address_scheme` without an address; `preceding_invoice_date` without a reference; `payment_means.account_name` without IBAN (`bic` too in UBL); `standard_article_id_scheme` without an article ID.
- `invoice_convert` drops a field the target cannot carry only with `allow_data_loss=True`, and lists it in `data_loss_warnings`.
- Requires `mcp-einvoicing-core>=1.42.4` (was `>=1.34.1`), which provides the UBL tax representative writer.

---

## [0.11.5] - 2026-11-22

### Changed
- Remote KoSIT validation has no built-in endpoint. `invoice_validate(cloud_validate=True)` (or `EINVOICING_DE_KOSIT_ENABLE=1`) now returns an explicit error until `EINVOICING_DE_KOSIT_VALIDATOR_URL` names a trusted KoSIT REST endpoint. KoSIT operates no official public validation endpoint: its validator is distributed as a Java application, daemon or container to run locally against downloaded rule sets, so any REST endpoint is self-hosted or third-party. The former implicit `validator.kosit.de` URL is gone and the host is no longer on the built-in allowlist; add a trusted host through `EINVOICING_KOSIT_ALLOWLIST`.

### Removed
- `KoSITValidator._UNVERIFIED_DEFAULT_KOSIT_URL`. Use `configured_kosit_url()` or pass a URL to `KoSITValidator(...)`.

---

## [0.11.4] - 2026-09-12

### Changed
- Lower-bound pin on `mcp-einvoicing-core` raised to `>=1.34.1` (was `>=1.21.0`). This package's own CI now runs `CHECK_PUBLIC_HYGIENE`, the pre-publish audit check that blocks accidental citations of the private orchestration repo.

---

## [0.11.3] - 2026-09-07

### Fixed
- **`src/mcp_einvoicing_de/__init__.py`'s `__version__` was left at `0.11.1`**
  across the v0.11.2 release, while `pyproject.toml` and `server.json` were
  both bumped correctly. Purely a metadata fix; no behavioral change.

### Added
- `tests/test_metadata.py::test_version_slot_consistency` — regression test
  guarding all three version slots against future drift.

---

## [0.11.2] - 2026-09-07

### Fixed
- **XRechnung CII validation no longer rejects every invoice.** The local `XRECHNUNG` CII validation chain used FeRD's `FACTUR-X_EN16931.xslt` as its EN 16931 base, which enforces the Factur-X BT-24 codelist and fails the XRechnung profile URN (`FX-SCH-A-000556`) — so every XRechnung CII invoice was reported invalid. The genuine CEN `EN16931-CII-validation.xsl` is now bundled and used as the CII base (new stylesheet key `en16931_cii_cen`).

### Changed
- **Bundled XRechnung rules are now a single version-matched set.** The EN 16931 base (UBL + CII) and the XRechnung 3.0.2 CIUS overlay (UBL + CII) are all sourced from the `validator-configuration-xrechnung` v2026-08-31 release, replacing the earlier split (base v2026-01-31 + CIUS from `xrechnung-schematron` v2.6.0) that had drifted out of sync.

### Added
- Vendored the official KoSIT `xrechnung-testsuite` v2026-08-31 positive reference corpus (Apache-2.0) under `specs/xrechnung/testsuite/`, and a new `tests/test_xrechnung_testsuite.py` that validates all 78 standard + CIUS instances clean through the `XRECHNUNG` chain (the `extension`/`cvd` instances are separate XRechnung profiles and are xfailed by design). This corpus is what surfaced the CII fix above.

---

## [0.10.0] - 2026-08-24

### Changed
- **`peppol_send` now emits a real `wsse:Security` message signature.** `mcp-einvoicing-core` v1.20.0 fixed the AS4 transport client's `_apply_message_signature`, which previously computed a signature and discarded it, sending unsigned outbound messages. This is an API-compatible, wire-level behavior change — no code in this package changed to pick it up, but every outbound message sent through this package's `peppol_send` is now actually signed. **Not yet validated against a live sandbox Peppol AP**; treat as unverified at the transport level until that validation runs.
- Lower-bound pin on `mcp-einvoicing-core` raised to `>=1.20.0` (was `>=1.19.0`).
- `xslt2` extra now also chains `mcp-einvoicing-core[xslt2]>=1.20.0` alongside the existing direct `saxonche` pin, so both this package's own Factur-X/XRechnung stylesheets and core's new Peppol EUSR/TSR/MLS validators resolve consistently.

### Added
- Mounted three new opt-in core plugins in `server.py`, alongside the existing Peppol tool plugin:
  - `register_peppol_reporting_tools` (`mcp_einvoicing_core.peppol.reporting_tools`) — `validate_eusr_report`, `validate_tsr_report` (End User / Transaction Statistics Reports). Requires the `[xslt2]` extra.
  - `register_peppol_mls_tools` (`mcp_einvoicing_core.peppol.mls_tools`) — `validate_mls_message`, `build_mls_message` (Message Level Status). Requires the `[xslt2]` extra.
  - `register_en16931_codelist_tools` (`mcp_einvoicing_core.en16931_codelist_tools`) — 13 `list_*`/`check_*` pairs plus `get_en16931_codelist_version` for the EN 16931 semantic code lists. Requires `EINVOICING_EN16931_CODELIST_DIR` to be set to a local copy of the CEF Digital code lists (not bundled).
  - `peppol_directory_search` (public Peppol Directory search) arrives automatically via the existing `register_peppol_tools` mount — no `server.py` change needed for this one.
- All new tools are mounted unconditionally; they raise a clear error at call time (not at registration) when their extra or data directory is missing, matching the existing eDEC codelist tool pattern.

---

## [0.9.0] - 2026-08-22

### Added
- Initial changelog. Prior release history is recorded in the Git tags and
  GitHub Releases for this repository.
