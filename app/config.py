from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Field names map to .env variables case-insensitively (azure_openai_api_key <- AZURE_OPENAI_API_KEY)
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')

    # Azure OpenAI (Microsoft Foundry) - one resource key works for every deployment
    azure_openai_endpoint: str = ''  # https://<resource>.openai.azure.com/openai/v1
    azure_openai_api_key: str = ''
    azure_openai_chat_deployment: str = 'Ministral-3B'
    azure_openai_embed_deployment: str = 'text-embedding-3-small'
    embed_dim: int = 1536  # must match the Pinecone index dimension

    # Azure Blob Storage (uploaded source documents)
    azure_storage_connection_string: str = ''
    azure_storage_container: str = 'documents'
    max_upload_bytes: int = 10485760  # 10 MB

    # PostgreSQL (chat history, app records, HITL approval queue)
    database_url: str = ''  # Render PostgreSQL External Database URL

    # Pinecone (vector index)
    pinecone_api_key: str = ''
    pinecone_index: str = 'rag-index'
    pinecone_cloud: str = 'aws'
    pinecone_region: str = 'us-east-1'
    pinecone_ready_timeout: int = 180

    # Rius (GlassFlow) observability
    rius_api_key: str = ''
    rius_service_name: str = 'rag-service'
    rius_disabled: bool = False
    rius_capture_content: bool = False  # False = send timings/metadata only, never prompt or document text

    # RAG behaviour
    min_relevance: float = 0.25
    hitl_enabled: bool = True
    memory_turns: int = 6


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
