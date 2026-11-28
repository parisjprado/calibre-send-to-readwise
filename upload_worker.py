__license__ = 'GPL v3'

import json
from hashlib import sha256

from qt.core import (
    QByteArray,
    QFile,
    QIODeviceBase,
    QNetworkReply,
    QObject,
    QTimer,
    pyqtSignal,
)

from calibre_plugins.send_to_readwise import api, state


class UploadWorker(QObject):
    syncRequested = pyqtSignal(int, str, str, int)
    readyForNext = pyqtSignal(int)
    uploadProgress = pyqtSignal(int, int, int)
    uploaded = pyqtSignal(int, str)
    skipped = pyqtSignal(int, str)
    failed = pyqtSignal(int, str)
    aborted = pyqtSignal(str)

    POLL_INTERVAL_MS = 3000
    MAX_POLL_ATTEMPTS = 20  # ~60 seconds max wait before treating as queued

    TRANSIENT_ERRORS = (
        QNetworkReply.NetworkError.ConnectionRefusedError,
        QNetworkReply.NetworkError.RemoteHostClosedError,
        QNetworkReply.NetworkError.HostNotFoundError,
        QNetworkReply.NetworkError.TimeoutError,
        QNetworkReply.NetworkError.TemporaryNetworkFailureError,
    )

    def __init__(self, index, account, shelf, db, logger, network):
        QObject.__init__(self)

        self.index = index
        self.account = dict(account)
        self.shelf = shelf or 'want_to_read'
        self.db = db
        self.logger = logger
        self.network = network

        self.reply = None
        self.file = None
        self.canceled = False
        self.retries = 0
        self.poll_attempts = 0

        self.book_id = None
        self.file_path = None
        self.file_name = None
        self.file_size = 0
        self.file_digest = None
        self.upload_id = None
        self.upload_url = None
        self.upload_headers = None

        self.poll_timer = QTimer(self)
        self.poll_timer.setSingleShot(True)
        self.poll_timer.timeout.connect(self.poll_status)

    def start(self):
        self.syncRequested.connect(self.sync)
        self.readyForNext.emit(self.index)

    def cancel(self):
        self.canceled = True
        self.poll_timer.stop()
        if self.reply:
            self.reply.abort()
        self.close_file()

    def close_file(self):
        if self.file:
            self.file.close()
            self.file = None

    def sync(self, book_id, file_path, file_name, file_size):
        if self.canceled:
            return

        self.log_info('Upload start: book_id={}; file_name={}; size={}'.format(
            book_id, file_name, file_size
        ))
        self.book_id = book_id
        self.file_path = file_path
        self.file_name = file_name
        self.file_size = file_size
        self.file_digest = self.calculate_digest(file_path)
        self.upload_id = None
        self.upload_url = None
        self.upload_headers = None
        self.retries = 0
        self.poll_attempts = 0

        self.start_upload()

    # Step 1: POST /books/api/v1/uploads
    def start_upload(self):
        if self.canceled:
            return

        req = api.build_request(
            '/uploads',
            self.account['token'],
            content_type='application/json',
        )
        payload = json.dumps({
            'items': [{
                'file_name': self.file_name,
                'size': self.file_size,
            }]
        }).encode('utf-8')

        self.reply = self.network.post(req, QByteArray(payload))
        self.reply.finished.connect(self.complete_start_upload)

    def complete_start_upload(self):
        resp, retry, abort = self.complete_req('Start upload', return_json=True)
        if retry:
            self.start_upload()
            return
        if abort:
            return
        if resp is None:
            self.readyForNext.emit(self.index)
            return

        results = resp.get('results') or []
        if not results:
            self.failed.emit(self.book_id, 'Empty response from Readwise')
            self.readyForNext.emit(self.index)
            return

        item = results[0]
        if item.get('status') != 'created':
            err = item.get('error') or {}
            msg = err.get('message') or 'Failed to initiate upload'
            self.log_info('Start upload item error: {}'.format(item))
            self.failed.emit(self.book_id, msg)
            self.readyForNext.emit(self.index)
            return

        upload_obj = item.get('upload') or {}
        self.upload_id = upload_obj.get('id')
        self.upload_url = item.get('upload_url')
        self.upload_headers = item.get('upload_headers') or {'Content-Type': 'application/epub+zip'}

        if not self.upload_id or not self.upload_url:
            self.failed.emit(self.book_id, 'Missing upload URL from Readwise')
            self.readyForNext.emit(self.index)
            return

        self.put_file()

    # Step 2: PUT EPUB binary to presigned S3 upload_url
    def put_file(self):
        if self.canceled:
            return

        self.close_file()
        self.file = QFile(self.file_path)
        if not self.file.open(QIODeviceBase.OpenModeFlag.ReadOnly):
            self.close_file()
            self.failed.emit(self.book_id, 'Could not open EPUB file for reading')
            self.readyForNext.emit(self.index)
            return

        req = api.build_s3_put_request(self.upload_url, self.upload_headers)
        self.log_info('PUT file to upload_url (upload_id={})'.format(self.upload_id))

        self.reply = self.network.put(req, self.file)
        self.reply.uploadProgress.connect(self.upload_progress)
        self.reply.finished.connect(self.complete_put_file)

    def complete_put_file(self):
        self.close_file()

        resp, retry, abort = self.complete_req('S3 file upload', return_json=False, is_s3=True)
        if retry:
            self.put_file()
            return
        if abort:
            return
        if resp is None:
            self.readyForNext.emit(self.index)
            return

        self.finish_upload()

    # Step 3: POST /books/api/v1/uploads/complete
    def finish_upload(self):
        if self.canceled:
            return

        req = api.build_request(
            '/uploads/complete',
            self.account['token'],
            content_type='application/json',
        )
        payload = json.dumps({
            'items': [{
                'id': self.upload_id,
                'status': self.shelf,
            }]
        }).encode('utf-8')

        self.log_info('Complete upload: upload_id={}; shelf={}'.format(self.upload_id, self.shelf))
        self.reply = self.network.post(req, QByteArray(payload))
        self.reply.finished.connect(self.complete_finish_upload)

    def complete_finish_upload(self):
        resp, retry, abort = self.complete_req('Complete upload', return_json=True)
        if retry:
            self.finish_upload()
            return
        if abort:
            return
        if resp is None:
            self.readyForNext.emit(self.index)
            return

        results = resp.get('results') or []
        if not results:
            self.failed.emit(self.book_id, 'Empty completion response from Readwise')
            self.readyForNext.emit(self.index)
            return

        item = results[0]
        item_status = item.get('status')
        if item_status == 'error':
            err = item.get('error') or {}
            msg = err.get('message') or 'Failed to complete upload'
            self.log_info('Complete upload item error: {}'.format(item))
            self.failed.emit(self.book_id, msg)
            self.readyForNext.emit(self.index)
            return

        upload_obj = item.get('upload') or {}
        upload_status = upload_obj.get('upload_status')
        if upload_status == 'ready':
            book_obj = upload_obj.get('book') or {}
            self._record_success(book_obj.get('id'), 'uploaded')
            return
        if upload_status == 'failed':
            self.failed.emit(self.book_id, 'Processing failed (EPUB may be DRM-protected or invalid)')
            self.readyForNext.emit(self.index)
            return

        self.poll_attempts = 0
        self.poll_timer.start(self.POLL_INTERVAL_MS)

    # Step 4: Poll GET /books/api/v1/uploads?ids=<upload_id>
    def poll_status(self):
        if self.canceled:
            return

        self.poll_attempts += 1
        req = api.build_request(
            '/uploads',
            self.account['token'],
            params={'ids': str(self.upload_id)},
        )
        self.reply = self.network.get(req)
        self.reply.finished.connect(self.complete_poll_status)

    def complete_poll_status(self):
        resp, retry, abort = self.complete_req('Poll upload status', return_json=True)
        if retry:
            self.poll_timer.start(self.POLL_INTERVAL_MS)
            return
        if abort:
            return
        if resp is None:
            self._record_success(None, 'uploaded (processing)')
            return

        results = resp.get('results') or []
        if not results:
            self._record_success(None, 'uploaded (processing)')
            return

        upload_obj = results[0]
        upload_status = upload_obj.get('upload_status')
        self.log_info('Poll upload_id={} attempt={}: status={}'.format(
            self.upload_id, self.poll_attempts, upload_status
        ))

        if upload_status == 'ready':
            book_obj = upload_obj.get('book') or {}
            self._record_success(book_obj.get('id'), 'uploaded')
        elif upload_status == 'failed':
            self.failed.emit(
                self.book_id,
                'Processing failed (EPUB may be DRM-protected or invalid)',
            )
            self.readyForNext.emit(self.index)
        elif self.poll_attempts < self.MAX_POLL_ATTEMPTS:
            self.poll_timer.start(self.POLL_INTERVAL_MS)
        else:
            self._record_success(None, 'uploaded (still processing)')

    def _record_success(self, readwise_book_id, status_msg):
        book_key = state.get_book_key(self.db, self.book_id)
        state.mark_uploaded(
            account_id=self.account['id'],
            book_key=book_key,
            upload_id=self.upload_id,
            readwise_book_id=readwise_book_id,
            file_sha256=self.file_digest,
        )
        self.uploaded.emit(self.book_id, status_msg)
        self.readyForNext.emit(self.index)

    def upload_progress(self, sent, total):
        self.uploadProgress.emit(self.book_id, sent, total)

    def log_info(self, msg):
        self.logger.info('[worker-{}] {}'.format(self.index, msg))

    def complete_req(self, tag, return_json=False, is_s3=False):
        retry = False
        abort = False
        resp = None

        if self.canceled:
            abort = True

        error = self.reply.error()
        err_info = api.parse_error_response(self.reply)
        status_code = err_info['status_code']
        raw_body = err_info['raw_body']

        self.reply.deleteLater()
        self.reply = None

        if abort or error == QNetworkReply.NetworkError.OperationCanceledError:
            self.log_info('{}: OperationCanceledError'.format(tag))
            return (None, False, True)

        if error == QNetworkReply.NetworkError.NoError:
            self.log_info('{} response ({}): {}'.format(tag, status_code, raw_body[:500]))
            if return_json:
                try:
                    resp = json.loads(raw_body)
                except ValueError as e:
                    self.log_info('{}: JSON parse error: {}'.format(tag, e))
                    self.failed.emit(self.book_id, 'Cannot parse the server response')
                    resp = None
            else:
                resp = raw_body
            self.retries = 0
            return (resp, False, False)

        self.log_info('{} error: status={}; qt_error={}; body={}'.format(
            tag, status_code, error, raw_body[:500]
        ))

        if not is_s3 and (status_code == 401 or error == QNetworkReply.NetworkError.AuthenticationRequiredError):
            self.aborted.emit(
                'Invalid Readwise token for "{}". Please check your token in Configure.'.format(
                    self.account['name']
                )
            )
            return (None, False, True)

        if not is_s3 and (status_code == 403 or error == QNetworkReply.NetworkError.ContentAccessDenied):
            self.aborted.emit(
                'Account "{}" does not have Readwise Books enabled.'.format(self.account['name'])
            )
            return (None, False, True)

        if status_code == 429:
            wait_str = api.format_wait_time(err_info['retry_after'])
            msg = 'Rate limit reached (10 uploads/hour). Try again in {}.'.format(wait_str)
            self.failed.emit(self.book_id, msg)
            self.aborted.emit(msg)
            return (None, False, True)

        if error in self.TRANSIENT_ERRORS or (status_code is not None and status_code >= 500):
            retry = True
        elif status_code in (400, 404, 413, 422):
            msg = err_info['message'] or 'HTTP {} error'.format(status_code)
            self.failed.emit(self.book_id, msg)
            self.retries = 0
            return (None, False, False)
        else:
            msg = err_info['message'] or 'Upload failed (error {}).'.format(error)
            self.failed.emit(self.book_id, msg)
            self.retries = 0
            return (None, False, False)

        if retry:
            self.retries += 1
            if self.retries > 2:
                self.retries = 0
                msg = err_info['message'] or 'Network error ({}).'.format(error)
                self.failed.emit(self.book_id, msg)
                return (None, False, False)
            return (None, True, False)

        return (None, False, False)

    @staticmethod
    def calculate_digest(file_path):
        h = sha256()
        with open(file_path, 'rb') as f:
            chunk = f.read(65536)
            while chunk:
                h.update(chunk)
                chunk = f.read(65536)
        return h.hexdigest()
