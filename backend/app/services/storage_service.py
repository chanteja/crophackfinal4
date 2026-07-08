"""
app/services/storage_service.py — S3-compatible object storage (Cloudflare R2).

v8 Fix:
  - New aioboto3.Session() was created on every upload/download call, which
    creates a new connection pool each time. Under load this exhausts file
    descriptors and slows every request. Fixed: session is cached as a class
    attribute on first use (lazy singleton pattern, safe for async context).
"""

import logging
from typing import Optional
from backend.app.core.config import settings

logger = logging.getLogger(__name__)


class StorageService:
    _session = None  # Class-level lazy cache — one session for all instances

    def _get_session(self):
        if StorageService._session is None:
            import aioboto3
            StorageService._session = aioboto3.Session(
                aws_access_key_id=settings.S3_ACCESS_KEY,
                aws_secret_access_key=settings.S3_SECRET_KEY,
            )
        return StorageService._session

    async def upload(self, data: bytes, key: str, content_type: str = "image/jpeg") -> str:
        if not settings.S3_ACCESS_KEY:
            logger.info(f"[Storage] No S3 key — would upload {len(data)} bytes to {key}")
            return f"https://placeholder.r2.dev/{key}"
        try:
            session = self._get_session()
            async with session.client("s3", endpoint_url=settings.S3_ENDPOINT_URL) as s3:
                await s3.put_object(
                    Bucket=settings.S3_BUCKET_NAME,
                    Key=key,
                    Body=data,
                    ContentType=content_type,
                )
            return f"{settings.S3_PUBLIC_URL}/{key}"
        except Exception as e:
            logger.error(f"Storage upload failed [{key}]: {e}")
            return ""

    async def download(self, key: str) -> bytes:
        try:
            session = self._get_session()
            async with session.client("s3", endpoint_url=settings.S3_ENDPOINT_URL) as s3:
                resp = await s3.get_object(Bucket=settings.S3_BUCKET_NAME, Key=key)
                return await resp["Body"].read()
        except Exception as e:
            logger.error(f"Storage download failed [{key}]: {e}")
            raise
