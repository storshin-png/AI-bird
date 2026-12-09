"""Создаёт бакет WAV в S3-совместимом хранилище стенда (идемпотентно)."""

from __future__ import annotations

import os
import sys

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError


def main() -> int:
    bucket = os.environ.get("WAV_S3_BUCKET", "aibird-wav")
    endpoint = os.environ.get("WAV_S3_ENDPOINT", "http://minio:9000")
    access = os.environ.get("WAV_S3_ACCESS_KEY") or os.environ.get("MINIO_ROOT_USER", "aibird")
    secret = os.environ.get("WAV_S3_SECRET_KEY") or os.environ.get("MINIO_ROOT_PASSWORD", "aibird-stand-minio")
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access,
        aws_secret_access_key=secret,
        region_name="us-east-1",
        config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=10),
    )
    try:
        client.head_bucket(Bucket=bucket)
        print(f"бакет {bucket} уже есть")
        return 0
    except ClientError:
        pass
    try:
        client.create_bucket(Bucket=bucket)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
            print(f"не удалось создать бакет {bucket}: {exc}", file=sys.stderr)
            return 1
    print(f"бакет {bucket} готов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
