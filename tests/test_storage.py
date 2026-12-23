from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock

import boto3
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from moto import mock_aws

from app.resume.storage import Storage, StorageUnavailableError, object_key
from app.settings import Settings

BUCKET = "resume"


@pytest.fixture
def storage() -> Iterator[Storage]:
    with mock_aws():
        yield Storage(boto3.client("s3", region_name="us-east-1"), BUCKET)


def settings(**values: Any) -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://u@localhost/db",
        redis_url="redis://localhost/0",
        site_url="http://localhost:8080",
        **values,
    )


def test_object_key() -> None:
    assert object_key(3, "en") == "resume/v3/en.pdf"


def test_put_creates_bucket_and_reads_back(storage: Storage) -> None:
    key = object_key(1, "ru")
    assert storage.get(key) is None
    storage.put(key, b"%PDF-1")
    assert storage.exists(key)
    assert not storage.exists(object_key(2, "ru"))
    assert storage.get(key) == b"%PDF-1"
    assert storage.get(object_key(1, "en")) is None


def test_from_settings_requires_endpoint() -> None:
    with pytest.raises(StorageUnavailableError):
        Storage.from_settings(settings())


def test_from_settings() -> None:
    storage = Storage.from_settings(
        settings(
            s3_endpoint_url="http://storage:8333",
            s3_access_key_id="id",
            s3_secret_access_key="secret",
        )
    )
    assert storage.bucket == BUCKET
    assert storage.client.meta.endpoint_url == "http://storage:8333"


def denied(operation: str) -> ClientError:
    return ClientError({"Error": {"Code": "AccessDenied"}}, operation)


def test_errors_become_unavailable() -> None:
    client = MagicMock()
    client.head_object.side_effect = denied("HeadObject")
    client.get_object.side_effect = EndpointConnectionError(endpoint_url="http://x")
    client.put_object.side_effect = denied("PutObject")
    storage = Storage(client, BUCKET)
    with pytest.raises(StorageUnavailableError):
        storage.exists("k")
    with pytest.raises(StorageUnavailableError):
        storage.get("k")
    with pytest.raises(StorageUnavailableError):
        storage.put("k", b"")
    client.head_object.side_effect = EndpointConnectionError(endpoint_url="http://x")
    with pytest.raises(StorageUnavailableError):
        storage.exists("k")
    client.get_object.side_effect = denied("GetObject")
    with pytest.raises(StorageUnavailableError):
        storage.get("k")
