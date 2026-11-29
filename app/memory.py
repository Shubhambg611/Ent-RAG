import uuid

from psycopg.types.json import Jsonb

from app.config import settings
from app.db import connection

# Every query filters by tenant AND actor, so a user can only read their own conversations,
# even if they guess or are handed someone else's conversation_id.


def history(tenant: str, actor: str, conversation_id: uuid.UUID):
    """Last MEMORY_TURNS question/answer pairs, oldest first, for the model prompt."""
    with connection() as conn:
        return conn.execute("""SELECT role, content FROM (
            SELECT id, role, content FROM chat_messages
            WHERE tenant_id=%s AND actor=%s AND conversation_id=%s ORDER BY id DESC LIMIT %s
        ) recent ORDER BY id ASC""", (tenant, actor, conversation_id, settings.memory_turns * 2)).fetchall()


def save_turn(tenant: str, actor: str, conversation_id: uuid.UUID, question: str, response: str,
              sources: list | None = None):
    with connection() as conn:
        conn.execute("""INSERT INTO chat_messages(tenant_id, actor, conversation_id, role, content, sources)
                        VALUES (%s, %s, %s, 'user', %s, '[]'), (%s, %s, %s, 'assistant', %s, %s)""",
                     (tenant, actor, conversation_id, question,
                      tenant, actor, conversation_id, response, Jsonb(sources or [])))


def list_messages(tenant: str, actor: str, conversation_id: uuid.UUID, limit: int = 100):
    """Most recent `limit` messages of a conversation, oldest first, for displaying in the UI."""
    with connection() as conn:
        return conn.execute("""SELECT id, role, content, sources, created_at FROM (
            SELECT id, role, content, sources, created_at FROM chat_messages
            WHERE tenant_id=%s AND actor=%s AND conversation_id=%s ORDER BY id DESC LIMIT %s
        ) recent ORDER BY id ASC""", (tenant, actor, conversation_id, limit)).fetchall()
