"""Multi-modal document upload, integrity manifest, page index, and authenticated file streaming."""

from pathlib import Path
from typing import List
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import ALL_ROLES, require_roles
from app.core.storage import get_blob_store
from app.ingestion.extractors import SUPPORTED_EXTENSIONS
from app.models.core import Document, DocumentBlob, DocumentPage, Project, Revision, User

router = APIRouter(prefix="/documents", tags=["Document Intake"])
settings = get_settings()

_ALL_ALLOWED_EXTS = {
    ".pdf", ".xlsx", ".xls", ".csv", ".kmz", ".kml", ".png", ".jpg", ".jpeg", ".dxf", ".dwg"
}


def _sanitize_filename(raw_name: str) -> str:
    # Strip any path components to prevent path traversal
    name = Path(raw_name).name
    cleaned = "".join(c for c in name if c.isalnum() or c in ("-", "_", ".", " ", "(", ")")).strip()
    return cleaned or "uploaded_file"


@router.post("/upload/{project_id}/{revision_id}", status_code=status.HTTP_201_CREATED)
async def upload_documents(
    project_id: str,
    revision_id: str,
    category: str = Form(...),
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "LEAD_ENGINEER", "CONSULTANT"])),
):
    cat = category.strip().upper()
    if cat not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Invalid document category '{cat}'. Allowed: {sorted(SUPPORTED_EXTENSIONS.keys())}")

    proj = db.query(Project).filter(Project.id == project_id).first()
    rev = db.query(Revision).filter(Revision.id == revision_id, Revision.project_id == project_id).first()
    if not proj or not rev:
        raise HTTPException(status_code=404, detail="Project or revision not found")

    blob_store = get_blob_store()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    uploaded_records = []

    for f in files:
        safe_name = _sanitize_filename(f.filename or "unnamed")
        ext = Path(safe_name).suffix.lower()
        if ext not in _ALL_ALLOWED_EXTS:
            raise HTTPException(status_code=400, detail=f"File '{safe_name}' has disallowed extension '{ext}'.")

        allowed_for_cat = SUPPORTED_EXTENSIONS[cat] | ({".dwg"} if cat == "CAD" else set())
        if ext not in allowed_for_cat:
            raise HTTPException(
                status_code=400,
                detail=f"Extension '{ext}' is not valid for category '{cat}' (allowed: {sorted(allowed_for_cat)}).",
            )

        data = await f.read()
        if len(data) == 0:
            raise HTTPException(status_code=400, detail=f"File '{safe_name}' is empty (0 bytes).")
        if len(data) > max_bytes:
            raise HTTPException(status_code=413, detail=f"File '{safe_name}' exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit.")

        sha256, storage_key, size_bytes = blob_store.put_bytes(data, ext)

        blob = db.query(DocumentBlob).filter(DocumentBlob.sha256 == sha256).first()
        if not blob:
            blob = DocumentBlob(
                sha256=sha256,
                storage_key=storage_key,
                size_bytes=size_bytes,
                mime_type=f.content_type or "application/octet-stream",
            )
            db.add(blob)
            db.flush()

        # Duplicate detection within same revision
        dup_doc = (
            db.query(Document)
            .filter(Document.revision_id == rev.id, Document.sha256 == sha256)
            .first()
        )

        doc = Document(
            project_id=proj.id,
            revision_id=rev.id,
            blob_id=blob.id,
            original_filename=safe_name,
            category=cat,
            file_ext=ext,
            sha256=sha256,
            size_bytes=size_bytes,
            extraction_status="PENDING",
            is_duplicate_of_doc_id=dup_doc.id if dup_doc else None,
            uploaded_by=current_user.id,
        )
        db.add(doc)
        db.flush()

        record_audit_event(
            db,
            user_id=current_user.id,
            user_role=current_user.role,
            action="DOCUMENT_UPLOADED",
            project_id=proj.id,
            revision_id=rev.id,
            justification=f"Uploaded '{safe_name}' ({cat}, {size_bytes} bytes, sha256={sha256[:12]}...)",
            metadata_json={"document_id": doc.id, "duplicate_of": dup_doc.id if dup_doc else None},
        )
        uploaded_records.append(
            {
                "id": doc.id,
                "original_filename": doc.original_filename,
                "category": doc.category,
                "sha256": doc.sha256,
                "size_bytes": doc.size_bytes,
                "is_duplicate": dup_doc is not None,
                "duplicate_of_doc_id": dup_doc.id if dup_doc else None,
                "extraction_status": doc.extraction_status,
            }
        )

    db.commit()
    return {"uploaded": uploaded_records}


@router.get("/manifest/{project_id}/{revision_id}")
def get_document_manifest(
    project_id: str,
    revision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    docs = (
        db.query(Document)
        .filter(Document.project_id == project_id, Document.revision_id == revision_id)
        .order_by(Document.uploaded_at.desc())
        .all()
    )
    users_by_id = {u.id: u.username for u in db.query(User).all()}
    rev = db.query(Revision).filter(Revision.id == revision_id).first()

    return {
        "project_id": project_id,
        "revision_id": revision_id,
        "revision_label": rev.revision_label if rev else "",
        "documents": [
            {
                "id": d.id,
                "original_filename": d.original_filename,
                "category": d.category,
                "file_ext": d.file_ext,
                "revision_label": rev.revision_label if rev else "",
                "uploaded_at": d.uploaded_at,
                "uploaded_by": users_by_id.get(d.uploaded_by or "", "system"),
                "sha256": d.sha256,
                "extraction_status": d.extraction_status,
                "extraction_error": d.extraction_error,
                "page_count": d.page_count,
                "size_bytes": d.size_bytes,
                "is_duplicate_of_doc_id": d.is_duplicate_of_doc_id,
                "quality_flags": d.quality_flags or {},
            }
            for d in docs
        ],
    }


@router.get("/{document_id}/pages")
def get_document_pages(
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    pages = (
        db.query(DocumentPage)
        .filter(DocumentPage.document_id == document_id)
        .order_by(DocumentPage.page_number.asc())
        .all()
    )
    return {
        "document_id": doc.id,
        "filename": doc.original_filename,
        "sha256": doc.sha256,
        "pages": [
            {
                "page_number": p.page_number,
                "width_pt": p.width_pt,
                "height_pt": p.height_pt,
                "estimated_dpi": p.estimated_dpi,
                "char_count": p.char_count,
                "is_scanned_low_dpi": p.is_scanned_low_dpi,
                "is_empty": p.is_empty,
                "has_raster_table": p.has_raster_table,
                "text_excerpt": p.text_excerpt,
            }
            for p in pages
        ],
    }


@router.get("/{document_id}/content")
def stream_document_content(
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    """Authenticated document binary streaming for PDF.js Evidence Inspector."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    blob_store = get_blob_store()
    data = blob_store.get_bytes(doc.blob.storage_key)
    media_type = "application/pdf" if doc.file_ext == ".pdf" else doc.blob.mime_type
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'inline; filename="{doc.original_filename}"',
            "X-Document-SHA256": doc.sha256,
            "Cache-Control": "private, no-store",
        },
    )
