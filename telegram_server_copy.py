"""Server-side Telegram media relay. No media bytes are downloaded locally.

Reader account copies permitted media into a private review group using an
existing Telegram file handle. Publishing bot uses the Bot API's copyMessage
or copyMessages from that group to the destination channel.
"""
import asyncio
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


class CopyMediaError(RuntimeError):
    pass


def staged_batches(messages, kind_of):
    """Telegram albums support a maximum of 10 photo/video items."""
    result, batch = [], []
    for message in messages:
        kind = kind_of(message)
        if kind not in ('photo', 'video'):
            if batch:
                result.append(batch)
                batch = []
            result.append([message])
            continue
        if len(batch) == 10:
            result.append(batch)
            batch = []
        batch.append(message)
    if batch:
        result.append(batch)
    return result


async def stage_batch(reader, review_peer, messages, kind_of):
    """Copies from an existing MTProto media handle to review group, no download."""
    if not messages:
        return []
    if len(messages) == 1:
        outgoing = await reader.send_file(review_peer, messages[0].media,
                                          caption='', parse_mode=None)
        outgoing = [outgoing]
    else:
        outgoing = await reader.send_file(review_peer, [m.media for m in messages],
                                          caption=[''] * len(messages), parse_mode=None)
        if not isinstance(outgoing, (list, tuple)):
            outgoing = [outgoing]
    if len(outgoing) != len(messages) or any(x is None or not getattr(x, 'id', None) for x in outgoing):
        raise CopyMediaError('Telegram did not return every staged media message')
    return [
        {'kind': kind_of(src), 'source_message_id': src.id,
         'relay_id': sent.id}
        for src, sent in zip(messages, outgoing)
    ]


def _api_call(token, method, payload):
    """Synchronous Bot API call for an asyncio.to_thread worker; no file uploads."""
    req = Request(f'https://api.telegram.org/bot{token}/{method}',
                  data=urlencode(payload).encode('utf-8'), method='POST')
    try:
        with urlopen(req, timeout=90) as response:
            result = json.load(response)
    except HTTPError as exc:
        try:
            body = json.loads(exc.read().decode('utf-8', errors='replace'))
            detail = body.get('description', 'Telegram API rejected the copy')
        except Exception:
            detail = f'HTTP {exc.code}'
        raise CopyMediaError(detail) from None
    except URLError:
        raise CopyMediaError('Network error while requesting Telegram server-side copy') from None
    if not result.get('ok'):
        raise CopyMediaError(result.get('description', 'Telegram server-side copy failed'))
    return result['result']


async def copy_batch(token, source_review_id, target_id, batch, *, caption='', parse_mode=None,
                     api_call=None):
    """Copy stored media inside Telegram; no local fetch and no forward header.

    For a single media message, caption may be supplied. Albums preserve grouping
    through copyMessages, and the formatted text should then be sent separately.
    """
    if not batch or not all('relay_id' in entry for entry in batch):
        raise ValueError('Missing relay message ID')
    ids = [int(entry['relay_id']) for entry in batch]
    if len(ids) > 1 and ids != sorted(ids):
        raise CopyMediaError('Relay messages were not in ascending order')
    call = api_call or _api_call
    payload = {'chat_id': str(target_id), 'from_chat_id': str(source_review_id)}
    if len(ids) == 1:
        payload['message_id'] = ids[0]
        # Source stage captions are blank; the approver's caption replaces them.
        payload['caption'] = caption or ''
        if parse_mode and caption:
            payload['parse_mode'] = parse_mode.upper()
        result = await asyncio.to_thread(call, token, 'copyMessage', payload)
        if not result.get('message_id'):
            raise CopyMediaError('Telegram did not confirm copied media')
    else:
        if caption:
            raise ValueError('Album captions must be published in a separate text message')
        payload['message_ids'] = json.dumps(ids)
        payload['remove_caption'] = 'true'
        result = await asyncio.to_thread(call, token, 'copyMessages', payload)
        if not isinstance(result, list) or len(result) != len(ids):
            raise CopyMediaError('Telegram did not copy every album item')
    return result


# ALBUM_CAPTION_V13: Add a caption to the first message of an existing media group.
async def edit_copied_caption(token, target_id, message_id, caption, *, parse_mode=None, api_call=None):
    """Bot API editMessageCaption; does not download or re-upload any file.

    The first copyMessages result is sent by the bot, so it can be edited.
    Raises CopyMediaError if the Bot API rejects the caption.
    """
    if not message_id or not caption:
        raise ValueError('Destination media ID and a nonempty caption are required')
    payload = {
        'chat_id': str(target_id),
        'message_id': int(message_id),
        'caption': caption,
    }
    if parse_mode and caption:
        payload['parse_mode'] = parse_mode.upper()
    call = api_call or _api_call
    result = await asyncio.to_thread(call, token, 'editMessageCaption', payload)
    if not result:
        raise CopyMediaError('Telegram did not confirm caption editing')
    return result
