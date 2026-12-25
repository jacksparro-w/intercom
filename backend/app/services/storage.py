import base64
import hashlib
import hmac
import json
import logging
import time
from typing import Any, Optional
from urllib.parse import quote
import uuid

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class PrivateObjectStorage:
    """S3-compatible private bucket storage issuing short-lived presigned or HMAC-proxied URLs."""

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

    def mint_proxy_stream_token(
        self,
        *,
        bucket: str,
        key: str,
        original_name: str,
        inline: bool,
        ttl_seconds: int,
    ) -> str:
        settings = get_settings()
        payload_bytes = json.dumps(
            {
                "b": bucket,
                "k": key,
                "n": original_name,
                "i": inline,
                "exp": int(time.time()) + ttl_seconds,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
        sig = hmac.new(
            settings.secret_key.encode("utf-8"),
            b64.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        return f"{b64}.{sig}"

    def verify_proxy_stream_token(self, token: str) -> Optional[dict[str, Any]]:
        settings = get_settings()
        parts = token.split(".", 1)
        if len(parts) != 2:
            return None
        b64, sig = parts
        expected = hmac.new(
            settings.secret_key.encode("utf-8"),
            b64.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        padding = "=" * (-len(b64) % 4)
        try:
            claims = json.loads(
                base64.urlsafe_b64decode(b64 + padding).decode("utf-8")
            )
        except Exception:
            return None
        if int(claims.get("exp", 0)) < int(time.time()):
            return None
        return claims

    def get_private_object_stream(self, *, bucket: str, key: str):
        client = self._internal_client()
        return client.get_object(Bucket=bucket, Key=key)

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
        if settings.s3_public_endpoint_url.strip().lower() in ("proxy", ""):
            token = self.mint_proxy_stream_token(
                bucket=bucket,
                key=key,
                original_name=original_name,
                inline=inline,
                ttl_seconds=ttl,
            )
            return f"/api/files/stream?token={quote(token)}"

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
