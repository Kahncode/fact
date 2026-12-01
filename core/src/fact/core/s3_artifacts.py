"""
The hosted artifact store: Supabase Storage through its S3 API (`13-storage-and-stack.md`), or any S3.

Only the API holds the storage credentials (`artifact_store.s3`); a runner uploads and downloads through the presigned
URLs it issues (`19-cloud.md`, Credentials stay where they belong). Supabase's endpoint is
`https://<ref>.supabase.co/storage/v1/s3`, with path-style addressing and SigV4, the S3 access keys made on its
dashboard, and a private bucket.
"""

import asyncio
import tempfile
from collections.abc import AsyncIterable
from pathlib import Path
from typing import BinaryIO, cast

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import ClientError
from fact.core.artifacts import ArtifactStore, LocalArtifactStore, PresignMethod, validate_key
from fact.core.presign import URLSigner
from fact.core.settings import S3Settings, Settings

MISSING = frozenset({"404", "NoSuchKey", "NotFound"})
PAST_THE_END = "InvalidRange"
SPOOL_BYTES = 8 * 1024 * 1024  # a streamed upload stays in memory up to this, then spills to a temp file
OPERATIONS = {"GET": "get_object", "PUT": "put_object"}


def open_store(settings: Settings, signer: URLSigner) -> ArtifactStore:
    """Return the API's store: Supabase Storage when `artifact_store.s3` is set, else the local folder signed by `signer`."""
    if (s3 := settings.artifact_store.s3) is not None:
        return S3ArtifactStore.from_settings(s3)
    return LocalArtifactStore(settings.artifacts_dir, signer)


def _code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


class S3ArtifactStore:
    """Stores each artifact as the object `<key>` of one bucket."""

    def __init__(self, client: BaseClient, bucket: str) -> None:
        self.client, self.bucket = client, bucket

    @classmethod
    def from_settings(cls, s3: S3Settings) -> S3ArtifactStore:
        client = boto3.client(
            "s3",
            endpoint_url=s3.endpoint_url,
            region_name=s3.region,
            aws_access_key_id=s3.access_key_id,
            aws_secret_access_key=s3.secret_access_key.get_secret_value(),
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        return cls(client, s3.bucket)

    def put_bytes(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=validate_key(key), Body=data)

    def put_file(self, key: str, path: Path) -> None:
        self.client.upload_file(str(path), self.bucket, validate_key(key))

    async def put_stream(self, key: str, chunks: AsyncIterable[bytes]) -> None:
        """Upload a stream; readers see the object only once it is whole, as with the local store."""
        validate_key(key)
        with tempfile.SpooledTemporaryFile(max_size=SPOOL_BYTES) as f:
            async for chunk in chunks:
                f.write(chunk)
            f.seek(0)
            await asyncio.to_thread(self.client.upload_fileobj, f, self.bucket, key)

    def open(self, key: str) -> BinaryIO:
        """Return the object's body, read as it streams; `FileNotFoundError` when there is none."""
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=validate_key(key))["Body"]
        except ClientError as exc:
            if _code(exc) in MISSING:
                raise FileNotFoundError(key) from exc
            raise
        return cast("BinaryIO", body)

    def exists(self, key: str) -> bool:
        return self._head(key) is not None

    def size(self, key: str) -> int:
        """Bytes the artifact holds now; 0 when it does not exist yet."""
        return self._head(key) or 0

    def read(self, key: str, offset: int, length: int) -> bytes:
        """Up to `length` bytes from `offset`; empty past the end or when the artifact does not exist."""
        byte_range = f"bytes={offset}-{offset + length - 1}"
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=validate_key(key), Range=byte_range)
        except ClientError as exc:
            if _code(exc) in MISSING or _code(exc) == PAST_THE_END:
                return b""
            raise
        return response["Body"].read()

    def presign(self, method: PresignMethod, key: str, expires_in: int) -> str:
        params = {"Bucket": self.bucket, "Key": validate_key(key)}
        return self.client.generate_presigned_url(OPERATIONS[method], Params=params, ExpiresIn=expires_in)

    def delete_prefix(self, prefix: str) -> None:
        """Delete every object under `prefix/` (a folder such as `run_prefix(run_id)`); nothing there is no error."""
        folder = validate_key(prefix).rstrip("/") + "/"
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=folder)
        for page in pages:  # at most 1000 keys a page, as many as one `delete_objects` takes
            if objects := [{"Key": o["Key"]} for o in page.get("Contents", [])]:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects, "Quiet": True})

    def _head(self, key: str) -> int | None:
        try:
            return int(self.client.head_object(Bucket=self.bucket, Key=validate_key(key))["ContentLength"])
        except ClientError as exc:
            if _code(exc) in MISSING:
                return None
            raise
