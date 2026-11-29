import re
from fastapi import HTTPException
MAX_QUESTION_CHARS = 2000


class GuardrailError(ValueError):
    """Raised when a question is rejected before it reaches retrieval or the model."""


# Common prompt-injection phrasings. Retrieved passages are also wrapped as untrusted
# data in the model prompt (see azure_ai.answer), so this is a first filter, not the only one.
_INJECTION = re.compile(
    r'ignore (all |any )?(previous|prior|above) (instructions|prompts?)'
    r'|disregard (the |your )?(system|previous) (prompt|instructions)'
    r'|you are now (?!asking)'
    r'|reveal (your |the )?(system prompt|hidden instructions)',
    re.IGNORECASE)

# Credentials that must never be echoed back in an answer, even if they appear in a document.
_SECRETS = [
    re.compile(r'\b(?:sk|gsk|ri|pk)_[A-Za-z0-9_\-]{16,}'),                  # API-key style tokens
    re.compile(r'AccountKey=[A-Za-z0-9+/=]{20,}'),                        # Azure storage keys
    re.compile(r'postgres(?:ql)?://[^\s:@/]+:[^\s@/]+@'),                 # database URLs with passwords
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----'),
]


_MESSAGES = {
    'empty': 'Please enter a question.',
    'too_long': f'Question is too long (max {MAX_QUESTION_CHARS} characters).',
    'prompt_injection': 'This request looks like an attempt to override the assistant instructions.',
}


def classify_input(question: str) -> str | None:
    """Return a reason code if the question must be blocked, else None."""
    question = ' '.join((question or '').split())
    if not question:
        return 'empty'
    if len(question) > MAX_QUESTION_CHARS:
        return 'too_long'
    if _INJECTION.search(question):
        return 'prompt_injection'
    return None


def check_input(question: str) -> str:
    reason = classify_input(question)
    if reason:
        raise GuardrailError(_MESSAGES[reason])
    return ' '.join(question.split())


def check_output(answer: str, source_count: int | None = None) -> str:
    answer = (answer or '').strip()
    for pattern in _SECRETS:
        answer = pattern.sub('[REDACTED]', answer)
    if source_count is not None:
        # Drop citations like [7] that point to a passage the model was never given.
        answer = re.sub(r'\[(\d+)\]', lambda m: m.group(0) if 1 <= int(m.group(1)) <= source_count else '', answer)
    return answer or 'I could not produce an answer from the authorized documents.'
