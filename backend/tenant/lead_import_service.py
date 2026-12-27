from __future__ import annotations

from io import BytesIO
import re
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from backend.tenant import lead_service
from backend.tenant.service import tenant_conn

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 1000
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

LEAD_COLUMNS = [
    ("Full Name *", "full_name"),
    ("Phone", "phone"),
    ("Email", "email"),
    ("Lead Source", "lead_source"),
    ("Stage Code", "stage_code"),
    ("Purpose", "purpose"),
    ("Preferred Area", "preferred_area"),
    ("Property Type", "property_type"),
    ("Bedrooms", "bedrooms"),
    ("Currency", "currency"),
    ("Budget Min", "budget_min"),
    ("Budget Max", "budget_max"),
    ("Notes", "notes"),
]

ALIASES = {
    "full name": "full_name", "name": "full_name", "lead name": "full_name",
    "phone": "phone", "phone number": "phone", "mobile": "phone", "mobile number": "phone",
    "email": "email", "email address": "email",
    "lead source": "lead_source", "source": "lead_source",
    "stage": "stage_code", "stage code": "stage_code", "pipeline stage": "stage_code",
    "purpose": "purpose", "preferred area": "preferred_area", "area": "preferred_area",
    "property type": "property_type", "bedrooms": "bedrooms", "currency": "currency",
    "budget min": "budget_min", "minimum budget": "budget_min", "min budget": "budget_min",
    "budget max": "budget_max", "maximum budget": "budget_max", "max budget": "budget_max",
    "notes": "notes", "note": "notes",
}


class LeadImportError(ValueError):
    pass


def _header_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().lower()).strip()


def _cell_value(value: Any) -> Any:
    # Preserve phone digits when Excel stored the cell as a number.
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value


def _parse_workbook(content: bytes) -> list[dict[str, Any]]:
    if not content:
        raise LeadImportError("Choose an Excel workbook to upload.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise LeadImportError("Excel workbook exceeds the 10 MB upload limit.")
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise LeadImportError("Unable to read this Excel workbook. Download a fresh Leads.xlsx template and try again.") from exc

    try:
        sheet = workbook["Leads"] if "Leads" in workbook.sheetnames else workbook.active
        header_row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), None)
        if not header_row:
            raise LeadImportError("The Excel workbook is empty.")

        columns: dict[str, int] = {}
        for index, value in enumerate(header_row):
            key = ALIASES.get(_header_key(value))
            if not key:
                continue
            if key in columns:
                raise LeadImportError(f"More than one Excel column maps to '{key.replace('_', ' ')}'.")
            columns[key] = index
        if "full_name" not in columns:
            raise LeadImportError("Missing required Excel column: Full Name.")

        rows: list[dict[str, Any]] = []
        nonempty_rows = 0
        for row_number, cells in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
            values = {field: _cell_value(cells[index] if index < len(cells) else None)
                      for field, index in columns.items()}
            if not any(value is not None and str(value).strip() for value in values.values()):
                continue
            nonempty_rows += 1
            if nonempty_rows > MAX_IMPORT_ROWS:
                raise LeadImportError(f"A workbook can contain up to {MAX_IMPORT_ROWS} non-empty lead rows.")

            if str(values.get("purpose") or "").strip().upper() in {"BUY", "FOR SALE"}:
                values["purpose"] = "SALE"
            elif str(values.get("purpose") or "").strip().upper() == "FOR RENT":
                values["purpose"] = "RENT"

            errors: list[str] = []
            try:
                lead = lead_service.normalize_lead(values)
                email = lead.get("email")
                if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
                    raise ValueError("Email address is invalid.")
            except ValueError as exc:
                lead = None
                errors.append(str(exc))

            rows.append({"row_number": row_number, "lead": lead, "errors": errors})

        if not rows:
            raise LeadImportError("No lead rows were found. Add data below the header row and try again.")
        return rows
    finally:
        workbook.close()


def _phone_digits(lead: dict[str, Any] | None) -> str:
    return re.sub(r"\D", "", str((lead or {}).get("phone") or ""))


def _existing_phone_digits(conn, rows: list[dict[str, Any]]) -> set[str]:
    phones = sorted({_phone_digits(row["lead"]) for row in rows if row["lead"] and _phone_digits(row["lead"])})
    if not phones:
        return set()
    found = conn.execute(
        """SELECT regexp_replace(COALESCE(phone,''),'[^0-9]','','g') AS digits
           FROM leads
           WHERE status='ACTIVE'
             AND regexp_replace(COALESCE(phone,''),'[^0-9]','','g')=ANY(%s)""",
        (phones,),
    ).fetchall()
    return {row["digits"] for row in found}


def _validate_rows(conn, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    existing_phones = _existing_phone_digits(conn, rows)
    seen_phones: dict[str, int] = {}
    for row in rows:
        lead = row["lead"]
        if not lead:
            continue
        digits = _phone_digits(lead)
        if not digits:
            continue
        if digits in seen_phones:
            row["errors"].append(f"Phone number duplicates the one in Excel row {seen_phones[digits]}.")
        elif digits in existing_phones:
            row["errors"].append("Phone number is already used by an active lead.")
        else:
            seen_phones[digits] = row["row_number"]
    return rows


def _public_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output = []
    for row in rows:
        lead = row["lead"] or {}
        imported = bool(row.get("imported"))
        output.append({
            "row_number": row["row_number"],
            "full_name": lead.get("full_name") or "",
            "phone": lead.get("phone") or "",
            "email": lead.get("email") or "",
            "stage_code": lead.get("stage_code") or "NEW",
            "valid": imported or not row["errors"],
            "message": "Imported" if imported else "; ".join(row["errors"]) or "Ready to import",
        })
    return output


def _import_name(value: Any) -> str:
    name = str(value or "").strip()[:120]
    if not name:
        raise LeadImportError("Enter an import name.")
    return name


def preview_leads(tenant: dict[str, Any], content: bytes, import_name: str) -> dict[str, Any]:
    rows = _parse_workbook(content)
    with tenant_conn(tenant) as conn:
        _validate_rows(conn, rows)
    valid = sum(not row["errors"] for row in rows)
    return {"import_name": _import_name(import_name), "total_rows": len(rows), "valid_rows": valid,
            "invalid_rows": len(rows) - valid, "items": _public_rows(rows)}


def import_leads(tenant: dict[str, Any], user_id: str, content: bytes, import_name: str) -> dict[str, Any]:
    rows = _parse_workbook(content)
    clean_import_name = _import_name(import_name)
    imported = 0
    with tenant_conn(tenant) as conn:
        _validate_rows(conn, rows)
        for row in rows:
            lead = row["lead"]
            if not lead or row["errors"]:
                continue
            try:
                lead_service._ensure_unique_phone(conn, lead.get("phone"))
            except ValueError as exc:
                row["errors"].append(str(exc))
                continue

            columns = list(lead.keys()) + ["created_by"]
            placeholders = ",".join(["%s"] * len(columns))
            inserted = conn.execute(
                f"INSERT INTO leads ({','.join(columns)}) VALUES ({placeholders}) RETURNING id",
                tuple(list(lead.values()) + [user_id]),
            ).fetchone()
            lead_service._audit(conn, user_id, "LEAD_CREATED", {
                "lead_id": str(inserted["id"]), "name": lead["full_name"],
                "source": "BULK_IMPORT", "import_name": clean_import_name,
                "row_number": row["row_number"],
            })
            row["imported"] = True
            imported += 1

    public_rows = _public_rows(rows)
    invalid = len(rows) - imported
    return {"import_name": clean_import_name, "total_rows": len(rows), "imported_rows": imported,
            "invalid_rows": invalid, "items": public_rows}


def build_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Leads"
    headers = [name for name, _ in LEAD_COLUMNS]
    sheet.append(headers)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{chr(64 + len(headers))}{MAX_IMPORT_ROWS + 1}"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0B5CAB")
        cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 24
    widths = [24, 20, 30, 22, 18, 16, 24, 22, 12, 12, 16, 16, 42]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[chr(64 + index)].width = width
    sheet.column_dimensions["B"].number_format = "@"
    sheet.column_dimensions["C"].number_format = "@"
    for row_number in range(2, MAX_IMPORT_ROWS + 2):
        sheet.cell(row=row_number, column=2).number_format = "@"
        sheet.cell(row=row_number, column=3).number_format = "@"
    stage_validation = DataValidation(type="list", formula1='"NEW,CONTACTED,QUALIFIED,PROPERTY_SHARED,VIEWING,WON,LOST"')
    purpose_validation = DataValidation(type="list", formula1='"SALE,RENT"', allow_blank=True)
    sheet.add_data_validation(stage_validation)
    sheet.add_data_validation(purpose_validation)
    stage_validation.add("E2:E1001")
    purpose_validation.add("F2:F1001")

    instructions = workbook.create_sheet("Instructions")
    guide = [
        ["AgentOS Lead Import Template"],
        ["Enter one lead per row on the Leads sheet. Keep the header names unchanged."],
        ["Required field", "Full Name"],
        ["Optional fields", "Phone, Email, Lead Source, Stage Code, Purpose, Preferred Area, Property Type, Bedrooms, Currency, Budget Min, Budget Max, Notes"],
        ["Stage Code", "NEW, CONTACTED, QUALIFIED, PROPERTY_SHARED, VIEWING, WON, LOST"],
        ["Purpose", "SALE or RENT (BUY is also accepted as SALE)"],
        ["Phone", "Enter the country calling code (for example, +971) and keep the phone number as text."],
        ["Duplicates", "An active lead with the same phone number is rejected. A repeated phone within this workbook is also rejected."],
        ["Import format", "Upload this Excel workbook (.xlsx). ZIP files and images are not used for lead imports."],
    ]
    for entry in guide:
        instructions.append(entry)
    instructions.column_dimensions["A"].width = 24
    instructions.column_dimensions["B"].width = 105
    instructions.freeze_panes = "A2"
    for cell in instructions[1]:
        cell.font = Font(bold=True, color="FFFFFF", size=14)
        cell.fill = PatternFill("solid", fgColor="0B5CAB")
    for row in instructions.iter_rows(min_row=2):
        row[0].font = Font(bold=True, color="173252")
        row[1].alignment = Alignment(wrap_text=True, vertical="top")

    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()
