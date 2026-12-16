"""Telegram reader -> optional AI -> media preview -> human-approved publisher.

Requires Telethon 1.x. Only handles content you have permission to republish;
protected messages are never downloaded, copied or forwarded.
"""
import asyncio
import html
from html import escape as html_escape
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from telethon import Button, TelegramClient, events, utils
from telethon.sessions import StringSession
from telethon.errors import MessageNotModifiedError

from ai_rewriter import AIRewriterError, AIServiceError
from editorial_v332 import route_news, render_news
from gemini_transport_v26 import pacific_day
from review_tools_v338 import original_preview, original_parts, status_text
from safe_ai_fallback_v322 import make_review_fallback  # V322 SAFE_AI_FALLBACK
from rejected_ai_preview_v323 import format_rejected_preview  # V326 CLEAN_DUAL_PREVIEWS
from review_presentation_v326 import clean_post_preview, ai_review_text
from review_edit_v339 import (PROMPT_FIELDS, full_variant_html, edit_prompt_text,
                             prompt_variant, render_review_edit, replace_command)
from source_credit_policy import unattributed_credit
from telegram_server_copy import stage_batch, staged_batches, copy_batch, edit_copied_caption
from formatter import (clean_source_text, delivery_parts, format_post, html_to_text,
                       utf16_length)
from formatter import load_rules
from news_outlet_registry import bilingual_credit

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
log = logging.getLogger('channel_reviewer')
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')


def required(key):
    value = os.getenv(key, '').strip()
    if not value:
        raise ValueError(f'Missing {key} in .env')
    return value


def parse_peer(raw):
    raw = raw.strip()
    return int(raw) if raw.lstrip('-').isdigit() else raw


def media_kind(message):
    """Media types that can be downloaded and uploaded as ordinary files."""
    if getattr(message, 'photo', None):
        return 'photo'
    if getattr(message, 'video', None):
        return 'video'
    if getattr(message, 'document', None):
        return 'document'
    return None


def media_extension(message, kind):
    if kind == 'photo':
        return '.jpg'
    source_ext = getattr(getattr(message, 'file', None), 'ext', '') or ''
    if re.fullmatch(r'\.[a-zA-Z0-9]{1,8}', source_ext):
        return source_ext.lower()
    return '.mp4' if kind == 'video' else '.bin'


def media_batches(items):
    """Group contiguous photos/videos into Telegram albums (up to ten each)."""
    batches = []
    current = []
    for item in items:
        if item['kind'] in ('photo', 'video'):
            if len(current) >= 10:
                batches.append(current)
                current = []
            current.append(item)
        else:
            if current:
                batches.append(current)
                current = []
            batches.append([item])
    if current:
        batches.append(current)
    return batches


def media_only_post(source, rules, channel_username=None, original_text=None):
    """For media without text, keep only the channel signature as caption.

    Do not add a placeholder, source attribution, or any explanatory text.
    """
    link = html.escape(rules['footer_link_url'], quote=True)
    label = html.escape(rules.get('footer_link_label', '@HissaZone'))
    signature_prefix = html.escape(rules.get('footer_prefix', ''))
    return f'{signature_prefix}<a href="{link}">{label}</a>'


# V325 MEDIA_ONLY_SIGNATURE

# Hosted, persistent PostgreSQL store
from pg_store import Store, DatabaseUnavailableError


def media_items(post):
    return json.loads(post['media_json'] or '[]')


def checked_media_paths(batch):
    paths = []
    root = (BASE_DIR / 'media').resolve()
    for entry in batch:
        target = (BASE_DIR / entry['path']).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise FileNotFoundError(f'Missing media file: {entry["path"]}')
        paths.append(str(target))
    return paths


def buttons(post_id, variant='original'):
    """Each preview owns its buttons and keeps its own choice."""
    suffix = '_ai' if variant == 'ai' else ''
    return [[Button.inline('✅ Publish', f'publish{suffix}:{post_id}'.encode()),
             Button.inline('✏️ Edit', f'edit{suffix}:{post_id}'.encode())],
            [Button.inline('❌ Reject', f'reject{suffix}:{post_id}'.encode()),
             Button.inline('📄 نمایش اصل', f'original{suffix}:{post_id}'.encode())]]




def preview_text(post):
    """Only the real news payload; never prepend review-only markers."""
    body = post['body'] if post['body_format'] == 'html' else html_escape(post['body'])
    body = clean_post_preview(body)
    if utf16_length(html_to_text(body)) > 3800:
        return html_escape(html_to_text(body)[:2700]) + '\n\n[پیش‌نمایش کوتاه‌شده است]'
    return body


# ALBUM_CAPTION_V13: Keep approved text under the first media item of an album.
# Telegram caps media captions at 1024 characters after entity parsing.
# We use 1000 UTF-16 units as a conservative margin.
CAPTION_SAFE_LIMIT = 1000


class AlbumCaptionTooLong(ValueError):
    """Refuse split text posts for albums; ask approver to shorten first."""


def publish_steps(post):
    """Return resumable publishing steps, preserving media albums and their caption.

    For server-side copied albums: first copyMessages, then editMessageCaption
    on the first new message. The latter is a durable separate step; a failed
    caption edit can be retried without re-sending the entire album.
    A single media item and text-only posts follow their original behavior.
    """
    parts = delivery_parts(post['body'], post['body_format'])
    batches = media_batches(media_items(post))
    steps = []
    caption = None
    caption_mode = None
    is_album = bool(batches and len(batches[0]) > 1)
    if is_album:
        if parts:
            # Long captions cannot fit under a Telegram album. Never silently
            # post an extra message when the approver asked for a caption.
            if len(parts) != 1 or utf16_length(
                html_to_text(parts[0][0]) if parts[0][1] == 'html' else parts[0][0]
            ) > CAPTION_SAFE_LIMIT:
                raise AlbumCaptionTooLong(
                    'متن خبر برای کپشن آلبوم طولانی است. آن را با Edit کوتاه کن '
                    '(حداکثر ۱۰۰۰ کاراکتر) و دوباره Publish را بزن.'
                )
            caption, caption_mode = parts[0]
    elif batches and len(parts) == 1 and utf16_length(
        html_to_text(parts[0][0]) if parts[0][1] == 'html' else parts[0][0]
    ) <= CAPTION_SAFE_LIMIT:
        caption, caption_mode = parts[0]

    for idx, batch in enumerate(batches):
        relay = [bool(x.get('relay_id')) for x in batch]
        if any(relay) and not all(relay):
            raise ValueError('Mixed legacy and relay media in one Telegram album')
        relay_all = all(relay)
        if idx == 0 and len(batch) > 1 and relay_all and caption:
            # copyMessages has no parameter to supply a new caption. It copies
            # the album as one group; a subsequent API caption edit adds text
            # under the same group without uploading any media bytes.
            steps.append(('relay', batch, '', None))
            steps.append(('album_caption', caption, caption_mode, None))
        else:
            steps.append(('relay' if relay_all else 'media', batch,
                          (caption or '') if idx == 0 else '',
                          caption_mode if idx == 0 else None))
    if caption is None:
        for text, mode in parts:
            steps.append(('text', text, mode, None))
    return steps


async def send_batch(client, destination, batch, *, caption='', parse_mode=None):
    paths = checked_media_paths(batch)
    if len(paths) == 1:
        return await client.send_file(destination, paths[0], caption=caption or '',
                                      parse_mode=parse_mode)
    captions = [caption or ''] + [''] * (len(paths)-1)
    return await client.send_file(destination, paths, caption=captions, parse_mode=parse_mode)


def _utc_date(value):
    """Convert Telegram message dates to timezone-aware UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def poll_source(reader, store, sid, entity, queue_group, *, settle_seconds=3, now=None):
    """Fallback for channels whose live NewMessage updates are not delivered.

    Uses an independent, persisted polling cursor so real-time events cannot
    accidentally advance past an unobserved post. Short delay helps group albums.
    """
    cursor = store.poll_marker(sid)
    if cursor is None:
        raise RuntimeError(f'Uninitialized poll marker for {sid}')
    cutoff = (now or datetime.now(timezone.utc)).timestamp() - settle_seconds
    group = []
    group_id = None
    processed = 0

    async def flush():
        nonlocal group, group_id, processed
        if not group:
            return
        await queue_group(sid, group)
        store.mark_polled(sid, max(m.id for m in group))
        processed += len(group)
        group = []
        group_id = None

    async for message in reader.iter_messages(entity, min_id=cursor, reverse=True):
        posted = _utc_date(getattr(message, 'date', None))
        if posted is not None and posted.timestamp() > cutoff:
            # Do not advance beyond this message: it may belong to an album
            # whose remaining attachments have not reached Telegram yet.
            if group and group_id is not None and getattr(message, 'grouped_id', None) == group_id:
                # The earlier items are in the same not-yet-complete album;
                # leave the entire album for the next poll.
                group = []
                group_id = None
            break
        gid = getattr(message, 'grouped_id', None)
        if group and (not gid or gid != group_id):
            await flush()
        group.append(message)
        group_id = gid
        if not gid:
            await flush()
    await flush()
    return processed


def is_before_startup(messages, floor):
    """Suppress delayed Telethon events for already-existing messages/albums."""
    return floor is not None and any(m.id <= floor for m in messages)


async def initialize_source_cursors(reader, store, sources, queue_group, *, mode='new_only'):
    """Choose which channel history, if any, is eligible after this launch.

    new_only: snapshot the latest message ID once per source and synchronize
    both the history checkpoint and independent poll marker. Return ID floors
    used by live events to reject delayed updates from the old session.

    catch_up: preserve the previous incremental backfill behavior.
    """
    floors = {}
    for sid, (entity, title, _) in sources.items():
        if mode == 'new_only':
            latest = await reader.get_messages(entity, limit=1)
            newest_id = latest[0].id if latest else 0
            floors[sid] = store.reset_to_current(sid, newest_id)
            log.info('New-only startup: %s begins AFTER message %s (older posts skipped)',
                     title, floors[sid])
            continue

        previous = store.checkpoint(sid)
        if previous is None:
            latest = await reader.get_messages(entity, limit=1)
            store.advance(sid, latest[0].id if latest else 0)
            log.info('Initialized %s: watching new messages', title)
        else:
            album = []
            album_gid = None
            async for msg in reader.iter_messages(entity, min_id=previous, reverse=True):
                gid = getattr(msg, 'grouped_id', None)
                if album and gid != album_gid:
                    await queue_group(sid, album)
                    album = []
                    album_gid = None
                if gid:
                    album.append(msg)
                    album_gid = gid
                else:
                    await queue_group(sid, [msg])
            if album:
                await queue_group(sid, album)
        if store.poll_marker(sid) is None:
            store.mark_polled(sid, store.checkpoint(sid) or 0)
    return floors


async def main():
    log.info('HISSAZONE V33.2 GEMINI_FIRST booting')
    api_id = int(required('API_ID'))
    api_hash = required('API_HASH')
    bot_token = required('BOT_TOKEN')
    refs = [parse_peer(s) for s in required('SOURCE_CHANNELS').split(',') if s.strip()]
    review_id = int(required('REVIEW_CHAT_ID'))
    target_ref = parse_peer(required('TARGET_CHANNEL'))
    approvers = {int(s.strip()) for s in required('APPROVER_IDS').split(',') if s.strip()}
    if not approvers:
        raise ValueError('APPROVER_IDS cannot be empty')
    retry_sec = max(1, float(os.getenv('AI_RETRY_SECONDS', '5')))
    max_ai_attempts = max(1, min(5, int(os.getenv('AI_MAX_ATTEMPTS', '2'))))
    poll_sec = max(0.5, float(os.getenv('WORKER_POLL_SECONDS', '1')))
    channel_poll_sec = max(5.0, float(os.getenv('CHANNEL_POLL_SECONDS', '10')))
    album_settle_sec = max(0.0, float(os.getenv('ALBUM_SETTLE_SECONDS', '3')))
    max_media_bytes = max(1, int(os.getenv('MAX_MEDIA_MB', '200'))) * 1024 * 1024
    media_transfer = os.getenv('MEDIA_TRANSFER_MODE', 'telegram_copy').strip().lower()
    if media_transfer != 'telegram_copy':
        raise ValueError('Hostless free deployment requires MEDIA_TRANSFER_MODE=telegram_copy')
    # Explicit STARTUP_MODE supersedes the legacy BACKFILL_ON_RESTART setting.
    # Safe default is new_only even for old .env files with BACKFILL_ON_RESTART=true.
    startup_mode = os.getenv('STARTUP_MODE', 'new_only').strip().lower()
    if startup_mode not in {'new_only', 'catch_up'}:
        raise ValueError('STARTUP_MODE must be new_only or catch_up')
    skip_existing = os.getenv('STARTUP_SKIP_QUEUED', 'true').strip().lower() in {'1','true','yes','on'}
    rules = load_rules(BASE_DIR / 'rules.json')
    # Database can be temporarily unavailable during a Hostless deployment.
    # Wait BEFORE creating Telegram sessions so database restarts do not
    # trigger repeated Telegram logins or invalidation of StringSession.
    while True:
        try:
            store = Store()
            break
        except DatabaseUnavailableError as exc:
            log.warning('PostgreSQL unavailable at startup; trying again in 15s: %s', exc)
            await asyncio.sleep(15)
    log.info('HISSAZONE V33.2 GEMINI_FIRST ready; PostgreSQL connected')
    # Hostless has ephemeral local files. Keep sessions in protected env variables.
    reader = TelegramClient(StringSession(required('READER_SESSION')), api_id, api_hash)
    bot = TelegramClient(StringSession(os.getenv('PUBLISHER_SESSION', '')), api_id, api_hash)
    group_lock = asyncio.Lock()
    decision_lock = asyncio.Lock()
    review_lock = asyncio.Lock()
    startup_ready = asyncio.Event()
    startup_floors = {}
    try:
        await reader.start()
        await bot.start(bot_token=bot_token)
        bot_me = await bot.get_me()
        await reader.get_dialogs()
        review_peer = await bot.get_input_entity(review_id)
        # Only needed when copying existing Telegram media without downloading.
        # The reader (personal) account must also be a member of this group.
        review_reader_peer = None
        if media_transfer == 'telegram_copy':
            try:
                review_reader_peer = await reader.get_input_entity(review_id)
            except Exception as exc:
                raise RuntimeError(
                    'For MEDIA_TRANSFER_MODE=telegram_copy, add your reader Telegram '
                    'account to the private approval group and restart the bot.'
                ) from exc
        target_peer = await bot.get_input_entity(target_ref)
        source_map = {}
        for ref in refs:
            entity = await reader.get_entity(ref)
            sid = utils.get_peer_id(entity)
            if getattr(entity, 'noforwards', False):
                log.warning('Skipping protected channel %s', getattr(entity, 'title', ref))
                continue
            source_map[sid] = (entity, getattr(entity, 'title', str(ref)),
                               getattr(entity, 'username', None))
            log.info('Watching %s (%s)', source_map[sid][1], sid)
        if not source_map:
            raise ValueError('No eligible sources configured')

        async def queue_group(source_id, messages):
            """A text post or all messages of an album become exactly one draft."""
            if source_id not in source_map or not messages:
                return
            ordered = sorted(messages, key=lambda m: m.id)
            newest_id = max(m.id for m in ordered)
            async with group_lock:
                if is_before_startup(ordered, startup_floors.get(source_id)):
                    return
                if any(getattr(m, 'noforwards', False) for m in ordered):
                    log.warning('Skipping protected source post %s:%s', source_id, newest_id)
                    store.advance(source_id, newest_id)
                    return
                texts = []
                for msg in ordered:
                    s = (msg.raw_text or '').strip()
                    if s and s not in texts:
                        texts.append(s)
                raw = '\n\n'.join(texts)
                ids = [m.id for m in ordered if media_kind(m)]
                if not ids and not clean_source_text(raw, rules):
                    store.advance(source_id, newest_id)
                    return
                _, name, username = source_map[source_id]
                anchor = ordered[0].id
                url = f'https://t.me/{username}/{anchor}' if username else ''
                added = store.enqueue(source_id, anchor, name, url, raw,
                                      state='await_media' if ids else 'await_ai', media_ids=ids)
                store.advance(source_id, newest_id)
                if added:
                    log.info('Stored %s:%s (%s attachments)', source_id, anchor, len(ids))

        async def prepare_media(post):
            """Stage media inside Telegram (default), or use legacy disk mode.

            Telegram mode: reader copies references to the approval group without
            downloading file bytes; bot later copies from review group to target.
            """
            sid, pid = post['source_id'], post['id']
            if sid not in source_map:
                raise RuntimeError('Source removed from config; add it back to recover this draft')
            entity = source_map[sid][0]
            ids = json.loads(post['media_ids_json'] or '[]')
            if not ids:
                raise ValueError('Draft awaiting media without media IDs')
            messages = await reader.get_messages(entity, ids=ids)
            if not isinstance(messages, list):
                messages = [messages]
            if len(messages) != len(ids) or any(m is None for m in messages):
                raise RuntimeError('Some source messages are unavailable')
            for msg in messages:
                if getattr(msg, 'noforwards', False) or getattr(entity, 'noforwards', False):
                    raise PermissionError('Source content is protected; no copying')
                if not media_kind(msg):
                    raise RuntimeError('Media no longer available at source')

            if media_transfer == 'telegram_copy':
                # Defer the actual Telegram-to-Telegram media copy until the
                # rewrite and proofreading succeed. This avoids orphaned
                # videos in the review group when the AI needs retries.
                out = [{'kind': media_kind(m), 'source_message_id': m.id}
                       for m in messages]
            else:
                # Backward-compatible fallback, only if explicitly requested.
                folder = BASE_DIR / 'media' / str(pid)
                folder.mkdir(parents=True, exist_ok=True)
                out = []
                for idx, msg in enumerate(messages):
                    kind = media_kind(msg)
                    size = getattr(getattr(msg, 'file', None), 'size', 0) or 0
                    if size > max_media_bytes:
                        raise ValueError('Attachment exceeds MAX_MEDIA_MB')
                    path = folder / f'{idx:02d}{media_extension(msg, kind)}'
                    if not path.is_file() or path.stat().st_size == 0:
                        downloaded = await reader.download_media(msg, file=str(path))
                        if not downloaded or not Path(downloaded).is_file():
                            raise RuntimeError('Telegram media download failed')
                        path = Path(downloaded)
                    out.append({'path': str(path.relative_to(BASE_DIR)).replace('\\', '/'),
                                'kind': kind})
            cleaned = clean_source_text(post['body'], rules)
            if cleaned and re.sub(r'^\s*#فوری\s*$', '', cleaned).strip():
                store.change(pid, media_json=json.dumps(out, ensure_ascii=False), state='await_ai')
            else:
                store.change(pid, media_json=json.dumps(out, ensure_ascii=False),
                             body=media_only_post(post['source_name'], rules,
                                                  source_map[sid][2], post['body']),
                             body_format='html', state='queued')

        async def prepare_ai(post):
            cleaned = clean_source_text(post['body'], rules)
            result, provider = await route_news(store, cleaned,
                channel_name=post['source_name'],
                channel_username=source_map[post['source_id']][2],
                original_source_text=post['body'],
            )
            credit = result['credit']
            formatted = render_news(result, rules)
            if not formatted:
                raise AIRewriterError('Empty formatted output')
            store.change(post['id'], body=formatted, body_format='html',
                         source_credit=credit, state='queued', next_retry_at=0)
            log.info('V33.8 processed draft #%s (provider=%s; source=%s)',
                     post['id'], provider, result['kind'])

        async def prepare_review_fallback(post, reason):
            # V322: never trust model output after a validation/network failure.
            cleaned = clean_source_text(post['body'], rules)
            title, body, credit, kind, emoji = make_review_fallback(
                cleaned, channel_name=post['source_name'],
                channel_username=source_map[post['source_id']][2],
                original_source_text=post['body'])
            credit = bilingual_credit(credit)
            formatted = format_post(title + '\n\n' + body, post['source_name'], rules,
                                    source_credit=credit, headline_emoji=emoji)
            if not formatted:
                raise ValueError('Local review fallback produced empty formatted text')
            candidate = getattr(reason, 'rejected_ai_output', None)
            # AI message itself is a NORMAL formatted channel post, without
            # review labels/reasons; those are sent as separate chat messages.
            candidate_preview = format_rejected_preview(
                candidate, reason, source=post['source_name'],
                rules=rules, credit=credit)
            ai_candidate_body = ''
            if isinstance(candidate, dict):
                ai_title, ai_body = candidate.get('headline'), candidate.get('body')
                if isinstance(ai_title, str) and ai_title.strip() and isinstance(ai_body, str) and ai_body.strip():
                    # Complete rejected response: manual approval is required.
                    # Incomplete previews require Edit before publication.
                    ai_candidate_body = candidate_preview
            store.change(post['id'], body=formatted, body_format='html',
                         source_credit=credit, ai_review_fallback=1,
                         ai_rejected_preview=candidate_preview, ai_rejected_sent=0,
                         ai_preview_id=None, ai_candidate_body=ai_candidate_body,
                         selected_variant='', state='queued', next_retry_at=0)
            log.warning('V322 draft #%s sent for HUMAN review from original (reason: %s)',
                        post['id'], str(reason)[:160])

        async def show_review(post_id):
            """Stage Telegram media without downloading; send approval text with buttons."""
            async with review_lock:
                post = store.get(post_id)
                if not post or post['state'] != 'queued':
                    return
                items = media_items(post)
                if media_transfer == 'telegram_copy' and any(
                        x.get('source_message_id') and not x.get('relay_id') for x in items):
                    sid = post['source_id']
                    if sid not in source_map:
                        raise RuntimeError('Source no longer configured; cannot stage media')
                    existing = {int(x['source_message_id']): x for x in items
                                if x.get('source_message_id') and x.get('relay_id')}
                    missing_ids = [x['source_message_id'] for x in items
                                   if x.get('source_message_id') and not x.get('relay_id')]
                    messages = await reader.get_messages(source_map[sid][0], ids=missing_ids)
                    if not isinstance(messages, list):
                        messages = [messages]
                    if len(messages) != len(missing_ids) or any(m is None for m in messages):
                        raise RuntimeError('Source media unavailable before staging')
                    if any(getattr(m, 'noforwards', False) for m in messages):
                        raise PermissionError('Protected media cannot be copied')
                    for src_batch in staged_batches(messages, media_kind):
                        staged = await stage_batch(reader, review_reader_peer, src_batch, media_kind)
                        existing.update({int(x['source_message_id']): x for x in staged})
                        updated = [existing[x['source_message_id']]
                                   if x.get('source_message_id') in existing else x
                                   for x in items]
                        store.change(post_id, media_json=json.dumps(updated, ensure_ascii=False))
                    post = store.get(post_id)
                    items = media_items(post)
                    log.info('Staged %s media item(s) for #%s without download/upload',
                             len(items), post_id)
                # Previous drafts with local media paths remain supported.
                batches = media_batches([x for x in items if not x.get('relay_id')])
                for ix in range(post['preview_media_next'], len(batches)):
                    await send_batch(bot, review_peer, batches[ix])
                    store.change(post_id, preview_media_next=ix+1)
                # V327: Send ONLY the two channel-ready drafts. Never send
                # AI/original labels, introductory messages, or rejection reasons.
                # Preview IDs are persisted for safe retry and independent buttons.
                post = store.get(post_id)
                ai_payload = ai_review_text(post, rules)
                if ai_payload and not post['ai_preview_id']:
                    ai_msg = await bot.send_message(
                        review_peer, ai_payload,
                        buttons=buttons(post_id, 'ai'), parse_mode='html',
                        link_preview=False)
                    store.change(post_id, ai_rejected_sent=1, ai_preview_id=ai_msg.id)
                    post = store.get(post_id)
                if not post['preview_id']:
                    msg = await bot.send_message(
                        review_peer, preview_text(post),
                        buttons=buttons(post_id), parse_mode='html',
                        link_preview=False)
                    store.change(post_id, preview_id=msg.id)
                store.change(post_id, state='pending', review_cleaned_v328=1)
                log.info('Sent draft #%s for approval (%s media batch(es))', post_id,
                         len(media_batches(items)))

        async def worker():
            db_error_last_log = 0.0
            while True:
                try:
                    for row in store.waiting('await_media'):
                        post = store.get(row['id'])
                        try:
                            await prepare_media(post)
                        except PermissionError as exc:
                            store.change(post['id'], state='needs_attention')
                            log.warning('Media not copied for #%s: %s', post['id'], exc)
                            await bot.send_message(review_peer, f'⚠️ رسانه پیش‌نویس #{post["id"]} محافظت‌شده است و قابل بازنشر نیست.')
                        except ValueError as exc:
                            store.change(post['id'], state='needs_attention')
                            log.warning('Media needs attention for #%s: %s', post['id'], exc)
                            await bot.send_message(review_peer, f'⚠️ رسانه پیش‌نویس #{post["id"]} نیاز به بررسی دارد: {exc}')
                        except Exception as exc:
                            store.change(post['id'], next_retry_at=time.time()+retry_sec)
                            log.warning('Media for #%s unavailable: %s (retry in ~%ss)',
                                        post['id'], exc, retry_sec)
                    for row in store.waiting('await_ai'):
                        post = store.get(row['id'])
                        # V322: Never re-send a previously attempted post to AI.
                        # Existing V32.1 blocked posts can be explicitly recovered.
                        if int(post['ai_attempts']) >= 1:
                            try:
                                await prepare_review_fallback(post, 'AI attempt already recorded')
                            except Exception:
                                store.change(post['id'], state='needs_attention', next_retry_at=0)
                                log.exception('V322 original fallback unavailable for #%s', post['id'])
                            continue
                        # Persist BEFORE the request; no second AI call on restart.
                        store.change(post['id'], ai_attempts=1)
                        try:
                            await prepare_ai(post)
                        except asyncio.CancelledError:
                            raise
                        except (AIRewriterError, AIServiceError) as exc:
                            try:
                                await prepare_review_fallback(post, exc)
                            except Exception:
                                store.change(post['id'], state='needs_attention', next_retry_at=0)
                                log.exception('V322 original fallback unavailable for #%s', post['id'])
                        except Exception as exc:
                            log.exception('V322 unexpected AI error for #%s; no retry', post['id'])
                            try:
                                await prepare_review_fallback(post, type(exc).__name__)
                            except Exception:
                                store.change(post['id'], state='needs_attention', next_retry_at=0)
                                log.exception('V322 original fallback unavailable for #%s', post['id'])
                    for row in store.waiting('queued'):
                        try:
                            await show_review(row['id'])
                        except Exception:
                            log.exception('Review delivery failed for #%s (retry in ~%ss)',
                                          row['id'], retry_sec)
                            store.change(row['id'], next_retry_at=time.time()+retry_sec)
                except asyncio.CancelledError:
                    raise
                except DatabaseUnavailableError as exc:
                    if time.monotonic() - db_error_last_log > 60 or db_error_last_log == 0:
                        log.warning('PostgreSQL unavailable; worker paused until reconnect: %s', exc)
                        db_error_last_log = time.monotonic()
                    await asyncio.sleep(max(10, poll_sec))
                    continue
                except Exception:
                    log.exception('Unexpected worker error')
                await asyncio.sleep(poll_sec)

        @reader.on(events.NewMessage(chats=[src[0] for src in source_map.values()]))
        async def on_source(event):
            await startup_ready.wait()
            # Album messages arrive individually here too: Album handler owns them.
            if getattr(event.message, 'grouped_id', None):
                return
            try:
                log.info('Live update received: %s:%s', event.chat_id, event.message.id)
                await queue_group(event.chat_id, [event.message])
            except Exception:
                log.exception('Could not enqueue source message')

        @reader.on(events.Album(chats=[src[0] for src in source_map.values()]))
        async def on_album(event):
            await startup_ready.wait()
            try:
                log.info('Live album received: %s (%s items)', event.chat_id, len(event.messages))
                await queue_group(event.chat_id, list(event.messages))
            except Exception:
                log.exception('Could not enqueue source album')

        async def source_poller():
            # Telegram sometimes does not push channel updates even while connected.
            # Periodically fetch new history without restarting the application.
            db_error_last_log = 0.0
            while True:
                for sid, (entity, title, _) in source_map.items():
                    try:
                        count = await poll_source(
                            reader, store, sid, entity, queue_group,
                            settle_seconds=album_settle_sec)
                        if count:
                            log.info('Polling detected %s new message(s) in %s', count, title)
                    except asyncio.CancelledError:
                        raise
                    except DatabaseUnavailableError as exc:
                        if time.monotonic() - db_error_last_log > 60 or db_error_last_log == 0:
                            log.warning('PostgreSQL unavailable; polling paused until reconnect: %s', exc)
                            db_error_last_log = time.monotonic()
                        break  # One outage should not log once per source channel.
                    except Exception:
                        log.exception('Polling failed for %s; will try again next cycle', title)
                await asyncio.sleep(max(10, channel_poll_sec) if store.db.closed else channel_poll_sec)

        async def mark_review_pair(post, status):
            """Disable both button sets, NEVER append status to news text."""
            for message_id, body in (
                (post['ai_preview_id'], ai_review_text(post, rules)),
                (post['preview_id'], preview_text(post)),
            ):
                if not message_id or not body:
                    continue
                try:
                    await bot.edit_message(review_peer, message_id,
                                           body, parse_mode='html', buttons=None,
                                           link_preview=False)
                except MessageNotModifiedError:
                    pass
                except Exception:
                    log.exception('Could not deactivate preview #%s', post['id'])
            # Outcome is a separate, non-publishable review message.
            try:
                await bot.send_message(
                    review_peer, f'خبر #{post["id"]}: {status}',
                    reply_to=post['preview_id'] or post['ai_preview_id'],
                    link_preview=False)
            except Exception:
                log.exception('Could not send review outcome #%s', post['id'])

        @bot.on(events.NewMessage(chats=review_id, pattern=r'^/status(?:@[A-Za-z0-9_]+)?\s*$'))
        async def on_status(event):
            if event.sender_id not in approvers:
                return
            command = event.raw_text.strip().split()[0]
            if '@' in command and command.split('@', 1)[1].lower() != (bot_me.username or '').lower():
                return
            day = pacific_day()
            try:
                text = status_text(store.review_status(day), day=day,
                    limit=int(os.getenv('GEMINI_DAILY_LIMIT', '500')), now=time.time(),
                    gemini_configured=bool(os.getenv('GEMINI_API_KEY', '').strip()),
                    groq_configured=bool(os.getenv('GROQ_API_KEY', '').strip()))
            except DatabaseUnavailableError:
                text = 'دیتابیس فعلاً در دسترس نیست؛ وضعیت صف قابل خواندن نیست.'
            await event.reply(text, parse_mode=None, link_preview=False)

        @bot.on(events.CallbackQuery)
        async def on_action(event):
            if event.chat_id != review_id or event.sender_id not in approvers:
                await event.answer('Not authorized', alert=True)
                return
            try:
                action, id_text = event.data.decode('ascii').split(':', 1)
                pid = int(id_text)
            except (UnicodeError, ValueError):
                await event.answer('Unknown action')
                return
            variant = 'ai' if action.endswith('_ai') else 'original'
            action = action[:-3] if variant == 'ai' else action
            if action not in ('publish', 'edit', 'reject', 'original'):
                await event.answer('Unknown action')
                return
            if action == 'original':
                async with decision_lock:
                    post = store.get(pid)
                    expected = (post.get('ai_preview_id') if variant == 'ai' else post.get('preview_id')) if post else None
                    text = original_preview(post, message_id=event.message_id) if expected == event.message_id else None
                if text is None:
                    await event.answer('This draft has already been handled', alert=True)
                    return
                await event.answer()
                for part in original_parts(text):
                    await bot.send_message(review_peer, part, parse_mode=None, link_preview=False)
                return
            async with decision_lock:
                post = store.get(pid)
                correct_preview = (post['ai_preview_id'] if variant == 'ai' else post['preview_id']) if post else None
                if not post or post['state'] != 'pending' or correct_preview != event.message_id:
                    await event.answer('This draft has already been handled', alert=True)
                    return
                if post.get('edit_sync_variant'):
                    # A prior edit reached storage before Telegram acknowledged
                    # the preview. Repair that exact preview, then ask for a new
                    # deliberate click; never publish in the recovery action.
                    dirty = post['edit_sync_variant']
                    sync_id = post.get('ai_preview_id') if dirty == 'ai' else post.get('preview_id')
                    candidate = dict(post)
                    candidate.update(body=full_variant_html(post, dirty, rules), body_format='html')
                    try:
                        try:
                            await bot.edit_message(review_peer, sync_id, preview_text(candidate),
                                buttons=buttons(pid, dirty), parse_mode='html', link_preview=False)
                        except MessageNotModifiedError:
                            pass
                        store.change(pid, edit_sync_variant='')
                    except Exception:
                        log.exception('Could not synchronize edited preview #%s', pid)
                        await event.answer('همگام‌سازی ویرایش کامل نشد؛ دوباره همین دکمه رو بزن.', alert=True)
                        return
                    await event.answer('پیش‌نمایش با متن ذخیره‌شده هماهنگ شد؛ برای ادامه دوباره دکمه رو بزن.', alert=True)
                    return
                if post.get('next_chunk', 0) and action in ('edit', 'reject'):
                    await event.answer('بخشی از خبر منتشر شده؛ ویرایش یا ردش ممکن نیست. انتشار همین نسخه رو تکمیل کن یا کانال رو دستی بررسی کن.', alert=True)
                    return
                if action == 'edit':
                    await event.answer()
                    try:
                        prompt = await bot.send_message(review_peer,
                            edit_prompt_text(pid, event.sender_id), reply_to=correct_preview,
                            buttons=Button.force_reply(single_use=True, selective=True),
                            parse_mode='html', link_preview=False)
                        id_field, user_field = PROMPT_FIELDS[variant]
                        store.change(pid, **{id_field: prompt.id, user_field: event.sender_id})
                    except Exception:
                        log.exception('Could not start edit prompt for draft #%s', pid)
                        await bot.send_message(review_peer,
                            'درخواست ویرایش ثبت نشد؛ دکمه Edit رو دوباره بزن یا مستقیم به پیش‌نمایش خبر پاسخ بده.',
                            parse_mode=None)
                    return
                if action == 'reject':
                    store.change(pid, state='rejected')
                    await event.answer('Rejected')
                    await mark_review_pair(post, '❌ REJECTED')
                    return
                if post['next_chunk'] and post['selected_variant'] not in ('', variant):
                    await event.answer('Publishing already started with the other version; finish that one first.', alert=True)
                    return
                selected = dict(post)
                if variant == 'ai':
                    if not post['ai_candidate_body']:
                        await event.answer('AI output is incomplete; edit THIS AI preview before publishing.', alert=True)
                        return
                    selected['body'] = clean_post_preview(post['ai_candidate_body'])
                    selected['body_format'] = 'html'
                selected['body'] = clean_post_preview(selected['body'])
                try:
                    steps = publish_steps(selected)
                except AlbumCaptionTooLong as exc:
                    await event.answer(str(exc), alert=True)
                    return
                store.change(pid, state='publishing', selected_variant=variant)
                await event.answer('Publishing...')
                try:
                    for index in range(post['next_chunk'], len(steps)):
                        kind, content, other, mode = steps[index]
                        if kind == 'media':
                            await send_batch(bot, target_peer, content,
                                             caption=other, parse_mode='html' if mode == 'html' else None)
                        elif kind == 'relay':
                            copied = await copy_batch(bot_token, review_id, target_ref, content,
                                                      caption=other, parse_mode='html' if mode == 'html' else None)
                            if len(content) > 1 and index == 0 and index + 1 < len(steps) and steps[index+1][0] == 'album_caption':
                                # Record the destination message ID together with the
                                # completed copy step. If caption editing fails, retry
                                # the edit ONLY; do not copy the album twice.
                                if not isinstance(copied, list) or not copied or not copied[0].get('message_id'):
                                    raise RuntimeError('Missing destination message ID after album copy')
                                store.change(pid, album_caption_target_id=int(copied[0]['message_id']),
                                             next_chunk=index+1)
                                continue
                        elif kind == 'album_caption':
                            target_caption_id = store.get(pid)['album_caption_target_id']
                            if not target_caption_id:
                                raise RuntimeError('Missing saved album caption target ID')
                            await edit_copied_caption(bot_token, target_ref, target_caption_id,
                                                      content, parse_mode='html' if other == 'html' else None)
                        else:
                            await bot.send_message(target_peer, content,
                                                   parse_mode='html' if other=='html' else None,
                                                   link_preview=False)
                        store.change(pid, next_chunk=index+1)
                except Exception:
                    store.change(pid, state='pending')
                    log.exception('Publishing draft #%s failed', pid)
                    await bot.send_message(review_peer,
                        f'⚠️ Publishing draft #{pid} failed. Check permissions and press Publish again. '
                        'Already confirmed parts will not be resent.', reply_to=correct_preview)
                    return
                store.change(pid, state='published', body=selected['body'],
                             body_format=selected['body_format'])
                log.info('Published draft #%s using %s (same attachments)', pid, variant)
                await mark_review_pair(post, '✅ PUBLISHED (' + ('AI' if variant == 'ai' else 'original') + ')')

        @bot.on(events.NewMessage(chats=review_id))
        async def on_edit_reply(event):
            if event.chat_id != review_id or event.sender_id not in approvers or not event.is_reply:
                return
            if not event.raw_text:
                return
            if event.raw_text.startswith('/'):
                try:
                    if replace_command(event.raw_text, bot_me.username or '') is None:
                        return
                except ValueError as exc:
                    await event.reply(str(exc))
                    return
            replied = await event.get_reply_message()
            if not replied or replied.sender_id != bot_me.id:
                return
            async with decision_lock:
                post = store.by_preview(replied.id)
                variant = None
                if post:
                    variant = 'ai' if post.get('ai_preview_id') == replied.id else 'original'
                else:
                    post = store.by_edit_prompt(replied.id)
                    if post:
                        variant = prompt_variant(post, replied.id, event.sender_id)
                if not post or post['state'] != 'pending':
                    return
                if variant is None:
                    return
                if post.get('next_chunk', 0):
                    await event.reply('بخشی از خبر منتشر شده؛ متنش دیگه قابل ویرایش نیست. انتشار همون نسخه رو تکمیل کن.')
                    return
                if post.get('edit_sync_variant'):
                    await event.reply('ویرایش قبلی هنوز با پیش‌نمایش هماهنگ نشده؛ اول دکمه Edit رو بزن تا هماهنگ بشه.')
                    return
                # Manual Edit is a FULL replacement, never a request to re-run
                # the AI formatter. Do not reconstruct removed text, source,
                # or channel link that the approver explicitly removed.
                # Preserve Telegram bold, quotes and links even if copy/paste
                # stripped entities in the new reply. Never restore deleted text.
                try:
                    is_ai = variant == 'ai'
                    if is_ai and not post.get('ai_candidate_body') and replace_command(event.raw_text, bot_me.username or '') is not None:
                        await event.reply('این خروجی هوش مصنوعی ناقصه؛ برای قابل انتشار شدن، متن کامل نسخه نهایی رو بفرست.')
                        return
                    old_display = full_variant_html(post, variant, rules)
                    edited = render_review_edit(event.raw_text, old_display,
                        entities=getattr(event.message, 'entities', None),
                        bot_username=bot_me.username or '')
                    candidate = dict(post)
                    candidate.update(body=edited, body_format='html', ai_review_fallback=0)
                    # Both variants use bounded previews while the full edited
                    # text remains in storage for publication and later edits.
                    display = preview_text(candidate)
                    id_field, user_field = PROMPT_FIELDS[variant]
                    changes = {'edit_sync_variant': variant,
                               id_field: None, user_field: None}
                    if is_ai:
                        changes.update(ai_candidate_body=edited, ai_rejected_preview=display)
                    else:
                        changes.update(body=edited, body_format='html', ai_review_fallback=0)
                    # Save first with a durable marker. Any later Telegram/DB
                    # failure blocks publishing until on-demand resynchronization.
                    store.change(post['id'], **changes)
                    try:
                        await bot.edit_message(review_peer,
                                               post['ai_preview_id'] if is_ai else post['preview_id'], display,
                                               buttons=buttons(post['id'], 'ai' if is_ai else 'original'),
                                               parse_mode='html', link_preview=False)
                    except MessageNotModifiedError:
                        pass
                    store.change(post['id'], edit_sync_variant='')
                except ValueError as exc:
                    await event.reply(str(exc))
                    return
                except Exception:
                    log.exception('Could not apply full replacement for draft #%s', post['id'])
                    await event.reply('⚠️ ویرایش کامل نشد؛ برای بررسی و هماهنگ‌سازی متن ذخیره‌شده، دکمه Edit رو بزن. انتشار تا هماهنگ‌شدن پیش‌نمایش انجام نمی‌شه.')
                    return
                await event.reply('✅ متن ویرایش شد؛ قالب‌بندی بخش‌های تغییرنکرده حفظ شد. رسانه‌ها هم باقی موندن.')

        async def repair_legacy_reviews():
            """Repair persisted previews created by earlier versions, once per row.

            Existing Telegram messages are edited IN PLACE, never reposted.
            This also removes V326 intro messages if their IDs were persisted.
            """
            limit = max(0, min(250, int(os.getenv('REVIEW_REPAIR_LIMIT', '100'))))
            count = 0
            for old in store.legacy_review_posts(limit=limit):
                ok = True
                variant_buttons = old['state'] in ('queued', 'pending')
                for mid, content, variant in (
                    (old['ai_preview_id'], ai_review_text(old, rules), 'ai'),
                    (old['preview_id'], preview_text(old), 'original'),
                ):
                    if not mid or not content:
                        continue
                    try:
                        await bot.edit_message(
                            review_peer, mid, content,
                            buttons=buttons(old['id'], variant) if variant_buttons else None,
                            parse_mode='html', link_preview=False)
                    except MessageNotModifiedError:
                        pass
                    except Exception as exc:
                        ok = False
                        log.warning('V328 could not repair old preview post=%s message=%s: %s',
                                    old['id'], mid, str(exc)[:130])
                    await asyncio.sleep(0.08)
                for column in ('ai_intro_id', 'original_intro_id'):
                    intro_id = old[column]
                    if intro_id:
                        try:
                            await bot.delete_messages(review_peer, [intro_id])
                            store.change(old['id'], **{column: None})
                        except Exception as exc:
                            ok = False
                            log.warning('V328 could not delete old intro post=%s: %s',
                                        old['id'], str(exc)[:130])
                if ok:
                    store.change(old['id'], review_cleaned_v328=1)
                    count += 1
            log.info('HISSAZONE V32.9 COLLOQUIAL_NEWS active; normalized %s persisted post(s)', count)

        # The previous deployment may have already posted review headings.
        # Repair those messages before accepting new updates.
        await repair_legacy_reviews()

        # On *every* launch, snapshot each source and ignore all earlier messages.
        # This also resets the INDEPENDENT polling cursor. Merely setting the old
        # BACKFILL_ON_RESTART flag to false did not prevent the poller from
        # scanning an old cursor and importing hundreds of offline news posts.
        startup_floors.update(await initialize_source_cursors(
            reader, store, source_map, queue_group, mode=startup_mode))
        if startup_mode == 'new_only':
            if skip_existing:
                archived = store.skip_unprocessed_on_start()
                if archived:
                    log.warning('Archived %s undelivered old drafts on restart. '
                                'Pending approval previews were preserved.', archived)
            # Do NOT reader.catch_up() in this mode: older Telegram updates
            # from the last session should not be replayed into the queue.
        else:
            try:
                await reader.catch_up()
            except Exception as exc:
                log.warning('Telethon catch_up failed: %s; polling remains active', exc)
        startup_ready.set()
        log.info('Startup mode=%s. Listening for newly posted channel messages.', startup_mode)

        unfinished = store.db.execute("SELECT count(*) AS n FROM posts WHERE state='publishing'").fetchone()['n']
        if unfinished:
            log.warning('%s interrupted publication(s); inspect destination before retrying them', unfinished)
        log.info('Ready. Review=%s, target=%s; AI retry=%.1fs, worker poll=%.1fs',
                 review_id, target_ref, retry_sec, poll_sec)
        worker_task = asyncio.create_task(worker())
        poller_task = asyncio.create_task(source_poller())
        try:
            await asyncio.gather(reader.run_until_disconnected(), bot.run_until_disconnected())
        finally:
            worker_task.cancel()
            poller_task.cancel()
            await asyncio.gather(worker_task, poller_task, return_exceptions=True)
    finally:
        await reader.disconnect()
        await bot.disconnect()
        store.close()


if __name__ == '__main__':
    asyncio.run(main())
