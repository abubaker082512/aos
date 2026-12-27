from __future__ import annotations

import io
import json
import re
import shutil
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from openpyxl import Workbook as OpenpyxlWorkbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from backend.core.config import ROOT
from backend.tenant.service import tenant_conn
from backend.tenant import property_service


DUPLICATE_MODES = {"SKIP", "UPDATE", "ERROR"}

IMPORT_ROOT = ROOT / "storage" / "property_imports"
MEDIA_ROOT = ROOT / "storage" / "media"

MAX_IMPORT_ROWS = 5000
MAX_ARCHIVE_MEMBERS = 20000
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
MAX_MEDIA_FILE_BYTES = 100 * 1024 * 1024

MEDIA_FOLDER_TYPES = {
    "images": "IMAGE",
    "floorplans": "FLOORPLAN",
    "brochures": "BROCHURE",
    "videos": "VIDEO",
    "documents": "PDF",
}

MEDIA_EXTENSIONS = {
    "IMAGE": {".jpg", ".jpeg", ".png", ".webp"},
    "FLOORPLAN": {".pdf", ".jpg", ".jpeg", ".png", ".webp"},
    "BROCHURE": {".pdf"},
    "VIDEO": {".mp4", ".mov", ".webm"},
    "PDF": {".pdf"},
}

COLUMN_MAP = {
    "reference number": "reference_number",
    "reference_number": "reference_number",
    "reference": "reference_number",
    "title": "title",
    "description": "description",
    "purpose": "purpose",
    "property type": "property_type",
    "property_type": "property_type",
    "area": "area",
    "community": "community",
    "building": "building",
    "bedrooms": "bedrooms",
    "bathrooms": "bathrooms",
    "price": "price",
    "currency": "currency",
    "size": "size",
    "size unit": "size_unit",
    "size_unit": "size_unit",
    "furnishing status": "furnishing",
    "furnishing": "furnishing",
    "status": "status",
    "agent name": "agent_name",
    "agent_name": "agent_name",
    "agent phone": "agent_phone",
    "agent_phone": "agent_phone",
    "latitude": "latitude",
    "longitude": "longitude",
}


TEMPLATE_QUANTITY_MIN = 1
TEMPLATE_QUANTITY_MAX = 500
TEMPLATE_ROOT = ROOT / "storage" / "property_import_templates"

TEMPLATE_HEADERS = [
    "Reference Number", "Title", "Description", "Purpose", "Property Type",
    "Area", "Community", "Building", "Bedrooms", "Bathrooms", "Price",
    "Currency", "Size", "Size Unit", "Furnishing Status", "Status",
    "Agent Name", "Agent Phone", "Latitude", "Longitude",
]


def _template_reference_prefix(
    tenant: dict[str, Any],
) -> str:
    slug = str(
        tenant.get("slug")
        or "PROPERTY"
    ).upper()

    slug = re.sub(
        r"[^A-Z0-9]+",
        "-",
        slug,
    ).strip("-")

    return (
        slug[:24]
        or "PROPERTY"
    )


def _template_reference_numbers(
    tenant: dict[str, Any],
    quantity: int,
) -> list[str]:
    prefix = _template_reference_prefix(
        tenant
    )

    return [
        f"{prefix}-IMP-{index:04d}"
        for index in range(
            1,
            quantity + 1,
        )
    ]


def _build_template_workbook_bytes(
    tenant: dict[str, Any],
    quantity: int,
) -> tuple[bytes, list[str]]:
    quantity = int(
        quantity
    )

    if not (
        TEMPLATE_QUANTITY_MIN
        <= quantity
        <= TEMPLATE_QUANTITY_MAX
    ):
        raise PropertyImportError(
            "Template quantity must be between "
            f"{TEMPLATE_QUANTITY_MIN} and "
            f"{TEMPLATE_QUANTITY_MAX}."
        )

    refs = _template_reference_numbers(
        tenant,
        quantity,
    )

    workbook = OpenpyxlWorkbook()

    ws = workbook.active
    ws.title = "Properties"

    guide = workbook.create_sheet(
        "Column Guide"
    )

    lists = workbook.create_sheet(
        "_Lists"
    )

    header_fill = PatternFill(
        "solid",
        fgColor="0B6FC2",
    )

    header_font = Font(
        bold=True,
        color="FFFFFF",
    )

    for col_index, header in enumerate(
        TEMPLATE_HEADERS,
        start=1,
    ):
        cell = ws.cell(
            row=1,
            column=col_index,
            value=header,
        )

        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(
            horizontal="center",
            vertical="center",
            wrap_text=True,
        )

    for row_index, reference in enumerate(
        refs,
        start=2,
    ):
        ws.cell(
            row=row_index,
            column=1,
            value=reference,
        )

        ws.cell(
            row=row_index,
            column=12,
            value="AED",
        )

        ws.cell(
            row=row_index,
            column=14,
            value="sqft",
        )

        ws.cell(
            row=row_index,
            column=16,
            value="ACTIVE",
        )

    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 30

    widths = {
        "A": 22, "B": 36, "C": 44, "D": 13, "E": 18,
        "F": 20, "G": 22, "H": 24, "I": 12, "J": 12,
        "K": 16, "L": 12, "M": 14, "N": 12, "O": 20,
        "P": 14, "Q": 18, "R": 20, "S": 14, "T": 14,
    }

    for column, width in (
        widths.items()
    ):
        ws.column_dimensions[
            column
        ].width = width

    list_values = {
        "A": [
            "Purpose",
            "SALE",
            "RENT",
        ],
        "B": [
            "Property Type",
            "Apartment",
            "Villa",
            "Townhouse",
            "Penthouse",
            "Office",
            "Shop",
            "Land",
            "Other",
        ],
        "C": [
            "Size Unit",
            "sqft",
            "sqm",
            "sq m",
        ],
        "D": [
            "Furnishing",
            "FURNISHED",
            "SEMI_FURNISHED",
            "UNFURNISHED",
        ],
        "E": [
            "Status",
            "ACTIVE",
            "INACTIVE",
            "DRAFT",
            "SOLD",
            "RENTED",
            "ARCHIVED",
        ],
    }

    for column, values in (
        list_values.items()
    ):
        for row_index, value in enumerate(
            values,
            start=1,
        ):
            lists[
                f"{column}{row_index}"
            ] = value

    last_input_row = max(
        quantity + 1,
        500,
    )

    validations = [
        (
            DataValidation(
                type="list",
                formula1="'_Lists'!$A$2:$A$3",
                allow_blank=True,
            ),
            f"D2:D{last_input_row}",
        ),
        (
            DataValidation(
                type="list",
                formula1="'_Lists'!$B$2:$B$9",
                allow_blank=True,
            ),
            f"E2:E{last_input_row}",
        ),
        (
            DataValidation(
                type="list",
                formula1="'_Lists'!$C$2:$C$4",
                allow_blank=True,
            ),
            f"N2:N{last_input_row}",
        ),
        (
            DataValidation(
                type="list",
                formula1="'_Lists'!$D$2:$D$4",
                allow_blank=True,
            ),
            f"O2:O{last_input_row}",
        ),
        (
            DataValidation(
                type="list",
                formula1="'_Lists'!$E$2:$E$7",
                allow_blank=True,
            ),
            f"P2:P{last_input_row}",
        ),
    ]

    for validation, cell_range in (
        validations
    ):
        ws.add_data_validation(
            validation
        )

        validation.add(
            cell_range
        )

    guide_headers = [
        "Column",
        "Required",
        "Example / Allowed Values",
        "Notes",
    ]

    guide_rows = [
        (
            "Reference Number",
            "Yes",
            refs[0],
            (
                "Generated automatically. Media "
                "folder name must exactly match "
                "this value."
            ),
        ),
        (
            "Title",
            "Yes",
            "Luxury 4 Bedroom Apartment in Dubai Marina",
            "Customer-facing property title.",
        ),
        (
            "Description",
            "No",
            "Spacious apartment...",
            "Property description/highlights.",
        ),
        (
            "Purpose",
            "Yes",
            "SALE / RENT",
            "Must be SALE or RENT.",
        ),
        (
            "Property Type",
            "Yes",
            "Apartment",
            (
                "Apartment, Villa, Townhouse, "
                "Penthouse, Office, Shop, Land, Other."
            ),
        ),
        (
            "Area",
            "No",
            "Dubai Marina",
            "Primary searchable location.",
        ),
        (
            "Community",
            "No",
            "Marina Gate",
            "Community/project name.",
        ),
        (
            "Building",
            "No",
            "Marina Gate Tower 2",
            "Building/tower name.",
        ),
        (
            "Bedrooms",
            "No",
            "4",
            "Whole number, 0 or greater.",
        ),
        (
            "Bathrooms",
            "No",
            "5",
            "Number, may include .5.",
        ),
        (
            "Price",
            "No",
            "4500000",
            "Numeric, 0 or greater.",
        ),
        (
            "Currency",
            "No",
            "AED",
            "Defaults to AED.",
        ),
        (
            "Size",
            "No",
            "3200",
            "Numeric, 0 or greater.",
        ),
        (
            "Size Unit",
            "No",
            "sqft",
            "Defaults to sqft.",
        ),
        (
            "Furnishing Status",
            "No",
            "FURNISHED",
            (
                "FURNISHED / SEMI_FURNISHED / "
                "UNFURNISHED."
            ),
        ),
        (
            "Status",
            "No",
            "ACTIVE",
            (
                "ACTIVE / INACTIVE / DRAFT / "
                "SOLD / RENTED / ARCHIVED."
            ),
        ),
        (
            "Agent Name",
            "No",
            "Ahmed Khan",
            "Listing agent name.",
        ),
        (
            "Agent Phone",
            "No",
            "+971501234567",
            "Keep as text.",
        ),
        (
            "Latitude",
            "Yes",
            "25.0800",
            "Required. Numeric latitude between -90 and 90.",
        ),
        (
            "Longitude",
            "Yes",
            "55.1400",
            "Required. Numeric longitude between -180 and 180.",
        ),
    ]

    for col_index, header in enumerate(
        guide_headers,
        start=1,
    ):
        cell = guide.cell(
            row=1,
            column=col_index,
            value=header,
        )

        cell.fill = header_fill
        cell.font = header_font

    for row_index, row in enumerate(
        guide_rows,
        start=2,
    ):
        for col_index, value in enumerate(
            row,
            start=1,
        ):
            guide.cell(
                row=row_index,
                column=col_index,
                value=value,
            )

    guide.column_dimensions[
        "A"
    ].width = 24
    guide.column_dimensions[
        "B"
    ].width = 12
    guide.column_dimensions[
        "C"
    ].width = 32
    guide.column_dimensions[
        "D"
    ].width = 60
    guide.freeze_panes = "A2"

    for row in guide.iter_rows():
        for cell in row:
            cell.alignment = Alignment(
                vertical="top",
                wrap_text=True,
            )

    lists.sheet_state = "hidden"

    buffer = io.BytesIO()

    workbook.save(
        buffer
    )

    return (
        buffer.getvalue(),
        refs,
    )


def build_template_package(
    tenant: dict[str, Any],
    quantity: int,
) -> Path:
    quantity = int(
        quantity
    )

    xlsx_bytes, refs = (
        _build_template_workbook_bytes(
            tenant,
            quantity,
        )
    )

    tenant_folder = (
        TEMPLATE_ROOT
        / str(
            tenant["id"]
        )
    )

    tenant_folder.mkdir(
        parents=True,
        exist_ok=True,
    )

    package_path = (
        tenant_folder
        / (
            "AgentOS_Property_Import_Template_"
            f"{quantity}.zip"
        )
    )

    readme = f"""AgentOS Property Import Template

Tenant: {tenant.get('business_name')}
Generated property rows: {quantity}

Reference Numbers are already generated.
Fill the remaining required property fields.

Media folders already match each generated Reference Number.

Duplicate modes:
SKIP   = existing property remains unchanged.
UPDATE = existing property is updated from Excel.
ERROR  = duplicate row is marked invalid.
"""

    with zipfile.ZipFile(
        package_path,
        "w",
        zipfile.ZIP_DEFLATED,
    ) as archive:
        archive.writestr(
            "Properties.xlsx",
            xlsx_bytes,
        )

        archive.writestr(
            "README.txt",
            readme,
        )

        for reference in refs:
            for folder in (
                "Images",
                "Floorplans",
                "Brochures",
                "Videos",
                "Documents",
            ):
                archive.writestr(
                    (
                        f"Media/{reference}/"
                        f"{folder}/"
                        "_PLACE_FILES_HERE.txt"
                    ),
                    (
                        f"Place {folder.lower()} "
                        f"for {reference} here.\n"
                    ),
                )

    return package_path



class PropertyImportError(ValueError):
    pass


def _jsonable(value: Any):
    from decimal import Decimal
    from datetime import date, datetime

    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _slug_name(value: str, fallback: str = "file") -> str:
    value = str(value or "").strip()
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", value)
    value = value.strip("._")
    return value[:180] or fallback


def _header_key(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def _safe_zip_member(name: str) -> PurePosixPath:
    path = PurePosixPath(str(name or "").replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts:
        raise PropertyImportError(f"Unsafe ZIP path: {name}")
    return path


def _existing_references(tenant: dict[str, Any], refs: list[str]) -> dict[str, str]:
    refs = [r for r in refs if r]
    if not refs:
        return {}

    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT id, reference_number
            FROM properties
            WHERE reference_number = ANY(%s)
            """,
            (refs,),
        ).fetchall()

    return {str(r["reference_number"]): str(r["id"]) for r in rows}


def get_batch(tenant: dict[str, Any], batch_id: str) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT *
            FROM property_import_batches
            WHERE id=%s
            LIMIT 1
            """,
            (batch_id,),
        ).fetchone()

    return dict(row) if row else None


def create_batch(
    tenant: dict[str, Any],
    user_id: str,
    *,
    import_name: str,
    original_filename: str,
    duplicate_mode: str,
) -> dict[str, Any]:
    name = str(import_name or "").strip()[:180]
    if not name:
        raise PropertyImportError("Import name is required.")

    original_filename = str(original_filename or "").strip()[:255]
    ext = Path(original_filename).suffix.lower()

    if ext not in {".xlsx", ".zip"}:
        raise PropertyImportError("Upload must be an .xlsx file or .zip package.")

    mode = str(duplicate_mode or "SKIP").strip().upper()
    if mode not in DUPLICATE_MODES:
        raise PropertyImportError("Duplicate mode must be SKIP, UPDATE or ERROR.")

    IMPORT_ROOT.mkdir(parents=True, exist_ok=True)

    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            INSERT INTO property_import_batches(
                import_name,
                original_filename,
                duplicate_mode,
                status,
                created_by
            )
            VALUES(%s,%s,%s,'UPLOADED',%s)
            RETURNING *
            """,
            (name, original_filename, mode, user_id),
        ).fetchone()

        batch_id = str(row["id"])
        folder = IMPORT_ROOT / str(tenant["id"]) / batch_id
        folder.mkdir(parents=True, exist_ok=True)

        stored_filename = f"source{ext}"
        source_path = folder / stored_filename

        conn.execute(
            """
            UPDATE property_import_batches
            SET stored_filename=%s,
                source_path=%s,
                updated_at=NOW()
            WHERE id=%s
            """,
            (stored_filename, str(source_path), batch_id),
        )

    return get_batch(tenant, batch_id)


def source_path_for_batch(tenant: dict[str, Any], batch_id: str) -> Path:
    batch = get_batch(tenant, batch_id)
    if not batch:
        raise PropertyImportError("Import batch not found.")
    path = Path(batch.get("source_path") or "")
    if not path:
        raise PropertyImportError("Import source path is missing.")
    return path


def mark_batch_failed(tenant: dict[str, Any], batch_id: str, message: str):
    with tenant_conn(tenant) as conn:
        conn.execute(
            """
            UPDATE property_import_batches
            SET status='FAILED',
                preview_json=%s::jsonb,
                updated_at=NOW()
            WHERE id=%s
            """,
            (json.dumps({"error": str(message)}), batch_id),
        )


def _read_workbook_rows(xlsx_bytes: bytes) -> list[dict[str, Any]]:
    try:
        wb = load_workbook(
            io.BytesIO(xlsx_bytes),
            read_only=True,
            data_only=True,
        )
    except Exception as exc:
        raise PropertyImportError(f"Unable to read Excel workbook: {exc}") from exc

    if "Properties" in wb.sheetnames:
        ws = wb["Properties"]
    else:
        ws = wb[wb.sheetnames[0]]

    rows = ws.iter_rows(values_only=True)

    try:
        raw_headers = next(rows)
    except StopIteration:
        raise PropertyImportError("Excel workbook is empty.")

    headers: list[str | None] = []
    seen_fields: set[str] = set()

    for raw in raw_headers:
        key = _header_key(raw)
        field = COLUMN_MAP.get(key)
        headers.append(field)

        if field:
            if field in seen_fields:
                raise PropertyImportError(
                    f"Duplicate Excel column maps to '{field}'."
                )
            seen_fields.add(field)

    required_headers = {"reference_number", "title", "purpose", "property_type"}
    missing = required_headers - seen_fields
    if missing:
        display = ", ".join(sorted(missing))
        raise PropertyImportError(f"Missing required Excel columns: {display}")

    result: list[dict[str, Any]] = []

    for row_number, raw_row in enumerate(rows, start=2):
        if row_number > MAX_IMPORT_ROWS + 1:
            raise PropertyImportError(
                f"Import exceeds maximum of {MAX_IMPORT_ROWS} property rows."
            )

        if not any(value not in (None, "") for value in raw_row):
            continue

        payload: dict[str, Any] = {}

        for index, field in enumerate(headers):
            if not field:
                continue
            value = raw_row[index] if index < len(raw_row) else None
            payload[field] = value

        result.append({
            "row_number": row_number,
            "payload": payload,
        })

    if not result:
        raise PropertyImportError("No property rows were found in the workbook.")

    return result


def _package_contents(source_path: Path):
    ext = source_path.suffix.lower()

    if ext == ".xlsx":
        return source_path.read_bytes(), {}, [], 0

    if ext != ".zip":
        raise PropertyImportError("Unsupported import package.")

    media_by_ref: dict[str, list[dict[str, Any]]] = {}
    unmatched: list[dict[str, Any]] = []
    total_media = 0

    try:
        with zipfile.ZipFile(source_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ARCHIVE_MEMBERS:
                raise PropertyImportError("ZIP contains too many files.")

            properties_member = None

            for info in infos:
                member = _safe_zip_member(info.filename)

                if info.is_dir():
                    continue

                if (
                    len(member.parts) == 1
                    and member.name.lower() == "properties.xlsx"
                ):
                    properties_member = info
                    continue

                if not member.parts or member.parts[0].lower() != "media":
                    continue

                if member.name.startswith("_") or member.suffix.lower() == ".txt":
                    continue

                if info.file_size > MAX_MEDIA_FILE_BYTES:
                    unmatched.append({
                        "path": info.filename,
                        "reason": "Media file exceeds 100 MB limit.",
                    })
                    continue

                if len(member.parts) < 4:
                    unmatched.append({
                        "path": info.filename,
                        "reason": "Expected Media/<Reference>/<Category>/<File>.",
                    })
                    continue

                ref = str(member.parts[1]).strip()
                category = str(member.parts[2]).strip().lower()
                media_type = MEDIA_FOLDER_TYPES.get(category)

                if not ref or not media_type:
                    unmatched.append({
                        "path": info.filename,
                        "reason": "Unknown media category.",
                    })
                    continue

                extn = member.suffix.lower()
                if extn not in MEDIA_EXTENSIONS[media_type]:
                    unmatched.append({
                        "path": info.filename,
                        "reason": f"Extension {extn or '(none)'} is not allowed in {category}.",
                    })
                    continue

                total_media += 1
                media_by_ref.setdefault(ref, []).append({
                    "member": info.filename,
                    "media_type": media_type,
                    "category": category,
                    "filename": member.name,
                    "size": int(info.file_size),
                })

            if not properties_member:
                raise PropertyImportError(
                    "ZIP must contain Properties.xlsx at the package root."
                )

            xlsx_bytes = zf.read(properties_member)

    except zipfile.BadZipFile as exc:
        raise PropertyImportError("The uploaded ZIP is not valid.") from exc

    return xlsx_bytes, media_by_ref, unmatched, total_media


def _write_error(
    conn,
    batch_id: str,
    *,
    row_number: int | None,
    reference_number: str | None,
    code: str,
    message: str,
):
    conn.execute(
        """
        INSERT INTO property_import_errors(
            batch_id,row_number,reference_number,error_code,error_message
        )
        VALUES(%s,%s,%s,%s,%s)
        """,
        (batch_id, row_number, reference_number, code, message),
    )


def validate_batch(tenant: dict[str, Any], batch_id: str) -> dict[str, Any]:
    batch = get_batch(tenant, batch_id)
    if not batch:
        raise PropertyImportError("Import batch not found.")

    source_path = Path(batch.get("source_path") or "")
    if not source_path.exists():
        raise PropertyImportError("Uploaded import file was not found.")

    with tenant_conn(tenant) as conn:
        conn.execute(
            """
            UPDATE property_import_batches
            SET status='VALIDATING',updated_at=NOW()
            WHERE id=%s
            """,
            (batch_id,),
        )
        conn.execute("DELETE FROM property_import_errors WHERE batch_id=%s", (batch_id,))
        conn.execute("DELETE FROM property_import_items WHERE batch_id=%s", (batch_id,))

    xlsx_bytes, media_by_ref, unmatched_media, total_media = _package_contents(source_path)
    rows = _read_workbook_rows(xlsx_bytes)

    normalized_rows: list[dict[str, Any]] = []
    refs: list[str] = []
    sheet_seen: set[str] = set()

    for row in rows:
        row_number = row["row_number"]
        payload = row["payload"]
        ref_raw = str(payload.get("reference_number") or "").strip()
        item = {
            "row_number": row_number,
            "reference_number": ref_raw or None,
            "payload": None,
            "action": "CREATE",
            "status": "VALID",
            "message": None,
            "errors": [],
        }

        try:
            normalized = property_service.normalize_property(payload)
            normalized = _jsonable(normalized)
            ref = str(normalized["reference_number"])

            if ref in sheet_seen:
                raise PropertyImportError(
                    f"Reference Number '{ref}' is duplicated inside the Excel file."
                )

            sheet_seen.add(ref)
            refs.append(ref)
            item["reference_number"] = ref
            item["payload"] = normalized

        except Exception as exc:
            item["status"] = "INVALID"
            item["action"] = "ERROR"
            item["message"] = str(exc)
            item["errors"].append(str(exc))

        normalized_rows.append(item)

    existing = _existing_references(tenant, refs)
    duplicate_mode = str(batch["duplicate_mode"]).upper()

    valid_refs = {
        item["reference_number"]
        for item in normalized_rows
        if item["status"] == "VALID" and item["reference_number"]
    }

    matched_media = 0
    for ref, manifest in media_by_ref.items():
        if ref in valid_refs:
            matched_media += len(manifest)
        else:
            for media in manifest:
                unmatched_media.append({
                    "path": media["member"],
                    "reason": f"No valid Excel property row matches Reference Number '{ref}'.",
                })

    summary = {
        "total_rows": len(normalized_rows),
        "valid_rows": 0,
        "invalid_rows": 0,
        "duplicate_rows": 0,
        "skipped_rows": 0,
        "total_media": total_media,
        "matched_media": matched_media,
        "unmatched_media": len(unmatched_media),
        "duplicate_mode": duplicate_mode,
    }

    with tenant_conn(tenant) as conn:
        for item in normalized_rows:
            ref = item["reference_number"]

            if item["status"] == "VALID" and ref in existing:
                summary["duplicate_rows"] += 1

                if duplicate_mode == "SKIP":
                    item["action"] = "SKIP"
                    item["status"] = "SKIPPED"
                    item["message"] = "Existing property will be kept unchanged."
                    summary["skipped_rows"] += 1

                elif duplicate_mode == "UPDATE":
                    item["action"] = "UPDATE"
                    item["message"] = "Existing property will be updated."

                else:
                    item["action"] = "ERROR"
                    item["status"] = "INVALID"
                    item["message"] = "Reference Number already exists."
                    item["errors"].append(item["message"])

            if item["status"] == "VALID":
                summary["valid_rows"] += 1
            elif item["status"] == "INVALID":
                summary["invalid_rows"] += 1

            manifest = media_by_ref.get(ref or "", []) if ref else []

            conn.execute(
                """
                INSERT INTO property_import_items(
                    batch_id,row_number,reference_number,action,
                    validation_status,property_payload,media_manifest,
                    media_count,message
                )
                VALUES(
                    %s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s
                )
                """,
                (
                    batch_id,
                    item["row_number"],
                    ref,
                    item["action"],
                    item["status"],
                    json.dumps(item["payload"] or {}),
                    json.dumps(manifest),
                    len(manifest),
                    item["message"],
                ),
            )

            for error_message in item["errors"]:
                _write_error(
                    conn,
                    batch_id,
                    row_number=item["row_number"],
                    reference_number=ref,
                    code="ROW_VALIDATION",
                    message=error_message,
                )

        for media_error in unmatched_media:
            _write_error(
                conn,
                batch_id,
                row_number=None,
                reference_number=None,
                code="MEDIA_UNMATCHED",
                message=f"{media_error['path']}: {media_error['reason']}",
            )

        preview = {
            **summary,
            "unmatched_media_files": unmatched_media[:100],
        }

        conn.execute(
            """
            UPDATE property_import_batches
            SET
                total_rows=%s,
                valid_rows=%s,
                invalid_rows=%s,
                duplicate_rows=%s,
                skipped_rows=%s,
                total_media=%s,
                matched_media=%s,
                unmatched_media=%s,
                status='VALIDATED',
                preview_json=%s::jsonb,
                validated_at=NOW(),
                updated_at=NOW()
            WHERE id=%s
            """,
            (
                summary["total_rows"],
                summary["valid_rows"],
                summary["invalid_rows"],
                summary["duplicate_rows"],
                summary["skipped_rows"],
                summary["total_media"],
                summary["matched_media"],
                summary["unmatched_media"],
                json.dumps(preview),
                batch_id,
            ),
        )

    return batch_details(tenant, batch_id)


def _property_by_reference(tenant: dict[str, Any], reference_number: str):
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT id
            FROM properties
            WHERE reference_number=%s
            LIMIT 1
            """,
            (reference_number,),
        ).fetchone()
    return dict(row) if row else None


def _media_target(
    tenant: dict[str, Any],
    property_id: str,
    category: str,
    filename: str,
) -> tuple[Path, str]:
    clean_name = _slug_name(filename, "media")
    clean_category = _slug_name(category, "files").lower()

    relative = (
        Path("tenants")
        / str(tenant["id"])
        / "properties"
        / str(property_id)
        / clean_category
        / clean_name
    )

    disk_path = MEDIA_ROOT / relative
    public_url = "/media/" + relative.as_posix()

    return disk_path, public_url


def _save_media_for_item(
    tenant: dict[str, Any],
    source_path: Path,
    property_id: str,
    manifest: list[dict[str, Any]],
) -> int:
    if not manifest or source_path.suffix.lower() != ".zip":
        return 0

    imported = 0

    with zipfile.ZipFile(source_path, "r") as zf:
        for index, media in enumerate(manifest, start=1):
            member = media["member"]
            _safe_zip_member(member)

            target, public_url = _media_target(
                tenant,
                property_id,
                media["category"],
                media["filename"],
            )
            target.parent.mkdir(parents=True, exist_ok=True)

            with zf.open(member, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)

            with tenant_conn(tenant) as conn:
                existing = conn.execute(
                    """
                    SELECT id
                    FROM property_media
                    WHERE property_id=%s AND file_url=%s
                    LIMIT 1
                    """,
                    (property_id, public_url),
                ).fetchone()

                if existing:
                    conn.execute(
                        """
                        UPDATE property_media
                        SET media_type=%s,
                            display_order=%s
                        WHERE id=%s
                        """,
                        (media["media_type"], index, existing["id"]),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO property_media(
                            property_id,media_type,file_url,display_order
                        )
                        VALUES(%s,%s,%s,%s)
                        """,
                        (property_id, media["media_type"], public_url, index),
                    )

            imported += 1

    return imported


def commit_batch(
    tenant: dict[str, Any],
    user_id: str,
    batch_id: str,
) -> dict[str, Any]:
    batch = get_batch(tenant, batch_id)
    if not batch:
        raise PropertyImportError("Import batch not found.")

    if batch["status"] != "VALIDATED":
        raise PropertyImportError("Only a validated import can be committed.")

    source_path = Path(batch.get("source_path") or "")
    if not source_path.exists():
        raise PropertyImportError("Import source file is missing.")

    with tenant_conn(tenant) as conn:
        conn.execute(
            """
            UPDATE property_import_batches
            SET status='IMPORTING',updated_at=NOW()
            WHERE id=%s
            """,
            (batch_id,),
        )

        items = conn.execute(
            """
            SELECT *
            FROM property_import_items
            WHERE batch_id=%s
            ORDER BY row_number
            """,
            (batch_id,),
        ).fetchall()

    imported_rows = 0
    updated_rows = 0
    skipped_rows = 0
    imported_media = 0
    failed = 0

    for raw_item in items:
        item = dict(raw_item)
        action = item["action"]
        status = item["validation_status"]

        if status == "INVALID":
            failed += 1
            continue

        if action == "SKIP" or status == "SKIPPED":
            skipped_rows += 1
            continue

        payload = dict(item.get("property_payload") or {})
        manifest = list(item.get("media_manifest") or [])
        ref = str(item["reference_number"])

        try:
            if action == "UPDATE":
                current = _property_by_reference(tenant, ref)
                if not current:
                    row = property_service.create_property(
                        tenant,
                        user_id,
                        payload,
                    )
                    imported_rows += 1
                else:
                    row = property_service.update_property(
                        tenant,
                        user_id,
                        str(current["id"]),
                        payload,
                    )
                    updated_rows += 1
            else:
                row = property_service.create_property(
                    tenant,
                    user_id,
                    payload,
                )
                imported_rows += 1

            property_id = str(row["id"])

            media_count = _save_media_for_item(
                tenant,
                source_path,
                property_id,
                manifest,
            )
            imported_media += media_count

            with tenant_conn(tenant) as conn:
                conn.execute(
                    """
                    UPDATE property_import_items
                    SET property_id=%s,
                        imported_at=NOW(),
                        message=%s
                    WHERE id=%s
                    """,
                    (
                        property_id,
                        (
                            f"{action} completed; "
                            f"{media_count} media file(s) imported."
                        ),
                        item["id"],
                    ),
                )

        except Exception as exc:
            failed += 1
            with tenant_conn(tenant) as conn:
                conn.execute(
                    """
                    UPDATE property_import_items
                    SET validation_status='INVALID',
                        action='ERROR',
                        message=%s
                    WHERE id=%s
                    """,
                    (str(exc), item["id"]),
                )
                _write_error(
                    conn,
                    batch_id,
                    row_number=item["row_number"],
                    reference_number=ref,
                    code="IMPORT_FAILED",
                    message=str(exc),
                )

    with tenant_conn(tenant) as conn:
        conn.execute(
            """
            UPDATE property_import_batches
            SET
                imported_rows=%s,
                updated_rows=%s,
                skipped_rows=%s,
                invalid_rows=invalid_rows + %s,
                imported_media=%s,
                status='COMPLETED',
                imported_at=NOW(),
                updated_at=NOW()
            WHERE id=%s
            """,
            (
                imported_rows,
                updated_rows,
                skipped_rows,
                failed,
                imported_media,
                batch_id,
            ),
        )

        conn.execute(
            """
            INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'PROPERTY_BULK_IMPORT',%s::jsonb)
            """,
            (
                user_id,
                json.dumps({
                    "batch_id": batch_id,
                    "imported_rows": imported_rows,
                    "updated_rows": updated_rows,
                    "skipped_rows": skipped_rows,
                    "imported_media": imported_media,
                }),
            ),
        )

    return batch_details(tenant, batch_id)


def list_batches(
    tenant: dict[str, Any],
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT
                id,import_name,original_filename,duplicate_mode,
                total_rows,valid_rows,imported_rows,updated_rows,
                skipped_rows,duplicate_rows,invalid_rows,
                total_media,matched_media,unmatched_media,imported_media,
                status,created_at,validated_at,imported_at
            FROM property_import_batches
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (max(1, min(int(limit), 200)),),
        ).fetchall()

    return [dict(row) for row in rows]


def batch_details(
    tenant: dict[str, Any],
    batch_id: str,
) -> dict[str, Any]:
    batch = get_batch(tenant, batch_id)
    if not batch:
        raise PropertyImportError("Import batch not found.")

    with tenant_conn(tenant) as conn:
        items = conn.execute(
            """
            SELECT
                id,row_number,reference_number,action,
                validation_status,property_id,media_count,message,imported_at
            FROM property_import_items
            WHERE batch_id=%s
            ORDER BY row_number
            LIMIT 500
            """,
            (batch_id,),
        ).fetchall()

        errors = conn.execute(
            """
            SELECT
                id,row_number,reference_number,error_code,error_message,created_at
            FROM property_import_errors
            WHERE batch_id=%s
            ORDER BY id
            LIMIT 500
            """,
            (batch_id,),
        ).fetchall()

    return {
        "batch": batch,
        "items": [dict(r) for r in items],
        "errors": [dict(r) for r in errors],
    }
