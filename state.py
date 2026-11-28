__license__ = 'GPL v3'

from datetime import datetime, timezone
import threading

from calibre.utils.config import JSONConfig

from calibre_plugins.send_to_readwise.config import restrict_file_permissions

state_store = JSONConfig('plugins/send_to_readwise_state')
state_store.defaults['uploaded'] = {}
_lock = threading.Lock()
restrict_file_permissions(getattr(state_store, 'file_path', None))


def get_book_key(db, book_id):
    metadata = db.get_proxy_metadata(book_id)
    book_uuid = getattr(metadata, 'uuid', None)
    if book_uuid:
        return str(book_uuid)
    return 'id:{}'.format(book_id)


def is_uploaded(account_id, book_key):
    if not account_id or not book_key:
        return False
    with _lock:
        uploaded = state_store['uploaded'] or {}
        account_books = uploaded.get(account_id)
        if not isinstance(account_books, dict):
            return False
        return book_key in account_books


def mark_uploaded(account_id, book_key, upload_id, readwise_book_id=None, file_sha256=None):
    if not account_id or not book_key:
        return
    with _lock:
        uploaded = dict(state_store['uploaded'] or {})
        account_books = dict(uploaded.get(account_id) or {})
        account_books[book_key] = {
            'upload_id': upload_id,
            'readwise_book_id': readwise_book_id,
            'sha256': file_sha256,
            'uploaded_at': datetime.now(timezone.utc).isoformat(),
        }
        uploaded[account_id] = account_books
        state_store['uploaded'] = uploaded
        restrict_file_permissions(getattr(state_store, 'file_path', None))
