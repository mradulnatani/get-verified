"""Safe file, CSV, template JSON, and batch metadata storage helpers."""

from __future__ import annotations

import csv
import json
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_EMAIL_COL_CANDIDATES = (
    "email",
    "e-mail",
    "email_address",
    "email address",
    "mail",
    "recipient_email",
    "recipient email",
)
_NAME_COL_CANDIDATES = (
    "name",
    "full_name",
    "full name",
    "recipient",
    "recipient_name",
    "student_name",
    "student",
)


class StorageError(ValueError):
    """Raised when a file, template, or batch operation is invalid."""


def resolve_safe_path(base_dir: Path, filename: str) -> Path:
    """Resolve *filename* strictly inside *base_dir*, preventing path traversal."""
    if not filename or "\x00" in filename:
        raise StorageError("Invalid filename.")
    base_resolved = base_dir.resolve()
    target = (base_resolved / filename).resolve()
    if not target.is_relative_to(base_resolved) or target == base_resolved:
        raise StorageError("Invalid file path.")
    return target


def validate_identifier(value: str, label: str = "ID") -> str:
    """Ensure template/batch IDs contain only safe filename characters."""
    if not value or not _SAFE_ID_RE.match(value) or ".." in value:
        raise StorageError(f"Invalid {label}.")
    return value


def slugify(text: str, fallback: str = "item") -> str:
    """Turn arbitrary text into a clean lowercase slug suitable for IDs/filenames."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", (text or "").strip()).strip("-").lower()
    return cleaned[:60] or fallback


def _unique_filename(directory: Path, desired_name: str) -> str:
    """Return a non-colliding filename inside *directory*."""
    candidate = directory / desired_name
    if not candidate.exists():
        return desired_name
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        new_name = f"{stem}_{counter}{suffix}"
        if not (directory / new_name).exists():
            return new_name
        counter += 1


# ---------------------------------------------------------------------------
# Uploads (images & CSVs)
# ---------------------------------------------------------------------------

def save_uploaded_image(file: FileStorage, upload_dir: Path, allowed_exts: frozenset[str]) -> str:
    if not file or not file.filename:
        raise StorageError("Please select an image file.")
    safe_name = secure_filename(file.filename)
    if not safe_name:
        raise StorageError("Invalid image filename.")
    ext = Path(safe_name).suffix.lower()
    if ext not in allowed_exts:
        allowed_str = ", ".join(sorted(allowed_exts))
        raise StorageError(f"Unsupported image type '{ext}'. Allowed: {allowed_str}")

    upload_dir.mkdir(parents=True, exist_ok=True)
    final_name = _unique_filename(upload_dir, safe_name)
    dest = resolve_safe_path(upload_dir, final_name)
    file.save(dest)

    # Verify it is actually a readable image
    try:
        with Image.open(dest) as img:
            img.verify()
    except (UnidentifiedImageError, OSError) as exc:
        dest.unlink(missing_ok=True)
        raise StorageError("Uploaded file is not a valid image.") from exc

    return final_name


def save_uploaded_csv(file: FileStorage, upload_dir: Path, allowed_exts: frozenset[str]) -> str:
    if not file or not file.filename:
        raise StorageError("Please select a CSV file.")
    safe_name = secure_filename(file.filename)
    if not safe_name:
        raise StorageError("Invalid CSV filename.")
    ext = Path(safe_name).suffix.lower()
    if ext not in allowed_exts:
        raise StorageError("Only .csv files are supported.")

    upload_dir.mkdir(parents=True, exist_ok=True)
    final_name = _unique_filename(upload_dir, safe_name)
    dest = resolve_safe_path(upload_dir, final_name)
    file.save(dest)

    try:
        headers, rows = read_csv(dest)
        if not headers:
            raise StorageError("CSV file has no header row.")
        if not rows:
            raise StorageError("CSV file has no data rows.")
    except StorageError:
        dest.unlink(missing_ok=True)
        raise
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise StorageError(f"Could not read CSV file: {exc}") from exc

    return final_name


def list_images(upload_dir: Path, allowed_exts: frozenset[str]) -> list[str]:
    if not upload_dir.exists():
        return []
    return sorted(
        p.name
        for p in upload_dir.iterdir()
        if p.is_file() and p.suffix.lower() in allowed_exts
    )


def list_csvs(upload_dir: Path) -> list[str]:
    if not upload_dir.exists():
        return []
    return sorted(
        p.name
        for p in upload_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".csv"
    )


def delete_uploaded_file(upload_dir: Path, filename: str) -> None:
    target = resolve_safe_path(upload_dir, filename)
    if not target.exists() or not target.is_file():
        raise StorageError(f"File not found: {filename}")
    target.unlink()


# ---------------------------------------------------------------------------
# CSV reading & column detection
# ---------------------------------------------------------------------------

def read_csv(csv_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a CSV safely using stdlib csv (no pandas NaN/float coercion)."""
    if not csv_path.exists():
        raise StorageError(f"CSV file not found: {csv_path.name}")

    raw_bytes = csv_path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise StorageError("Unable to decode CSV file encoding.")

    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        return [], []

    # Strip whitespace around headers and drop empty trailing columns
    raw_fields = [f for f in reader.fieldnames]
    clean_fields: list[str] = []
    seen: dict[str, int] = {}
    for col in raw_fields:
        name = (col or "").strip()
        if not name:
            name = "column"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        clean_fields.append(name)

    rows: list[dict[str, str]] = []
    for raw_row in reader:
        cleaned: dict[str, str] = {}
        has_value = False
        for raw_key, clean_key in zip(raw_fields, clean_fields):
            val = raw_row.get(raw_key)
            val_str = "" if val is None else str(val).strip()
            if val_str:
                has_value = True
            cleaned[clean_key] = val_str
        if has_value:
            rows.append(cleaned)

    return clean_fields, rows


def detect_column(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    """Case-insensitively find the best matching column name."""
    lowered = {col.strip().lower(): col for col in columns}
    for cand in candidates:
        if cand in lowered:
            return lowered[cand]
    # Secondary substring match (e.g. "Work Email")
    for col in columns:
        col_l = col.strip().lower()
        if any(cand in col_l for cand in candidates):
            return col
    return None


def detect_email_column(columns: list[str]) -> str | None:
    return detect_column(columns, _EMAIL_COL_CANDIDATES)


def detect_name_column(columns: list[str]) -> str | None:
    return detect_column(columns, _NAME_COL_CANDIDATES)


# ---------------------------------------------------------------------------
# Templates JSON CRUD
# ---------------------------------------------------------------------------

def normalize_placement(raw: dict[str, Any], index: int = 0) -> dict[str, Any]:
    """Validate and normalize a single placement item."""
    kind = str(raw.get("kind") or "column").strip().lower()
    if kind not in ("column", "static"):
        kind = "column"

    align = str(raw.get("align") or "left").strip().lower()
    if align not in ("left", "center", "right"):
        align = "left"

    font_family = str(raw.get("font_family") or "sans").strip().lower()
    if font_family not in ("sans", "serif", "mono"):
        font_family = "sans"

    def _clamp_float(val: Any, default: float = 0.1) -> float:
        try:
            f = float(val)
        except (TypeError, ValueError):
            f = default
        return max(0.0, min(1.0, f))

    try:
        font_size = max(6, min(400, int(round(float(raw.get("font_size", 32))))))
    except (TypeError, ValueError):
        font_size = 32

    placement_id = str(raw.get("id") or f"fld_{index}_{uuid.uuid4().hex[:6]}")
    color = str(raw.get("color") or "#000000").strip()

    return {
        "id": placement_id,
        "kind": kind,
        "col": str(raw.get("col") or "").strip(),
        "text": str(raw.get("text") or ""),
        "x": _clamp_float(raw.get("x"), 0.5),
        "y": _clamp_float(raw.get("y"), 0.5),
        "font_size": font_size,
        "color": color,
        "align": align,
        "font_family": font_family,
        "bold": bool(raw.get("bold", True)),
        "italic": bool(raw.get("italic", False)),
    }


def save_template(template_dir: Path, payload: dict[str, Any], template_id: str | None = None) -> dict[str, Any]:
    """Create or update a template JSON descriptor."""
    template_dir.mkdir(parents=True, exist_ok=True)
    image = str(payload.get("image") or "").strip()
    csv_file = str(payload.get("csv") or "").strip()
    if not image:
        raise StorageError("Template image is required.")

    raw_name = str(payload.get("name") or "").strip()
    if not raw_name:
        raw_name = Path(image).stem

    now = int(time.time())
    if template_id:
        tid = validate_identifier(template_id, "template ID")
        existing_path = resolve_safe_path(template_dir, f"{tid}.json")
        created_at = now
        if existing_path.exists():
            try:
                created_at = json.loads(existing_path.read_text(encoding="utf-8")).get("created_at", now)
            except (json.JSONDecodeError, OSError):
                created_at = now
    else:
        tid = f"{slugify(raw_name, 'template')}_{now}_{uuid.uuid4().hex[:4]}"
        created_at = now

    raw_placements = payload.get("placements") or []
    placements = [normalize_placement(p, idx) for idx, p in enumerate(raw_placements)]

    record = {
        "id": tid,
        "name": raw_name,
        "image": image,
        "csv": csv_file,
        "placements": placements,
        "created_at": created_at,
        "updated_at": now,
    }

    target = resolve_safe_path(template_dir, f"{tid}.json")
    target.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def load_template(template_dir: Path, template_id: str) -> dict[str, Any]:
    tid = validate_identifier(template_id, "template ID")
    target = resolve_safe_path(template_dir, f"{tid}.json")
    if not target.exists():
        raise StorageError(f"Template not found: {tid}")
    data = json.loads(target.read_text(encoding="utf-8"))
    # Normalize legacy templates that lacked id/name/kind/align
    data.setdefault("id", tid)
    data.setdefault("name", tid)
    data.setdefault("csv", "")
    data["placements"] = [normalize_placement(p, i) for i, p in enumerate(data.get("placements") or [])]
    return data


def list_templates(template_dir: Path) -> list[dict[str, Any]]:
    if not template_dir.exists():
        return []
    items: list[dict[str, Any]] = []
    for path in template_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            tid = data.get("id") or path.stem
            items.append(
                {
                    "id": tid,
                    "name": data.get("name") or tid,
                    "image": data.get("image", ""),
                    "csv": data.get("csv", ""),
                    "placement_count": len(data.get("placements") or []),
                    "updated_at": data.get("updated_at") or int(path.stat().st_mtime),
                }
            )
        except (json.JSONDecodeError, OSError):
            continue
    items.sort(key=lambda t: t["updated_at"], reverse=True)
    return items


def delete_template(template_dir: Path, template_id: str) -> None:
    tid = validate_identifier(template_id, "template ID")
    target = resolve_safe_path(template_dir, f"{tid}.json")
    if not target.exists():
        raise StorageError(f"Template not found: {tid}")
    target.unlink()


def duplicate_template(template_dir: Path, template_id: str) -> dict[str, Any]:
    original = load_template(template_dir, template_id)
    original["name"] = f"{original['name']} (Copy)"
    return save_template(template_dir, original, template_id=None)


# ---------------------------------------------------------------------------
# Batch metadata CRUD
# ---------------------------------------------------------------------------

def create_batch_dir(generated_dir: Path, template_id: str) -> tuple[str, Path]:
    generated_dir.mkdir(parents=True, exist_ok=True)
    batch_id = f"{slugify(template_id, 'batch')}_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    batch_dir = resolve_safe_path(generated_dir, batch_id)
    batch_dir.mkdir(parents=True, exist_ok=True)
    return batch_id, batch_dir


def get_batch_dir(generated_dir: Path, batch_id: str) -> Path:
    bid = validate_identifier(batch_id, "batch ID")
    batch_dir = resolve_safe_path(generated_dir, bid)
    if not batch_dir.exists() or not batch_dir.is_dir():
        raise StorageError(f"Batch not found: {bid}")
    return batch_dir


def save_batch_meta(batch_dir: Path, meta: dict[str, Any]) -> None:
    meta_path = batch_dir / "meta.json"
    tmp_path = batch_dir / "meta.json.tmp"
    tmp_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    tmp_path.replace(meta_path)


def load_batch_meta(generated_dir: Path, batch_id: str) -> dict[str, Any]:
    batch_dir = get_batch_dir(generated_dir, batch_id)
    meta_path = batch_dir / "meta.json"
    if meta_path.exists():
        return json.loads(meta_path.read_text(encoding="utf-8"))

    # Legacy fallback for batches generated before meta.json existed
    files = _sorted_generated_files(batch_dir)
    csv_path = batch_dir / "data.csv"
    headers: list[str] = []
    rows: list[dict[str, str]] = []
    if csv_path.exists():
        headers, rows = read_csv(csv_path)
    email_col = detect_email_column(headers)
    name_col = detect_name_column(headers)
    items = []
    for idx, fname in enumerate(files):
        row = rows[idx] if idx < len(rows) else {}
        items.append(
            {
                "index": idx,
                "filename": fname,
                "email": row.get(email_col, "") if email_col else "",
                "recipient_name": row.get(name_col, "") if name_col else f"Recipient {idx + 1}",
                "status": "pending",
                "sent_at": None,
                "error": None,
            }
        )
    return {
        "id": batch_id,
        "template_id": "",
        "template_name": batch_id,
        "image": "",
        "csv": "data.csv" if csv_path.exists() else "",
        "output_format": Path(files[0]).suffix.lstrip(".").lower() if files else "png",
        "columns": headers,
        "email_column": email_col or "",
        "name_column": name_col or "",
        "created_at": int(batch_dir.stat().st_mtime),
        "items": items,
    }


def _sorted_generated_files(batch_dir: Path) -> list[str]:
    def sort_key(p: Path) -> tuple[int, str]:
        match = re.match(r"^(\d+)", p.stem)
        return (int(match.group(1)) if match else 10**9, p.name)

    files = [
        p
        for p in batch_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf")
    ]
    files.sort(key=sort_key)
    return [p.name for p in files]


def list_batches(generated_dir: Path) -> list[dict[str, Any]]:
    if not generated_dir.exists():
        return []
    batches: list[dict[str, Any]] = []
    for entry in generated_dir.iterdir():
        if not entry.is_dir():
            continue
        try:
            meta = load_batch_meta(generated_dir, entry.name)
        except (StorageError, json.JSONDecodeError, OSError):
            continue
        items = meta.get("items") or []
        batches.append(
            {
                "id": meta.get("id", entry.name),
                "template_name": meta.get("template_name", entry.name),
                "output_format": meta.get("output_format", "png"),
                "created_at": meta.get("created_at", int(entry.stat().st_mtime)),
                "total": len(items),
                "sent": sum(1 for i in items if i.get("status") == "sent"),
                "failed": sum(1 for i in items if i.get("status") == "failed"),
                "pending": sum(1 for i in items if i.get("status", "pending") == "pending"),
            }
        )
    batches.sort(key=lambda b: b["created_at"], reverse=True)
    return batches


def delete_batch(generated_dir: Path, batch_id: str) -> None:
    batch_dir = get_batch_dir(generated_dir, batch_id)
    shutil.rmtree(batch_dir)


def get_latest_batch_id(generated_dir: Path) -> str | None:
    batches = list_batches(generated_dir)
    return batches[0]["id"] if batches else None
