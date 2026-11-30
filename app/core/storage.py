"""Files in Cloudflare R2 (S3-compatible): profile images.

`get_storage` builds the client once from the R2_* settings; it answers 503 while they aren't
set, so the rest of the app runs without storage. Files are public at R2_PUBLIC_URL/<key>.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

import boto3
from fastapi import Depends

from app.core.config import settings
from app.core.exceptions.app_error import AppError

if TYPE_CHECKING:
    # Type stubs only (a dev dependency): never imported when the app runs
    from mypy_boto3_s3 import S3Client

logger = logging.getLogger(__name__)


@dataclass
class FileStorage:
    client: "S3Client"
    bucket: str
    public_url: str

    def url_of(self, key: str) -> str:
        return f"{self.public_url}/{key}"

    def key_of(self, url: str | None) -> str | None:
        """The key of one of our files from its URL (None for anything else, e.g. Google's)."""
        prefix = f"{self.public_url}/"
        return url[len(prefix) :] if url and url.startswith(prefix) else None

    async def put(self, key: str, data: bytes, content_type: str) -> str:
        """Store a file (its key never changes, so it's cached for good); its public URL."""
        await asyncio.to_thread(
            self.client.put_object,
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            CacheControl="public, max-age=31536000, immutable",
        )
        return self.url_of(key)

    async def delete_url(self, url: str | None) -> None:
        """Delete one of our files by its URL; anything else is left alone. Never fails the
        request: a leftover file is only wasted space."""
        key = self.key_of(url)
        if key is None:
            return
        try:
            await asyncio.to_thread(self.client.delete_object, Bucket=self.bucket, Key=key)
        except Exception:
            logger.warning("Couldn't delete %s from storage", key, exc_info=True)


_storage: FileStorage | None = None


def configured_storage() -> FileStorage | None:
    """The storage, or None while the R2_* settings aren't all set."""
    global _storage
    if _storage is None:
        endpoint = settings.r2_endpoint
        secret = settings.R2_SECRET_ACCESS_KEY
        if not (endpoint and settings.R2_ACCESS_KEY_ID and secret and settings.R2_BUCKET):
            return None
        if not settings.R2_PUBLIC_URL:
            return None
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=settings.R2_ACCESS_KEY_ID,
            aws_secret_access_key=secret.get_secret_value(),
            region_name="auto",
        )
        _storage = FileStorage(client, settings.R2_BUCKET, settings.R2_PUBLIC_URL)
    return _storage


def get_storage() -> FileStorage:
    storage = configured_storage()
    if storage is None:
        raise AppError(503, "Image uploads aren't set up on this server yet.")
    return storage


StorageDep = Annotated[FileStorage, Depends(get_storage)]
OptionalStorageDep = Annotated[FileStorage | None, Depends(configured_storage)]
