-- Schema for the Enterprise RAG copilot (PostgreSQL 13+; gen_random_uuid() is built in).
-- Safe to re-run: every statement uses IF NOT EXISTS.

-- Uploaded source documents. The file itself lives in Azure Blob Storage; vectors live in Pinecone.
CREATE TABLE IF NOT EXISTS documents (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id text NOT NULL,
 title text NOT NULL,
 owner_sub text NOT NULL,
 allowed_groups text[] NOT NULL DEFAULT '{}',
 blob_name text NOT NULL UNIQUE,                      -- path inside the Azure Blob container
 content_type text,
 size_bytes bigint,
 status text NOT NULL DEFAULT 'pending'
   CHECK (status IN ('pending','processing','ready','failed','retired')),
 error text,                                          -- why ingestion failed, when status = 'failed'
 chunk_count integer NOT NULL DEFAULT 0,              -- vectors written to Pinecone
 current_version integer NOT NULL DEFAULT 1,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS documents_acl_idx ON documents(tenant_id, status);

-- Persistent short-term conversation memory (last N turns, see MEMORY_TURNS).
CREATE TABLE IF NOT EXISTS chat_messages (
 id bigserial PRIMARY KEY,
 tenant_id text NOT NULL,
 conversation_id uuid NOT NULL,
 actor text NOT NULL,                                 -- user who owns the conversation
 role text NOT NULL CHECK (role IN ('user','assistant')),
 content text NOT NULL,
 sources jsonb NOT NULL DEFAULT '[]',                 -- cited document ids/chunks for assistant answers
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_messages_session_idx ON chat_messages(tenant_id, conversation_id, id DESC);

-- Thumbs up/down on an answer.
CREATE TABLE IF NOT EXISTS feedback (
 id bigserial PRIMARY KEY,
 tenant_id text NOT NULL,
 actor text NOT NULL,
 message_id bigint REFERENCES chat_messages(id) ON DELETE SET NULL,
 rating integer NOT NULL CHECK (rating IN (-1, 1)),
 note text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now()
);

-- Human-in-the-loop queue for questions the guardrails flag as sensitive.
CREATE TABLE IF NOT EXISTS approvals (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id text NOT NULL,
 requester text NOT NULL,
 conversation_id uuid,
 question text NOT NULL,
 reason text NOT NULL DEFAULT '',                     -- which guardrail flagged it
 draft_answer text,                                   -- answer held back until a reviewer approves
 status text NOT NULL DEFAULT 'pending'
   CHECK (status IN ('pending','approved','rejected')),
 reviewer text,
 review_note text,
 created_at timestamptz NOT NULL DEFAULT now(),
 reviewed_at timestamptz
);
CREATE INDEX IF NOT EXISTS approvals_tenant_idx ON approvals(tenant_id, status);

-- Append-only audit trail (uploads, deletions, approvals, admin actions).
CREATE TABLE IF NOT EXISTS audit_events (
 id bigserial PRIMARY KEY,
 actor text NOT NULL,
 tenant_id text NOT NULL,
 action text NOT NULL,
 detail jsonb NOT NULL DEFAULT '{}',
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_tenant_time ON audit_events(tenant_id, created_at DESC);
