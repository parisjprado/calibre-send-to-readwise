__license__ = 'GPL v3'

from qt.core import QNetworkAccessManager, QObject, pyqtSignal

from calibre_plugins.send_to_readwise.book_format import BookFormat
from calibre_plugins.send_to_readwise.upload_worker import UploadWorker


class UploadManager(QObject):
    finished = pyqtSignal()
    readyForNext = pyqtSignal(int)
    cancelRequested = pyqtSignal()
    progress = pyqtSignal(int)
    uploadProgress = pyqtSignal(int, int, int)
    started = pyqtSignal(int)
    uploaded = pyqtSignal(int, str)
    skipped = pyqtSignal(int, str)
    failed = pyqtSignal(int, str)
    aborted = pyqtSignal(str)

    def __init__(self, db, logger, book_ids, account, shelf):
        QObject.__init__(self)

        self.db = db
        self.logger = logger
        self.pending_book_ids = list(reversed(book_ids))
        self.account = dict(account)
        self.shelf = shelf
        self.canceled = False
        self._done = False

        self.finished_count = 0
        self.workers = []

    def start(self):
        self.readyForNext.connect(self.sync)
        self.cancelRequested.connect(self._do_cancel)

        self.network = QNetworkAccessManager(self)
        self.count = 0

        worker = UploadWorker(0, self.account, self.shelf, self.db, self.logger, self.network)
        worker.readyForNext.connect(self.sync)
        worker.uploadProgress.connect(self.uploadProgress)
        worker.uploaded.connect(self.uploaded)
        worker.skipped.connect(self.skipped)
        worker.failed.connect(self.failed)
        worker.aborted.connect(self.abort)
        self.workers.append(worker)
        self.logger.info('Starting upload worker for account="{}"'.format(self.account['name']))
        worker.start()

    def _emit_finished(self):
        if not self._done:
            self._done = True
            self.finished.emit()

    def cancel(self):
        self.canceled = True
        self.cancelRequested.emit()

    def _do_cancel(self):
        self.canceled = True
        for worker in self.workers:
            worker.cancel()
        self._emit_finished()

    def sync(self, index):
        if self.canceled:
            return

        if len(self.pending_book_ids) == 0:
            self.finished_count += 1
            if self.finished_count == len(self.workers):
                self._emit_finished()
            return

        self.progress.emit(self.count)
        self.count += 1

        book_id = self.pending_book_ids.pop()
        metadata = self.db.get_proxy_metadata(book_id)
        self.logger.info('Upload book: book_id={}; title={}'.format(book_id, metadata.title))

        book_format = BookFormat(self.db, book_id)

        if book_format.file_path:
            self.started.emit(book_id)
            worker = self.workers[index]
            worker.syncRequested.emit(
                book_id,
                book_format.file_path,
                book_format.file_name,
                book_format.file_size,
            )
        else:
            self.failed.emit(book_id, 'No EPUB format available')
            self.readyForNext.emit(index)

    def abort(self, msg):
        self.aborted.emit(msg)
        self.cancel()
