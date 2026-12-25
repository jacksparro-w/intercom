import logging
from typing import Optional
import uuid

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class PrivateObjectStorage:
    """S3-compatible private bucket storage issuing short-lived presigned URLs."""

    def __init__(self) -> None:
        self._bucket_ensured = False

    def _internal_client(self):
        settings = get_settings()
        return boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    def _public_presign_client(self):
        settings = get_settings()
        return boto3.client(
            "s3",
            endpoint_url=settings.s3_public_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    def ensure_buckets(self) -> None:
        if self._bucket_ensured:
            return
        settings = get_settings()
        client = self._internal_client()
        for bucket in (settings.s3_bucket_name, settings.s3_quarantine_bucket):
            try:
                client.head_bucket(Bucket=bucket)
            except ClientError:
                client.create_bucket(Bucket=bucket)
        self._bucket_ensured = True

    def put_private_object(
        self,
        *,
        data: bytes,
        extension: str,
        mime_type: str,
        prefix: str = "uploads",
        quarantine: bool = False,
    ) -> tuple[str, str]:
        settings = get_settings()
        self.ensure_buckets()
        bucket = (
            settings.s3_quarantine_bucket if quarantine else settings.s3_bucket_name
        )
        key = f"{prefix}/{uuid.uuid4().hex}.{extension.lstrip('.')}"
        client = self._internal_client()
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=data,
            ContentType=mime_type,
        )
        return bucket, key

    def generate_signed_url(
        self,
        *,
        bucket: str,
        key: str,
        original_name: str,
        inline: bool = False,
        ttl_seconds: Optional[int] = None,
    ) -> str:
        settings = get_settings()
        ttl = ttl_seconds or settings.s3_presigned_ttl_seconds
        disposition = (
            f'inline; filename="{original_name}"'
            if inline
            else f'attachment; filename="{original_name}"'
        )
        client = self._public_presign_client()
        return client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": bucket,
                "Key": key,
                "ResponseContentDisposition": disposition,
            },
            ExpiresIn=ttl,
        )


storage_service = PrivateObjectStorage()
