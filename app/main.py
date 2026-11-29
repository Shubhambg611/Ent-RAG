import re
import uuid
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.config import settings
from app.db import audit, connection
from app.demo_context import Principal, principal
from app.guardrails import GuardrailError, classify_input
from app.memory import history, list_messages, save_turn
from app.observability import initialize
from app.rag import chat
from app.storage import upload as upload_blob
from worker.ingest import SUPPORTED, process_blob

initialize()

BASE = Path(__file__).resolve().parent
app = FastAPI(title='Atlas Enterprise RAG', docs_url='/api/docs')
app.mount('/static', StaticFiles(directory=BASE / 'static'), name='static')
templates = Jinja2Templates(directory=BASE / 'templates')

# Questions that ask the assistant to *act* (not just answer) go to the human approval queue.
HITL_KEYWORDS = ('delete', 'export', 'send to', 'update policy')


class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    conversation_id: uuid.UUID | None = None


class Feedback(BaseModel):
    message_id: int | None = None  # chat_messages.id of the assistant answer being rated
    rating: Literal[-1, 1]         # thumbs down / thumbs up (the schema rejects 0)
    note: str = Field(default='', max_length=500)


class ApprovalDecision(BaseModel):
    approve: bool
    note: str = Field(default='', max_length=500)


@app.get('/', response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse('index.html', {
        'request': request, 'mode': 'single-workspace demo',
        'chat_model': settings.azure_openai_chat_deployment,
        'embed_model': settings.azure_openai_embed_deployment})


@app.get('/health/live')
def live():
    return {'status': 'alive'}


@app.get('/health/ready')
def ready():
    try:
        with connection() as conn:
            conn.execute('SELECT 1').fetchone()
        return {'status': 'ready'}
    except Exception as exc:
        raise HTTPException(503, 'Database unavailable') from exc


def _ingest_in_background(blob_name: str):
    try:
        process_blob(blob_name)
    except Exception:
        pass  # process_blob already logged it and stored the error on the document row


@app.post('/api/documents')
async def upload_document(background: BackgroundTasks, file: UploadFile = File(...),
                          groups: str = Form('workspace'), p: Principal = Depends(principal)):
    """Browser sends the file here; it is stored in Azure Blob and ingested in the background.
    Poll GET /api/documents for status pending -> processing -> ready / failed."""
    filename = Path(file.filename or '').name
    suffix = Path(filename).suffix.lower()
    if not filename or len(filename) > 180:
        raise HTTPException(400, 'File name must be 1-180 characters')
    if suffix not in SUPPORTED:
        raise HTTPException(400, 'Allowed types: PDF, DOCX, TXT, MD')
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, f'File larger than {settings.max_upload_bytes // (1024 * 1024)} MB')
    if not data:
        raise HTTPException(400, 'File is empty')
    allowed_groups = [g for g in re.split(r'[,\s]+', groups) if g] or ['workspace']

    doc_id = str(uuid.uuid4())
    blob_name = f'tenants/{p.tenant}/incoming/{doc_id}/v1{suffix}'
    upload_blob(blob_name, data, file.content_type)
    with connection() as conn:
        conn.execute('''INSERT INTO documents(id, tenant_id, title, owner_sub, allowed_groups, blob_name,
                                              content_type, size_bytes, status, current_version)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending', 1)''',
                     (doc_id, p.tenant, filename, p.subject, allowed_groups, blob_name,
                      file.content_type, len(data)))
        audit(conn, p.subject, p.tenant, 'document_uploaded',
              {'document_id': doc_id, 'title': filename, 'bytes': len(data)})
    background.add_task(_ingest_in_background, blob_name)
    return {'document_id': doc_id, 'status': 'pending'}


@app.post('/api/documents/{document_id}/retry')
def retry_document(document_id: uuid.UUID, background: BackgroundTasks, p: Principal = Depends(principal)):
    with connection() as conn:
        row = conn.execute('SELECT blob_name, status FROM documents WHERE id=%s AND tenant_id=%s',
                           (document_id, p.tenant)).fetchone()
    if not row:
        raise HTTPException(404, 'Document not found')
    if row['status'] != 'failed':
        raise HTTPException(409, f"Only failed documents can be retried (status is {row['status']})")
    background.add_task(_ingest_in_background, row['blob_name'])
    return {'document_id': str(document_id), 'status': 'pending'}


@app.get('/api/documents')
def documents(p: Principal = Depends(principal)):
    with connection() as conn:
        rows = conn.execute('''SELECT id, title, status, error, chunk_count, size_bytes, current_version,
                                      allowed_groups, created_at, updated_at
            FROM documents
            WHERE tenant_id=%s AND (allowed_groups && %s::text[] OR owner_sub=%s)
            ORDER BY created_at DESC LIMIT 100''', (p.tenant, list(p.groups), p.subject)).fetchall()
    return {'documents': rows}


@app.post('/api/chat')
def ask(body: Ask, p: Principal = Depends(principal)):
    conversation_id = body.conversation_id or uuid.uuid4()
    reason = classify_input(body.question)
    if reason:
        with connection() as conn:
            audit(conn, p.subject, p.tenant, 'guardrail_input_blocked', {'reason': reason})
        raise HTTPException(400, f'Input guardrail blocked this request ({reason}).')

    hit = next((k for k in HITL_KEYWORDS if k in body.question.lower()), None)
    if settings.hitl_enabled and hit:
        with connection() as conn:
            row = conn.execute('''INSERT INTO approvals(tenant_id, requester, conversation_id, question, reason)
                                  VALUES (%s, %s, %s, %s, %s) RETURNING id''',
                               (p.tenant, p.subject, conversation_id, body.question,
                                f'action keyword: {hit}')).fetchone()
            audit(conn, p.subject, p.tenant, 'approval_requested', {'id': str(row['id']), 'keyword': hit})
        return {'answer': 'This request requires administrator approval before any action. '
                          'Open the Approvals tab to review it.',
                'sources': [], 'status': 'pending_approval', 'approval_id': str(row['id']),
                'conversation_id': str(conversation_id)}

    prior = history(p.tenant, p.subject, conversation_id)
    try:
        result = chat(p, body.question, prior)
    except GuardrailError as exc:
        raise HTTPException(400, str(exc)) from exc

    if '[REDACTED]' in result['answer']:
        with connection() as conn:
            audit(conn, p.subject, p.tenant, 'guardrail_output_blocked',
                  {'conversation_id': str(conversation_id)})
        result['status'] = 'guardrail_redacted'

    save_turn(p.tenant, p.subject, conversation_id, body.question, result['answer'], result['sources'])
    with connection() as conn:
        # id of the assistant message just saved, so the UI can attach thumbs up/down to it
        msg = conn.execute('''SELECT id FROM chat_messages WHERE tenant_id=%s AND actor=%s AND conversation_id=%s
                              AND role='assistant' ORDER BY id DESC LIMIT 1''',
                           (p.tenant, p.subject, conversation_id)).fetchone()
    return {**result, 'conversation_id': str(conversation_id), 'message_id': msg['id']}


@app.get('/api/conversations/{conversation_id}/messages')
def conversation_messages(conversation_id: uuid.UUID, p: Principal = Depends(principal)):
    return {'conversation_id': str(conversation_id),
            'messages': list_messages(p.tenant, p.subject, conversation_id)}


@app.post('/api/feedback')
def feedback(body: Feedback, p: Principal = Depends(principal)):
    with connection() as conn:
        if body.message_id is not None:
            owned = conn.execute('''SELECT 1 FROM chat_messages WHERE id=%s AND tenant_id=%s AND actor=%s
                                    AND role='assistant' ''', (body.message_id, p.tenant, p.subject)).fetchone()
            if not owned:
                raise HTTPException(404, 'Message not found')
        conn.execute('INSERT INTO feedback(tenant_id, actor, message_id, rating, note) VALUES (%s, %s, %s, %s, %s)',
                     (p.tenant, p.subject, body.message_id, body.rating, body.note))
    return {'saved': True}


@app.get('/api/admin/metrics')
def metrics(p: Principal = Depends(principal)):
    if not p.admin:
        raise HTTPException(403, 'Admin only')
    with connection() as conn:
        docs = conn.execute('SELECT status, count(*) AS total FROM documents WHERE tenant_id=%s GROUP BY status',
                            (p.tenant,)).fetchall()
        fb = conn.execute('SELECT rating, count(*) AS total FROM feedback WHERE tenant_id=%s GROUP BY rating',
                          (p.tenant,)).fetchall()
    return {'documents': docs, 'feedback': fb}


@app.get('/api/approvals')
def list_approvals(p: Principal = Depends(principal)):
    if not p.admin:
        raise HTTPException(403, 'Admin only')
    with connection() as conn:
        rows = conn.execute('''SELECT id, requester, question, reason, status, reviewer, review_note,
                                      created_at, reviewed_at
            FROM approvals WHERE tenant_id=%s ORDER BY created_at DESC LIMIT 100''', (p.tenant,)).fetchall()
    return {'approvals': rows}


@app.post('/api/approvals/{approval_id}/decision')
def decide(approval_id: uuid.UUID, body: ApprovalDecision, p: Principal = Depends(principal)):
    if not p.admin:
        raise HTTPException(403, 'Admin only')
    status = 'approved' if body.approve else 'rejected'
    with connection() as conn:
        row = conn.execute('''UPDATE approvals SET status=%s, reviewer=%s, review_note=%s, reviewed_at=now()
                              WHERE id=%s AND tenant_id=%s AND status='pending' RETURNING id''',
                           (status, p.subject, body.note, approval_id, p.tenant)).fetchone()
        if not row:
            raise HTTPException(404, 'Pending approval not found')
        audit(conn, p.subject, p.tenant, 'approval_decided', {'id': str(approval_id), 'approved': body.approve})
    # Approval is a decision record only; it never automatically executes a destructive action.
    return {'status': status, 'executed': False}


@app.get('/api/admin/guardrails')
def guardrail_metrics(p: Principal = Depends(principal)):
    if not p.admin:
        raise HTTPException(403, 'Admin only')
    with connection() as conn:
        rows = conn.execute("""SELECT action, count(*) AS total FROM audit_events
            WHERE tenant_id=%s AND action IN ('guardrail_input_blocked', 'guardrail_output_blocked')
            GROUP BY action ORDER BY action""", (p.tenant,)).fetchall()
    return {'events': rows, 'mode': 'deterministic_demo'}
