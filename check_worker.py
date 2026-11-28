__license__ = 'GPL v3'

from qt.core import QNetworkAccessManager, QNetworkReply, QObject, pyqtSignal

from calibre_plugins.send_to_readwise import api, state
from calibre_plugins.send_to_readwise.book_format import BookFormat


class CheckWorker(QObject):
    finished = pyqtSignal()
    aborted = pyqtSignal(str)
    readyToRunCheck = pyqtSignal()
    cancelRequested = pyqtSignal()
    progress = pyqtSignal(int)
    resultsAvailable = pyqtSignal(dict)

    def __init__(self, db, logger, book_ids, account, reupload=False):
        QObject.__init__(self)

        self.db = db
        self.logger = logger
        self.book_ids = list(book_ids)
        self.account = dict(account)
        self.reupload = reupload
        self.reply = None
        self.canceled = False
        self._done = False

    def start(self):
        self.network = QNetworkAccessManager(self)
        self.readyToRunCheck.connect(self.run_check)
        self.cancelRequested.connect(self._do_cancel)

        self.count = 0
        self.verify_token()

    def _emit_finished(self):
        if not self._done:
            self._done = True
            self.finished.emit()

    def cancel(self):
        self.canceled = True
        self.cancelRequested.emit()

    def _do_cancel(self):
        self.canceled = True
        if self.reply:
            self.reply.abort()
        self._emit_finished()

    def verify_token(self):
        try:
            req = api.build_request('/books', self.account['token'], params={'limit': '1'})
        except ValueError as err:
            self.logger.info('Verify token rejected request: {}'.format(err))
            self.aborted.emit(str(err))
            self._emit_finished()
            return

        self.logger.info('Verify token for account="{}"'.format(self.account['name']))
        self.reply = self.network.get(req)
        self.reply.finished.connect(self.finish_verify_token)

    def finish_verify_token(self):
        if self.canceled:
            return

        abort = False
        error = self.reply.error()
        err_info = api.parse_error_response(self.reply)
        status_code = err_info['status_code']

        if error == QNetworkReply.NetworkError.OperationCanceledError:
            abort = True
            self.logger.info('Verify token: OperationCanceledError')
        elif error == QNetworkReply.NetworkError.NoError:
            self.logger.info('Verify token succeeded for account="{}"'.format(self.account['name']))
        elif status_code == 401 or error == QNetworkReply.NetworkError.AuthenticationRequiredError:
            abort = True
            self.aborted.emit(
                'Invalid Readwise token for "{}". Please check your token in Configure.'.format(
                    self.account['name']
                )
            )
            self.logger.info('Verify token failed: 401 Unauthorized')
        elif status_code == 403 or error == QNetworkReply.NetworkError.ContentAccessDenied:
            abort = True
            self.aborted.emit(
                'Account "{}" does not have Readwise Books enabled.'.format(self.account['name'])
            )
            self.logger.info('Verify token failed: 403 Forbidden')
        elif status_code == 429:
            abort = True
            wait_str = api.format_wait_time(err_info['retry_after'])
            self.aborted.emit(
                'Readwise API rate limit reached. Try again in {}.'.format(wait_str)
            )
            self.logger.info('Verify token failed: 429 rate limited (retry_after={})'.format(err_info['retry_after']))
        else:
            abort = True
            msg = err_info['message'] or 'Connection error ({}).'.format(error)
            self.aborted.emit(str(msg))
            self.logger.info('Verify token error: status={}; error={}; body={}'.format(
                status_code, error, api.sanitize_for_log(err_info['raw_body'])
            ))

        self.reply.deleteLater()
        self.reply = None

        if abort:
            self._emit_finished()
        else:
            self.readyToRunCheck.emit()

    def run_check(self):
        valid_ids = []
        already_uploaded_ids = []
        no_epub_ids = []
        oversized_ids = []

        account_id = self.account['id']

        for book_id in self.book_ids:
            if self.canceled:
                self._emit_finished()
                return

            self.progress.emit(self.count)
            self.count += 1

            book_format = BookFormat(self.db, book_id)
            if not book_format.file_path:
                no_epub_ids.append(book_id)
                self.logger.info('No EPUB format: book_id={}'.format(book_id))
                continue

            if book_format.file_size <= 0 or book_format.file_size > BookFormat.MAX_FILE_SIZE:
                oversized_ids.append(book_id)
                self.logger.info('Invalid EPUB filesize ({} bytes): book_id={}'.format(
                    book_format.file_size, book_id
                ))
                continue

            book_key = state.get_book_key(self.db, book_id)
            if not self.reupload and state.is_uploaded(account_id, book_key):
                already_uploaded_ids.append(book_id)
                self.logger.info('Already uploaded to account="{}": book_id={}'.format(
                    self.account['name'], book_id
                ))
                continue

            valid_ids.append(book_id)
            self.logger.info('EPUB ok: book_id={}; size={}; file_name={}'.format(
                book_id, book_format.file_size, book_format.file_name
            ))

        self.resultsAvailable.emit({
            'valid_ids': valid_ids,
            'already_uploaded_ids': already_uploaded_ids,
            'no_epub_ids': no_epub_ids,
            'oversized_ids': oversized_ids,
            'total_checked': len(self.book_ids),
        })
        self._emit_finished()
