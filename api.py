__license__ = 'GPL v3'

import json
import math
import re
from urllib.parse import urlparse

from qt.core import QNetworkRequest, QUrl, QUrlQuery

from calibre_plugins.send_to_readwise import SendToReadwisePlugin
from calibre_plugins.send_to_readwise.config import prefs

DEFAULT_API_BASE = 'https://readwise.io/books/api/v1'
ALLOWED_API_DOMAINS = ('readwise.io',)
MAX_RESPONSE_BYTES = 1024 * 1024  # 1 MiB cap for JSON/error responses
MAX_ERROR_MESSAGE_LEN = 300

FORBIDDEN_UPLOAD_HEADERS = frozenset({
    'authorization',
    'connection',
    'cookie',
    'host',
    'proxy-authorization',
    'transfer-encoding',
})

_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
_URL_QUERY_RE = re.compile(r'(https?://[^\s"\'<>?]+)\?[^\s"\'<>]+', re.IGNORECASE)
_AUTH_TOKEN_RE = re.compile(r'\b(Token|Bearer)\s+\S+', re.IGNORECASE)
_UPLOAD_URL_FIELD_RE = re.compile(r'("upload_url"\s*:\s*)"[^"]*"', re.IGNORECASE)


def _has_control_chars(value):
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _sanitize_text(value, max_len=MAX_ERROR_MESSAGE_LEN):
    cleaned = ''.join(
        ' ' if (ord(ch) < 32 or ord(ch) == 127) else ch
        for ch in str(value)
    ).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len] + '...'
    return cleaned


def sanitize_for_log(text, max_len=300):
    """Strip control chars and redact presigned URL query strings and auth tokens for logging."""
    if not text:
        return ''
    sanitized = _UPLOAD_URL_FIELD_RE.sub(r'\1"[REDACTED]"', str(text))
    sanitized = _URL_QUERY_RE.sub(r'\1?[REDACTED]', sanitized)
    sanitized = _AUTH_TOKEN_RE.sub(r'\1 [REDACTED]', sanitized)
    return _sanitize_text(sanitized, max_len=max_len)


def validate_api_base(base_url):
    raw_input = DEFAULT_API_BASE if base_url is None else str(base_url)
    if _has_control_chars(raw_input):
        raise ValueError('Invalid Readwise API base URL.')
    raw = (raw_input.strip() or DEFAULT_API_BASE).rstrip('/')

    parsed = urlparse(raw)
    host = (parsed.hostname or '').lower()
    if (
        parsed.scheme.lower() != 'https'
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError('Readwise API base URL must be a valid HTTPS URL.')

    allowed = any(
        host == domain or host.endswith('.' + domain)
        for domain in ALLOWED_API_DOMAINS
    )
    if not allowed:
        raise ValueError('Refusing to send Readwise token to non-Readwise host: {}'.format(host))

    return raw


def validate_upload_url(upload_url):
    raw_input = '' if upload_url is None else str(upload_url)
    if _has_control_chars(raw_input):
        raise ValueError('Invalid upload URL from Readwise.')
    raw = raw_input.strip()
    if not raw:
        raise ValueError('Invalid upload URL from Readwise.')

    parsed = urlparse(raw)
    if (
        parsed.scheme.lower() != 'https'
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError('Refusing non-HTTPS upload URL from Readwise.')

    return raw


def _apply_security_attributes(req):
    # Allow only same-origin HTTPS redirects; block cross-origin and HTTP downgrade redirects
    # so Authorization headers and book data are never forwarded to third-party hosts.
    if hasattr(QNetworkRequest.Attribute, 'RedirectPolicyAttribute') and hasattr(
        QNetworkRequest, 'RedirectPolicy'
    ):
        policy = getattr(
            QNetworkRequest.RedirectPolicy,
            'SameOriginRedirectPolicy',
            QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
        )
        req.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            policy,
        )

    # Never persist API responses (which may include presigned upload URLs) in Qt's disk cache.
    if hasattr(QNetworkRequest.Attribute, 'CacheLoadControlAttribute') and hasattr(
        QNetworkRequest, 'CacheLoadControl'
    ):
        req.setAttribute(
            QNetworkRequest.Attribute.CacheLoadControlAttribute,
            QNetworkRequest.CacheLoadControl.AlwaysNetwork,
        )
    if hasattr(QNetworkRequest.Attribute, 'CacheSaveControlAttribute'):
        req.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)

    # Do not send or store cookies on token-authenticated API or presigned S3 requests.
    if hasattr(QNetworkRequest, 'LoadControl'):
        if hasattr(QNetworkRequest.Attribute, 'CookieLoadControlAttribute'):
            req.setAttribute(
                QNetworkRequest.Attribute.CookieLoadControlAttribute,
                QNetworkRequest.LoadControl.Manual,
            )
        if hasattr(QNetworkRequest.Attribute, 'CookieSaveControlAttribute'):
            req.setAttribute(
                QNetworkRequest.Attribute.CookieSaveControlAttribute,
                QNetworkRequest.LoadControl.Manual,
            )


def user_agent():
    version = '.'.join(str(x) for x in SendToReadwisePlugin.version)
    return 'Send to Readwise Calibre Plugin {}'.format(version)


def build_request(path, token, params=None, content_type=None):
    base = validate_api_base(prefs['api_base'])

    if not isinstance(path, str) or not path.startswith('/') or '..' in path or _has_control_chars(path):
        raise ValueError('Invalid API request path.')

    clean_tok = (token or '').strip()
    if not clean_tok or _has_control_chars(clean_tok) or any(ch.isspace() for ch in clean_tok):
        raise ValueError('Invalid Readwise access token format.')

    url = QUrl(base + path)
    if not url.isValid():
        raise ValueError('Malformed Readwise API URL.')

    if params:
        query = QUrlQuery()
        for key, value in params.items():
            query.addQueryItem(str(key), str(value))
        url.setQuery(query)

    req = QNetworkRequest(url)
    _apply_security_attributes(req)
    req.setRawHeader(b'User-Agent', user_agent().encode('utf-8'))
    req.setRawHeader(b'Authorization', 'Token {}'.format(clean_tok).encode('utf-8'))
    req.setRawHeader(b'Accept', b'application/json')

    if content_type:
        if _has_control_chars(str(content_type)):
            raise ValueError('Invalid Content-Type header.')
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, str(content_type))

    return req


def build_s3_put_request(upload_url, upload_headers):
    """Build presigned S3 PUT request using validated HTTPS URL and safe headers."""
    safe_url = validate_upload_url(upload_url)
    url = QUrl(safe_url)
    if not url.isValid():
        raise ValueError('Malformed upload URL from Readwise.')

    req = QNetworkRequest(url)
    _apply_security_attributes(req)
    headers = upload_headers if isinstance(upload_headers, dict) and upload_headers else {
        'Content-Type': 'application/epub+zip'
    }

    for key, value in headers.items():
        raw_key = str(key)
        raw_val = str(value)
        if _has_control_chars(raw_key) or _has_control_chars(raw_val):
            raise ValueError('Invalid upload header received from Readwise.')

        key_str = raw_key.strip()
        val_str = raw_val.strip()
        lower_key = key_str.lower()

        if lower_key in FORBIDDEN_UPLOAD_HEADERS:
            continue
        if not _HEADER_NAME_RE.match(key_str):
            raise ValueError('Invalid upload header received from Readwise.')

        if lower_key == 'content-type':
            req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, val_str)
        elif lower_key == 'content-length':
            try:
                req.setHeader(QNetworkRequest.KnownHeaders.ContentLengthHeader, int(val_str))
            except (TypeError, ValueError):
                req.setRawHeader(key_str.encode('ascii'), val_str.encode('utf-8'))
        else:
            req.setRawHeader(key_str.encode('ascii'), val_str.encode('utf-8'))

    return req


def parse_error_response(reply):
    status_code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    retry_after = None
    raw_retry = bytes(reply.rawHeader(b'Retry-After')).decode('utf-8', 'replace').strip()
    if raw_retry:
        try:
            retry_after = int(math.ceil(float(raw_retry)))
        except ValueError:
            retry_after = None

    raw_chunk = reply.read(MAX_RESPONSE_BYTES)
    if raw_chunk is None:
        raw_bytes = b''
    elif hasattr(raw_chunk, 'data'):
        raw_bytes = bytes(raw_chunk.data())
    else:
        raw_bytes = bytes(raw_chunk)
    raw_text = raw_bytes.decode('utf-8', 'replace')

    code = None
    message = None
    if raw_bytes:
        try:
            payload = json.loads(raw_text)
            if isinstance(payload, dict):
                err_obj = payload.get('error')
                if isinstance(err_obj, dict):
                    code = err_obj.get('code')
                    message = err_obj.get('message')
                elif isinstance(err_obj, str):
                    message = err_obj
                elif isinstance(payload.get('detail'), str):
                    message = payload.get('detail')
        except ValueError:
            pass

    if message is not None:
        message = _sanitize_text(message, max_len=MAX_ERROR_MESSAGE_LEN)

    return {
        'status_code': status_code,
        'code': code,
        'message': message,
        'retry_after': retry_after,
        'raw_body': raw_text,
    }


def format_wait_time(seconds):
    if seconds is None or seconds <= 0:
        return 'a little while'
    if seconds < 60:
        unit = 'second' if seconds == 1 else 'seconds'
        return '{} {}'.format(seconds, unit)
    minutes = int(math.ceil(seconds / 60.0))
    unit = 'minute' if minutes == 1 else 'minutes'
    return '{} {}'.format(minutes, unit)
