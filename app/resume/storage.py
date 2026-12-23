"""Готовые PDF в S3-совместимом хранилище.

Ключ ``resume/v<версия>/<язык>.pdf`` привязан к опубликованной версии: после
публикации у текущей версии новый номер, старый файл просто перестаёт
запрашиваться. Клиент синхронный (boto3), в API его вызывают через поток.
"""

from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.content.i18n import Lang
from app.settings import Settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

StorageErrors = (BotoCoreError, ClientError, OSError)
MISSING = ("404", "NoSuchKey", "NoSuchBucket")


class StorageUnavailableError(RuntimeError):
    """Хранилище не настроено или не отвечает."""


def object_key(version: int, lang: Lang) -> str:
    return f"resume/v{version}/{lang}.pdf"


class Storage:
    def __init__(self, client: "S3Client", bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    @classmethod
    def from_settings(cls, settings: Settings) -> "Storage":
        if settings.s3_endpoint_url is None:
            raise StorageUnavailableError("S3_ENDPOINT_URL не задан")
        key_id = settings.s3_access_key_id
        secret = settings.s3_secret_access_key
        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=key_id.get_secret_value() if key_id else None,
            aws_secret_access_key=secret.get_secret_value() if secret else None,
            config=Config(
                s3={"addressing_style": "path"},
                connect_timeout=3,
                read_timeout=10,
                retries={"max_attempts": 2},
            ),
        )
        return cls(client, settings.s3_bucket)

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in MISSING:
                return False
            raise StorageUnavailableError(str(error)) from error
        except StorageErrors as error:
            raise StorageUnavailableError(str(error)) from error
        return True

    def put(self, key: str, data: bytes) -> None:
        """Положить файл; бакет создаётся при первой записи."""
        try:
            try:
                self._put(key, data)
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") != "NoSuchBucket":
                    raise
                self.client.create_bucket(Bucket=self.bucket)
                self._put(key, data)
        except StorageErrors as error:
            raise StorageUnavailableError(str(error)) from error

    def _put(self, key: str, data: bytes) -> None:
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=data, ContentType="application/pdf"
        )

    def get(self, key: str) -> bytes | None:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            body: bytes = response["Body"].read()
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in MISSING:
                return None
            raise StorageUnavailableError(str(error)) from error
        except StorageErrors as error:
            raise StorageUnavailableError(str(error)) from error
        return body
