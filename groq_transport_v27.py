"""Groq transport compatibility patch for HissAZone V27.

Defaults to GPT-OSS 120B, aligns request headers with the successful V29
connectivity diagnostic, and reports sanitized API error details.
"""
from __future__ import annotations
import json
import logging
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ENDPOINT = 'https://api.groq.com/openai/v1/chat/completions'
DEFAULT_MODEL = 'openai/gpt-oss-120b'
MODEL_PATTERN = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,100}$')
LOG = logging.getLogger('channel_reviewer.groq')
_cooldown_until = 0.0

class GroqTransportError(RuntimeError):
    """Sanitized error safe for ordinary logs."""


def cooldown_remaining() -> float:
    """Respect provider-provided Retry-After; no key switching on 429."""
    return max(0.0, _cooldown_until - time.monotonic())


def _model() -> str:
    return os.getenv('GROQ_MODEL', DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _safe_api_text(value: object, limit: int = 260) -> str:
    text = str(value or '')
    text = re.sub(r'(?i)bearer\s+\S+', 'Bearer [REDACTED]', text)
    text = re.sub(r'gsk_[A-Za-z0-9_-]+', '[REDACTED_KEY]', text)
    text = re.sub(r'sk-[A-Za-z0-9_-]+', '[REDACTED_KEY]', text)
    text = re.sub(r'[\r\n\t]+', ' ', text)
    return text[:limit]


def check_ready(_ignored_endpoint: str = '') -> None:
    if not os.getenv('GROQ_API_KEY', '').strip():
        raise GroqTransportError('Missing GROQ_API_KEY in .env (Gemini/Ollama disabled)')
    model = _model()
    if not MODEL_PATTERN.fullmatch(model) or '..' in model:
        raise GroqTransportError('Invalid GROQ_MODEL setting')


def build_request(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise GroqTransportError('AI payload is not an object')
    prompt = payload.get('prompt', '')
    system = payload.get('system', '')
    if not isinstance(prompt, str) or not prompt.strip():
        raise GroqTransportError('Missing AI prompt')
    if not isinstance(system, str):
        raise GroqTransportError('Invalid AI system instruction')
    options = payload.get('options') if isinstance(payload.get('options'), dict) else {}
    try:
        temperature = max(0.01, min(1.0, float(options.get('temperature', 0.2))))
        output_tokens = max(128, min(4096, int(options.get('num_predict', 1250))))
    except (ValueError, TypeError, OverflowError) as exc:
        raise GroqTransportError('Invalid AI generation options') from exc
    model = _model()
    messages = []
    if system.strip():
        messages.append({'role': 'system', 'content': system})
    messages.append({'role': 'user', 'content': prompt})
    body = {
        'model': model,
        'messages': messages,
        'stream': False,
        'temperature': temperature,
        'max_completion_tokens': output_tokens,
    }
    if isinstance(payload.get('format'), dict) and payload['format'].get('type') == 'object':
        # JSON-object mode guarantees JSON but does not enforce a schema. Carry
        # the complete common schema in the prompt for every configured model.
        messages[-1]['content'] += ('\n\nOutput JSON schema (all required fields must be present):\n' +
                                   json.dumps(payload['format'], ensure_ascii=False, separators=(',', ':')))
        body['response_format'] = {'type': 'json_object'}
        # JSON mode with GPT-OSS requires reasoning_format hidden/parsed if
        # reasoning is exposed; we instead request no separate reasoning field.
    if model in ('openai/gpt-oss-120b', 'openai/gpt-oss-20b'):
        body['reasoning_effort'] = os.getenv('GROQ_REASONING_EFFORT', 'low').strip().lower()
        body['include_reasoning'] = False
    elif model == 'qwen/qwen3.8-27b':
        body['reasoning_effort'] = 'none'
        body['reasoning_format'] = 'hidden'
    return body


def _response_text(data: dict) -> tuple[str, int, int, str]:
    try:
        choice = data['choices'][0]
        message = choice['message']
        content = message['content']
        if not isinstance(content, str) or not content.strip():
            raise ValueError('empty content')
        usage = data.get('usage', {})
        prompt_tokens = usage.get('prompt_tokens', 0) if isinstance(usage, dict) else 0
        completion_tokens = usage.get('completion_tokens', 0) if isinstance(usage, dict) else 0
        return (content.strip(), int(prompt_tokens or 0), int(completion_tokens or 0),
                str(choice.get('finish_reason', 'stop')))
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise GroqTransportError('Groq returned an empty or invalid completion') from exc


def _http_error(exc: HTTPError) -> GroqTransportError:
    detail = ''
    code = ''
    try:
        raw = exc.read(64 * 1024).decode('utf-8', 'replace')
        data = json.loads(raw)
        err = data.get('error', data) if isinstance(data, dict) else {}
        if isinstance(err, dict):
            code = _safe_api_text(err.get('code'), 100)
            detail = _safe_api_text(err.get('message'), 260)
    except Exception:
        pass
    if exc.code == 429:
        global _cooldown_until
        retry_sec = int(os.getenv('GROQ_QUOTA_RETRY_SECONDS', '300'))
        try:
            header = exc.headers.get('Retry-After') if exc.headers else None
            retry_sec = max(retry_sec, int(float(header))) if header else retry_sec
        except (ValueError, TypeError, OverflowError):
            pass
        _cooldown_until = time.monotonic() + max(15, min(86400, retry_sec))
        return GroqTransportError('Groq HTTP 429 (rate or token quota reached)')
    if exc.code in (401, 403):
        suffix = f' [{code}]' if code else ''
        if detail:
            return GroqTransportError(f'Groq HTTP {exc.code}{suffix}: {detail}')
        return GroqTransportError(f'Groq HTTP {exc.code}{suffix}; check model permissions and API key')
    if exc.code == 404:
        return GroqTransportError('Groq HTTP 404 (model unavailable; check GROQ_MODEL)')
    suffix = f' [{code}]' if code else ''
    return GroqTransportError(f'Groq HTTP {exc.code}{suffix}' + (f': {detail}' if detail else ''))


def make_request(_ignored_endpoint: str, payload: dict, timeout: int = 40) -> dict:
    """Return the Ollama-shaped object expected by the existing V25/V26 code."""
    global _cooldown_until
    check_ready()
    if time.monotonic() < _cooldown_until:
        raise GroqTransportError('Groq HTTP 429 (cooldown active)')
    try:
        timeout = max(3, min(180, int(timeout)))
    except (TypeError, ValueError, OverflowError) as exc:
        raise GroqTransportError('Invalid GROQ_TIMEOUT') from exc
    body = build_request(payload)
    key = os.environ['GROQ_API_KEY'].strip()
    req = Request(
        ENDPOINT,
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={
            'Authorization': 'Bearer ' + key,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            # V29's successful request included an explicit User-Agent.
            'User-Agent': 'HissAZone-Groq-Transport/30',
        },
        method='POST',
    )
    began = time.monotonic()
    try:
        with urlopen(req, timeout=timeout) as resp:
            result = json.load(resp)
    except HTTPError as exc:
        raise _http_error(exc) from None
    except (URLError, OSError, TimeoutError):
        raise GroqTransportError('Groq network timeout or connection failure') from None
    except (ValueError, UnicodeError, TypeError):
        raise GroqTransportError('Groq response is not valid JSON') from None
    if not isinstance(result, dict):
        raise GroqTransportError('Groq response is not a JSON object')
    response, prompt_count, completion_count, reason = _response_text(result)
    LOG.info('Groq completed: model=%s duration=%.2fs prompt_tokens=%s completion_tokens=%s',
             body['model'], time.monotonic() - began, prompt_count, completion_count)
    return {'response': response, 'prompt_count': prompt_count,
            'eval_count': completion_count, 'done_reason': reason}
