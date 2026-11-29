from functools import lru_cache

from azure.storage.blob import BlobServiceClient, ContainerClient

from app.config import settings


@lru_cache(maxsize=1)
def container() -> ContainerClient:
    if not settings.azure_storage_connection_string:
        raise RuntimeError('AZURE_STORAGE_CONNECTION_STRING is missing from .env')
    service = BlobServiceClient.from_connection_string(settings.azure_storage_connection_string)
    return service.get_container_client(settings.azure_storage_container)


def upload(blob_name: str, data: bytes, content_type: str | None = None):
    from azure.storage.blob import ContentSettings
    container().upload_blob(blob_name, data, overwrite=True,
                            content_settings=ContentSettings(content_type=content_type) if content_type else None)


def download(blob_name: str, max_bytes: int) -> bytes:
    """Download a blob, refusing anything larger than max_bytes."""
    blob = container().get_blob_client(blob_name)
    if blob.get_blob_properties().size > max_bytes:
        raise ValueError('Upload too large')
    data = blob.download_blob(offset=0, length=max_bytes + 1).readall()
    if len(data) > max_bytes:
        raise ValueError('Upload too large')
    return data


def delete(blob_name: str):
    container().delete_blob(blob_name, delete_snapshots='include')
