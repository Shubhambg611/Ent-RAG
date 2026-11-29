import io
import logging
from pathlib import Path

from docx import Document
from pypdf import PdfReader

from app.azure_ai import embed_many
from app.config import settings
from app.db import audit, connection
from app.observability import initialize, trace
from app.storage import download
from app.vector import upsert

initialize()

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('atlas.worker')

SUPPORTED = {'.pdf', '.docx', '.txt', '.md'}


def parse(blob: bytes, suffix: str):
    if suffix == '.pdf':
        reader = PdfReader(io.BytesIO(blob))
        return [(i + 1, page.extract_text() or '') for i, page in enumerate(reader.pages)]
    if suffix == '.docx':
        doc = Document(io.BytesIO(blob))
        paragraphs = [p.text for p in doc.paragraphs]
        # Policies often keep key facts in tables; python-docx skips them in doc.paragraphs.
        for table in doc.tables:
            for row in table.rows:
                paragraphs.append(' | '.join(cell.text for cell in row.cells))
        return [(1, '\n'.join(paragraphs))]
    return [(1, blob.decode('utf-8', errors='replace'))]


def chunks(text, size=1200, overlap=180):
    text = ' '.join(text.split())
    pos = 0
    while pos < len(text):
        yield text[pos:pos + size]
        if pos + size >= len(text):
            break
        pos += size - overlap


@trace("process_blob")
def process_blob(blob_name):
    s = settings
    with connection() as conn:
        doc = conn.execute('SELECT * FROM documents WHERE blob_name=%s FOR UPDATE', (blob_name,)).fetchone()
        if not doc or doc['status'] not in ('pending', 'failed'):
            return  # unknown, already ready, retired, or another worker is processing it
        conn.execute("UPDATE documents SET status='processing', error=NULL, updated_at=now() WHERE id=%s",
                     (doc['id'],))
    try:
        suffix = Path(blob_name).suffix.lower()
        if suffix not in SUPPORTED:
            raise ValueError(f'Unsupported file type {suffix or "(none)"}; allowed: {", ".join(sorted(SUPPORTED))}')
        blob = download(blob_name, s.max_upload_bytes)
        if suffix == '.pdf' and not blob.startswith(b'%PDF'):
            raise ValueError('Invalid PDF')
        pages = parse(blob, suffix)
        parts = [(page, part) for page, text in pages for part in chunks(text)]
        if not parts:
            raise ValueError('No extractable text; scanned PDFs need OCR (Azure AI Document Intelligence)')
        embeddings = embed_many([part for _, part in parts])
        vectors = [{'id': f'{doc["id"]}:{doc["current_version"]}:{i}',
                    'values': values,
                    'metadata': {'document_id': str(doc['id']), 'title': doc['title'], 'page': page,
                                 'text': part, 'owner_sub': doc['owner_sub'],
                                 'allowed_groups': doc['allowed_groups']}}
                   for i, ((page, part), values) in enumerate(zip(parts, embeddings))]
        # Keep batches small; Pinecone limits request size and per-vector metadata (40 KB).
        for i in range(0, len(vectors), 50):
            upsert(doc['tenant_id'], vectors[i:i + 50])
        with connection() as conn:
            conn.execute("UPDATE documents SET status='ready', chunk_count=%s, updated_at=now() WHERE id=%s",
                         (len(parts), doc['id']))
            audit(conn, doc['owner_sub'], doc['tenant_id'], 'ingest_ready',
                  {'document_id': str(doc['id']), 'chunks': len(parts)})
        log.info('Ingested document %s chunks=%d', doc['id'], len(parts))
    except Exception as exc:
        log.exception('Ingestion failed for blob %s', blob_name)
        with connection() as conn:
            conn.execute("UPDATE documents SET status='failed', error=%s, updated_at=now() WHERE id=%s",
                         (str(exc)[:500], doc['id']))
            audit(conn, doc['owner_sub'], doc['tenant_id'], 'ingest_failed',
                  {'document_id': str(doc['id']), 'error': str(exc)[:500]})
        raise
