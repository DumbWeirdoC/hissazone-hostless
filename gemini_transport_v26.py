"""Gemini REST adapter for the V25 AI request protocol.

All AI requests go directly to Google's HTTPS API; no Ollama, no local LLM.
Handles json schemas and Ollama-style response envelopes for existing modules.
"""
from __future__ import annotations
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LOG = logging.getLogger('channel_reviewer.gemini')
BASE = 'https://generativelanguage.googleapis.com/v1beta/models/'
MODEL_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._-]{0,100}$')
_cooldown_until = 0.0  # no further HTTP requests during a rate-limit hold


class GeminiTransportError(RuntimeError):
    def __init__(self, message, *, retry_at=None):
        super().__init__(message)
        self.retry_at = retry_at


class GeminiOutputError(GeminiTransportError):
    """A completed but unusable model answer; don't run it through another AI."""


def pacific_day(now=None):
    return datetime.fromtimestamp(time.time() if now is None else now,
                                  ZoneInfo('America/Los_Angeles')).date().isoformat()


def next_daily_reset(now=None):
    local = datetime.fromtimestamp(time.time() if now is None else now,
                                   ZoneInfo('America/Los_Angeles'))
    return (local + timedelta(days=1)).replace(hour=0, minute=0, second=0,
                                                microsecond=0).timestamp()


def _rate_limit_retry(exc):
    now = time.time()
    delay = max(15, int(os.getenv('GEMINI_QUOTA_RETRY_SECONDS', '60')))
    daily = False
    try:
        raw = json.loads(exc.read(65536))
        error = raw.get('error', {})
        detail = json.dumps(error, ensure_ascii=False).lower()
        daily = any(x in detail for x in ('perday', 'per_day', 'per day', 'daily quota', 'quota_exceeded'))
        for item in error.get('details', []):
            retry = str(item.get('retryDelay', ''))
            if re.fullmatch(r'\d+(?:\.\d+)?s', retry):
                delay = max(delay, float(retry[:-1]))
    except (ValueError, TypeError, AttributeError, OSError):
        pass
    try:
        delay = max(delay, float(exc.headers.get('Retry-After', 0)))
    except (ValueError, TypeError, AttributeError):
        pass
    return max(now + delay, next_daily_reset(now)) if daily else now + delay


def check_ready(_ignored_endpoint: str = '') -> None:
    if not os.getenv('GEMINI_API_KEY', '').strip():
        raise GeminiTransportError('Missing GEMINI_API_KEY in .env; Ollama is disabled in V26')
    model = os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite').strip()
    if not MODEL_RE.fullmatch(model):
        raise GeminiTransportError('Invalid GEMINI_MODEL name')


def _schema_clean(data):
    """Drop Ollama JSON-schema keywords unsupported by GenerateContent."""
    if isinstance(data, list):
        return [_schema_clean(v) for v in data]
    if not isinstance(data, dict):
        return data
    allowed = {'type','properties','required','items','enum','description',
               'format','nullable','additionalProperties'}
    result = {}
    for k, v in data.items():
        if k not in allowed:
            continue
        if k == 'properties' and isinstance(v, dict):
            result[k] = {name: _schema_clean(child) for name, child in v.items()}
        else:
            result[k] = _schema_clean(v)
    return result


def build_request(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise GeminiTransportError('AI request is not a dictionary')
    system, prompt = payload.get('system', ''), payload.get('prompt', '')
    if not isinstance(prompt, str) or not prompt.strip():
        raise GeminiTransportError('Empty Gemini prompt')
    if not isinstance(system, str):
        raise GeminiTransportError('Invalid Gemini system instruction')
    options = payload.get('options') if isinstance(payload.get('options'), dict) else {}
    cfg = {'temperature': max(0.0, min(1.0, float(options.get('temperature', 0.15))))}
    # Respect existing task-specific budgets, without accepting arbitrary huge values.
    cfg['maxOutputTokens'] = max(200, min(4096, int(options.get('num_predict', 1300))))
    # On the Flash-Lite family MINIMAL reasoning keeps latency low.
    level = os.getenv('GEMINI_THINKING_LEVEL', 'low').strip().lower()
    model = os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite').strip()
    if model.startswith('gemini-3') and level in ('minimal', 'low', 'medium', 'high'):
        cfg['thinkingConfig'] = {'thinkingLevel': level.upper()}
    schema = payload.get('format')
    if isinstance(schema, dict) and schema.get('type') == 'object':
        cfg['responseMimeType'] = 'application/json'
        cfg['responseSchema'] = _schema_clean(schema)
    result = {
        'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
        'generationConfig': cfg,
    }
    if system.strip():
        result['systemInstruction'] = {'parts': [{'text': system}]}
    return result


def _extract_text(result: dict) -> str:
    texts = []
    try:
        candidate = result['candidates'][0]
        parts = candidate.get('content', {}).get('parts', [])
        texts = [part['text'] for part in parts if isinstance(part, dict)
                 and isinstance(part.get('text'), str) and not part.get('thought', False)]
        if texts and candidate.get('finishReason', 'STOP') == 'STOP':
            return '\n'.join(texts).strip()
        reason = candidate.get('finishReason', 'NO_TEXT')
    except (LookupError, TypeError, AttributeError):
        reason = 'NO_CANDIDATES'
    err = GeminiOutputError('Gemini returned no usable text (' + str(reason)[:35] + ')')
    # Useful when the model hit MAX_TOKENS: still rejected, but the comparison
    # preview can show its actual partial output instead of losing it.
    err.raw_response = '\n'.join(texts).strip()
    raise err


def make_request(_endpoint: str, payload: dict, timeout: int = 45) -> dict:
    """Return legacy {'response': str, 'eval_count': int} for V25 modules.

    _endpoint and payload['model'] are deliberately ignored: the API hostname is
    fixed and the model is read ONLY from GEMINI_MODEL to avoid a local fallback.
    """
    global _cooldown_until
    check_ready()
    if time.monotonic() < _cooldown_until:
        raise GeminiTransportError('Gemini HTTP 429 RESOURCE_EXHAUSTED (cooldown active)')
    key = os.environ['GEMINI_API_KEY'].strip()
    model = os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite').strip()
    timeout = max(3, min(180, int(timeout)))
    body = build_request(payload)
    req = Request(BASE + model + ':generateContent',
                  data=json.dumps(body, ensure_ascii=False).encode('utf8'),
                  headers={'Content-Type': 'application/json', 'x-goog-api-key': key},
                  method='POST')
    began = time.monotonic()
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = json.load(resp)
    except HTTPError as exc:
        # Do not include response text, URLs, request headers or API key in errors.
        if exc.code == 429:
            retry_at = _rate_limit_retry(exc)
            _cooldown_until = time.monotonic() + max(0, retry_at - time.time())
            raise GeminiTransportError('Gemini HTTP 429 RESOURCE_EXHAUSTED (quota or rate limit)', retry_at=retry_at) from None
        if exc.code in (401, 403):
            raise GeminiTransportError('Gemini authentication/access denied (HTTP %s)' % exc.code) from exc
        if exc.code == 404:
            raise GeminiTransportError('Gemini model unavailable (HTTP 404); check GEMINI_MODEL') from exc
        raise GeminiTransportError('Gemini HTTP %s' % exc.code) from exc
    except (URLError, OSError, TimeoutError) as exc:
        raise GeminiTransportError('Gemini network timeout/connection error') from exc
    except (ValueError, UnicodeError, TypeError) as exc:
        raise GeminiTransportError('Invalid Gemini response JSON') from exc
    if not isinstance(raw, dict):
        raise GeminiTransportError('Gemini returned non-object response')
    result_text = _extract_text(raw)
    usage = raw.get('usageMetadata', {})
    tokens = usage.get('candidatesTokenCount', 0) if isinstance(usage, dict) else 0
    LOG.info('Gemini task completed: model=%s elapsed=%.2fs output_tokens=%s',
             model, time.monotonic() - began, tokens)
    return {'response': result_text, 'eval_count': tokens,
            'prompt_count': usage.get('promptTokenCount', 0) if isinstance(usage, dict) else 0,
            'done_reason': 'stop'}
