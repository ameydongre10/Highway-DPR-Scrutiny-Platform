"""Content-addressed object storage abstraction (Local FS or S3/MinIO)."""

import hashlib
from pathlib import Path
from typing import Tuple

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
