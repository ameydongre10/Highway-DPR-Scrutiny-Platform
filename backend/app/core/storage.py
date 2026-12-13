"""Content-addressed object storage abstraction (Local FS or S3/MinIO)."""

import hashlib
from pathlib import Path
from typing import Tuple

from sqlalchemy.orm import Session

from app.core.config import get_settings

settings = get_settings()


class BlobStore:
    """Stores immutable document blobs keyed by SHA-256 fingerprint."""

    def __init__(self) -> None:
        self.backend = settings.STORAGE_BACKEND.lower()
        self.local_dir = settings.resolve_path(settings.LOCAL_STORAGE_DIR)
        if self.backend == "local":
            self.local_dir.mkdir(parents=True, exist_ok=True)
        else:
            import boto3
            self._s3 = boto3.client(
                "s3",
                endpoint_url=settings.S3_ENDPOINT_URL,
                aws_access_key_id=settings.S3_ACCESS_KEY,
                aws_secret_access_key=settings.S3_SECRET_KEY,
                region_name=settings.S3_REGION,
            )
            self._ensure_bucket()

    def _ensure_bucket(self) -> None:
        try:
            self._s3.head_bucket(Bucket=settings.S3_BUCKET_NAME)
        except Exception:
            self._s3.create_bucket(Bucket=settings.S3_BUCKET_NAME)

    @staticmethod
    def compute_sha256(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def put_bytes(self, data: bytes, ext: str = "") -> Tuple[str, str, int]:
        """Store bytes idempotently by SHA-256; returns (sha256, storage_key, size_bytes)."""
        sha256 = self.compute_sha256(data)
        safe_ext = "".join(c for c in ext.lower() if c.isalnum() or c == ".")
        storage_key = f"{sha256[:2]}/{sha256[2:4]}/{sha256}{safe_ext}"

        if self.backend == "local":
            target = (self.local_dir / storage_key).resolve()
            # Prevent path traversal
            if not str(target).startswith(str(self.local_dir.resolve())):
                raise ValueError("Unsafe storage key resolved outside blob directory")
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                target.write_bytes(data)
        else:
            self._s3.put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=storage_key,
                Body=data,
            )
        return sha256, storage_key, len(data)

    def get_bytes(self, storage_key: str) -> bytes:
        """Retrieve immutable blob bytes by storage_key."""
        if self.backend == "local":
            target = (self.local_dir / storage_key).resolve()
            if not str(target).startswith(str(self.local_dir.resolve())):
                raise ValueError("Path traversal blocked")
            if not target.exists():
                raise FileNotFoundError(f"Blob missing: {storage_key}")
            return target.read_bytes()
        obj = self._s3.get_object(Bucket=settings.S3_BUCKET_NAME, Key=storage_key)
        return obj["Body"].read()

    def get_local_path(self, storage_key: str) -> Path:
        """Return safe local path when using local storage (or materialize temp copy if S3)."""
        if self.backend == "local":
            target = (self.local_dir / storage_key).resolve()
            if not str(target).startswith(str(self.local_dir.resolve())):
                raise ValueError("Path traversal blocked")
            return target
        cache_dir = self.local_dir / "_s3_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        local_target = (cache_dir / Path(storage_key).name).resolve()
        if not local_target.exists():
            local_target.write_bytes(self.get_bytes(storage_key))
        return local_target


def get_blob_store() -> BlobStore:
    return BlobStore()


class BlobUnavailableError(FileNotFoundError):
    """The file is in neither local storage nor the database copy."""


def save_blob(db: Session, data: bytes, ext: str, mime_type: str):
    """Store a file and return its DocumentBlob.

    With local storage a copy is also kept in the database, because hosts such as Render's free plan
    wipe the local disk on every restart.
    """
    from app.models.core import BlobContent, DocumentBlob

    store = get_blob_store()
    sha256, storage_key, size_bytes = store.put_bytes(data, ext)
    blob = db.query(DocumentBlob).filter(DocumentBlob.sha256 == sha256).first()
    if not blob:
        blob = DocumentBlob(sha256=sha256, storage_key=storage_key, size_bytes=size_bytes, mime_type=mime_type)
        db.add(blob)
        db.flush()
    if store.backend == "local" and size_bytes <= settings.DB_FILE_COPY_MAX_MB * 1024 * 1024:
        if not db.query(BlobContent.sha256).filter(BlobContent.sha256 == sha256).first():
            db.add(BlobContent(sha256=sha256, data=data))
            db.flush()
    return blob


def local_blob_path(db: Session, blob) -> Path:
    """Return a local path for the blob, restoring the file from the database copy if the disk was wiped."""
    from app.models.core import BlobContent

    store = get_blob_store()
    path = store.get_local_path(blob.storage_key)
    if not path.exists():
        copy = db.get(BlobContent, blob.sha256)
        if copy is None:
            raise BlobUnavailableError("The stored file is no longer available on this server. Please upload it again.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(copy.data)
    return path


def blob_is_available(db: Session, blob) -> bool:
    """Check availability without loading the file."""
    from app.models.core import BlobContent

    store = get_blob_store()
    if store.backend != "local" or store.get_local_path(blob.storage_key).exists():
        return True
    return db.query(BlobContent.sha256).filter(BlobContent.sha256 == blob.sha256).first() is not None
