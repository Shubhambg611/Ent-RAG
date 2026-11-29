import functools
import logging
import time

from app.config import settings

log = logging.getLogger("rag")

# Rius (GlassFlow) tracing is optional: if the glassflow-rius package is installed and a key is set,
# each @trace-decorated call becomes a span; otherwise @trace only logs the duration.
_rius_span = None
_rius_client = None
_kinds = {}
_initialized = False

# How each @trace name appears in the Rius trace view (anything else is a CHAIN step).
_KIND_BY_NAME = {'chat': 'AGENT', 'retrieve': 'RETRIEVER', 'search': 'RETRIEVER',
                 'embed': 'EMBEDDING', 'embed_many': 'EMBEDDING'}


def initialize():
    """Start Rius tracing once per process. Safe to call more than once; never raises."""
    global _rius_span, _rius_client, _kinds, _initialized
    if _initialized:
        return
    _initialized = True
    if not settings.rius_api_key or settings.rius_disabled:
        log.info("Rius tracing off (no RIUS_API_KEY or RIUS_DISABLED=true)")
        return
    try:
        import rius
        from rius import SpanKind, start_as_current_span

        # The openai extra auto-traces every Azure OpenAI call (model, tokens, latency) as a child span.
        _rius_client = rius.init(api_key=settings.rius_api_key,
                                 service_name=settings.rius_service_name,
                                 capture_content=settings.rius_capture_content)
        _kinds = {name: SpanKind[kind] for name, kind in _KIND_BY_NAME.items()}
        _rius_span = start_as_current_span
        log.info("Rius tracing on (service=%s, capture_content=%s)",
                 settings.rius_service_name, settings.rius_capture_content)
    except Exception as exc:  # package missing or init failed: never break the app over tracing
        log.warning("Rius tracing disabled: %s", exc)


def flush():
    """Send buffered spans now (useful at the end of short scripts)."""
    if _rius_client is not None:
        _rius_client.flush()


def trace(name):
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            try:
                if _rius_span is not None:
                    kind = _kinds.get(name)
                    with (_rius_span(name, kind=kind) if kind else _rius_span(name)):
                        return fn(*args, **kwargs)
                return fn(*args, **kwargs)
            finally:
                log.info("%s took %.0f ms", name, (time.perf_counter() - start) * 1000)
        return wrapper
    return decorator
