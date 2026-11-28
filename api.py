__license__ = 'GPL v3'

import json
import math
from qt.core import QNetworkRequest, QUrl, QUrlQuery

from calibre_plugins.send_to_readwise import SendToReadwisePlugin
from calibre_plugins.send_to_readwise.config import prefs


def user_agent():
    version = '.'.join(str(x) for x in SendToReadwisePlugin.version)
    return 'Send to Readwise Calibre Plugin {}'.format(version)


def build_request(path, token, params=None, content_type=None):
    base = (prefs['api_base'] or 'https://readwise.io/books/api/v1').rstrip('/')
    url = QUrl(base + path)

    if params:
        query = QUrlQuery()
        for key, value in params.items():
            query.addQueryItem(str(key), str(value))
        url.setQuery(query)

    req = QNetworkRequest(url)
    req.setRawHeader(b'User-Agent', user_agent().encode('utf-8'))
    req.setRawHeader(b'Authorization', 'Token {}'.format((token or '').strip()).encode('utf-8'))
    req.setRawHeader(b'Accept', b'application/json')

    if content_type:
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, content_type)

    return req


def build_s3_put_request(upload_url, upload_headers):
    """Build presigned S3 PUT request using exact headers returned by Readwise."""
    req = QNetworkRequest(QUrl(upload_url))
    headers = upload_headers or {'Content-Type': 'application/epub+zip'}

    for key, value in headers.items():
        lower_key = str(key).lower()
        if lower_key == 'content-type':
            req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, str(value))
        elif lower_key == 'content-length':
            try:
                req.setHeader(QNetworkRequest.KnownHeaders.ContentLengthHeader, int(value))
            except (TypeError, ValueError):
                req.setRawHeader(str(key).encode('utf-8'), str(value).encode('utf-8'))
        else:
            req.setRawHeader(str(key).encode('utf-8'), str(value).encode('utf-8'))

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

    raw_bytes = bytes(reply.readAll().data())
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
