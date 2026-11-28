import os
from dotenv import load_dotenv
from azure.storage.blob import BlobServiceClient

load_dotenv()
svc = BlobServiceClient.from_connection_string(os.environ["AZURE_STORAGE_CONNECTION_STRING"])
c = svc.get_container_client(os.environ["AZURE_STORAGE_CONTAINER"])
c.upload_blob("test.txt", b"hello blob", overwrite=True)
print("blobs:", [b.name for b in c.list_blobs()])
print("read back:", c.download_blob("test.txt").readall().decode())
c.delete_blob("test.txt")
print("deleted test.txt - blob storage OK")
