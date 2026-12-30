"""
The hosted artifact store: Supabase Storage through its S3 API (`docs/guides/development.md`), or any S3.

Only the API holds the storage credentials (`artifact_store.s3`); a runner uploads and downloads through the presigned
URLs it issues (`docs/spec/secrets.md`, Credentials stay where they belong). Supabase's endpoint is
`https://<ref>.supabase.co/storage/v1/s3`, with path-style addressing and SigV4, the S3 access keys made on its
dashboard, and a private bucket. Like the local store it scrubs each text artifact a factory process writes
(`fact.core.artifacts.scrubbed`), with the secrets the API holds.
"""

import asyncio
import tempfile
from collections.abc import AsyncIterable, Collection
from typing import BinaryIO, cast

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import ClientError
from fact.core.artifacts import (
    NO_PART,
    ArtifactPart,
    ArtifactStat,
    ArtifactStore,
    LocalArtifactStore,
    PresignMethod,
    scrubbed,
    validate_key,
)
from fact.core.held_secrets import held_from_settings
from fact.core.presign import URLSigner
from fact.core.secrets import Held
from fact.core.settings import Settings
from fact.core.settings_sections import S3Settings

MISSING = frozenset({"404", "NoSuchKey", "NotFound"})
PAST_THE_END = "InvalidRange"
SPOOL_BYTES = 8 * 1024 * 1024  # a streamed upload stays in memory up to this, then spills to a temp file
OPERATIONS = {"GET": "get_object", "PUT": "put_object"}


def open_store(settings: Settings, signer: URLSigner) -> ArtifactStore:
    """Return the API's store: Supabase Storage when `artifact_store.s3` is set, else the local folder signed by `signer`."""
    held = held_from_settings(settings)
    if (s3 := settings.artifact_store.s3) is not None:
        return S3ArtifactStore.from_settings(s3, held)
    return LocalArtifactStore(settings.artifacts_dir, signer, held)


def _code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


class S3ArtifactStore:
    """Stores each artifact as the object `<key>` of one bucket, a text scrubbed of `held`."""

    def __init__(self, client: BaseClient, bucket: str, held: Held | None = None) -> None:
        self.client, self.bucket = client, bucket
        self.held: Held = held or {}

    @classmethod
    def from_settings(cls, s3: S3Settings, held: Held | None = None) -> S3ArtifactStore:
        client = boto3.client(
            "s3",
            endpoint_url=s3.endpoint_url,
            region_name=s3.region,
            aws_access_key_id=s3.access_key_id,
            aws_secret_access_key=s3.secret_access_key.get_secret_value(),
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        return cls(client, s3.bucket, held)

    def put_bytes(self, key: str, data: bytes) -> None:
        validate_key(key)
        self.client.put_object(Bucket=self.bucket, Key=key, Body=scrubbed(data, self.held))

    async def put_stream(self, key: str, chunks: AsyncIterable[bytes], *, scrub: bool = True) -> None:
        """Upload a stream; readers see the object only once it is whole, as with the local store."""
        validate_key(key)
        if scrub:
            data = bytearray()
            async for chunk in chunks:
                data += chunk
            await asyncio.to_thread(self.put_bytes, key, bytes(data))
            return
        with tempfile.SpooledTemporaryFile(max_size=SPOOL_BYTES) as f:
            async for chunk in chunks:
                f.write(chunk)
            f.seek(0)
            await asyncio.to_thread(self.client.upload_fileobj, f, self.bucket, key)

    def copy(self, source: str, key: str) -> None:
        """Store the bytes of `source` as `key` too, copied by the store itself; `FileNotFoundError` when there are none."""
        origin = {"Bucket": self.bucket, "Key": validate_key(source)}
        try:
            self.client.copy_object(Bucket=self.bucket, Key=validate_key(key), CopySource=origin)
        except ClientError as exc:
            if _code(exc) in MISSING:
                raise FileNotFoundError(source) from exc
            raise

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
        return self.stat(key) is not None

    def stat(self, key: str) -> ArtifactStat | None:
        """Size and version (its ETag) of the stored bytes; None when the artifact does not exist yet."""
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=validate_key(key))
        except ClientError as exc:
            if _code(exc) in MISSING:
                return None
            raise
        return ArtifactStat(int(head["ContentLength"]), str(head.get("ETag", "")))

    def read(self, key: str, offset: int, length: int) -> ArtifactPart:
        """Up to `length` stored bytes from `offset`; empty past the end or when the artifact does not exist."""
        byte_range = f"bytes={offset}-{offset + length - 1}"
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=validate_key(key), Range=byte_range)
        except ClientError as exc:
            if _code(exc) in MISSING or _code(exc) == PAST_THE_END:
                return NO_PART
            raise
        _, _, whole = str(response.get("ContentRange", "")).rpartition("/")  # `bytes 0-1/1234`
        size = int(whole) if whole.isdigit() else int(response["ContentLength"])
        return ArtifactPart(response["Body"].read(), str(response.get("ETag", "")), size)

    def presign(self, method: PresignMethod, key: str, expires_in: int) -> str:
        params = {"Bucket": self.bucket, "Key": validate_key(key)}
        return self.client.generate_presigned_url(OPERATIONS[method], Params=params, ExpiresIn=expires_in)

    def delete_prefix(self, prefix: str, keep: Collection[str] = ()) -> None:
        """
        Delete every object under `prefix/` (a folder such as `run_prefix(run_id)`) but the keys in `keep`.

        Nothing there is no error; an object S3 could not delete, which it answers beside a 200, is an `OSError`.
        """
        folder = validate_key(prefix).rstrip("/") + "/"
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=folder)
        for page in pages:  # at most 1000 keys a page, as many as one `delete_objects` takes
            if objects := [{"Key": o["Key"]} for o in page.get("Contents", []) if o["Key"] not in keep]:
                answer = self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects, "Quiet": True})
                if errors := answer.get("Errors"):
                    msg = f"S3 did not delete {len(errors)} object(s) under {folder}, the first: {errors[0]}"
                    raise OSError(msg)
