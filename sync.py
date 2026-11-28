__license__ = 'GPL v3'

from os import path

from qt.core import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    Qt,
    QTableWidget,
    QTableWidgetItem,
    QThread,
    QVBoxLayout,
    QWidget,
)

from calibre.utils.config import config_dir

from calibre_plugins.send_to_readwise import state
from calibre_plugins.send_to_readwise.check_worker import CheckWorker
from calibre_plugins.send_to_readwise.config import get_account_by_id, get_accounts, prefs
from calibre_plugins.send_to_readwise.logger import Logger
from calibre_plugins.send_to_readwise.upload_manager import UploadManager

HOURLY_UPLOAD_LIMIT = 10


class SyncWidget(QWidget):
    def __init__(self, gui, do_user_config, selected_book_ids, is_sync_selected):
        QWidget.__init__(self, gui)

        log_dir = path.join(config_dir, 'plugins') if config_dir else gui.current_db.library_path
        self.logger = Logger(path.join(log_dir, 'send_to_readwise.log'))
        self.logger.info(
            'Open upload dialog: selected_count={}; is_sync_selected={}'.format(
                len(selected_book_ids), is_sync_selected
            )
        )

        if len(selected_book_ids) == 0:
            is_sync_selected = False

        self.worker_thread = None
        self.worker = None
        self.in_progress = False
        self.check_results = None
        self.active_account = None
        self.uploaded_count = 0
        self.failed_count = 0

        self.do_user_config = do_user_config
        self.db = gui.current_db.new_api
        self.selected_book_ids = list(selected_book_ids)

        self.l = QVBoxLayout()
        self.l.setContentsMargins(0, 0, 0, 0)
        self.setLayout(self.l)

        self.account_layout = QHBoxLayout()
        self.account_layout.setContentsMargins(0, 0, 0, 6)
        self.account_label = QLabel('Account:', self)
        self.account_combo = QComboBox(self)
        self.account_combo.currentIndexChanged.connect(self.on_account_changed)
        self.account_layout.addWidget(self.account_label)
        self.account_layout.addWidget(self.account_combo, 1)
        self.l.addLayout(self.account_layout)

        self.radio_layout = QVBoxLayout()
        self.l.addLayout(self.radio_layout)

        self.sync_all_radio = QRadioButton('Upload all books')
        self.sync_all_radio.setChecked(not is_sync_selected)
        self.radio_layout.addWidget(self.sync_all_radio)

        sync_selected_radio_label = 'Upload selected books'
        if len(selected_book_ids) > 0:
            sync_selected_radio_label = 'Upload {} selected {}'.format(
                len(selected_book_ids),
                'book' if len(selected_book_ids) == 1 else 'books',
            )
        self.sync_selected_radio = QRadioButton(sync_selected_radio_label)
        self.sync_selected_radio.toggled.connect(self.toggle_sync_selected)
        self.sync_selected_radio.setChecked(is_sync_selected)
        self.sync_selected_radio.setEnabled(len(selected_book_ids) > 0)
        self.radio_layout.addWidget(self.sync_selected_radio)

        self.reupload_possible = False
        self.reupload_checkbox = QCheckBox('Re-upload book files', self)
        self.reupload_checkbox.setVisible(False)
        self.radio_layout.addWidget(self.reupload_checkbox)

        self.btn_layout = QHBoxLayout()
        self.l.addLayout(self.btn_layout)

        self.config_btn = QPushButton('Configure')
        self.config_btn.clicked.connect(self.config)
        self.btn_layout.addWidget(self.config_btn)

        self.btn_layout.addStretch()

        self.start_btn = QPushButton('Start')
        self.start_btn.clicked.connect(self.start)
        self.btn_layout.addWidget(self.start_btn)

        self.cancel_btn = QPushButton('Cancel')
        self.cancel_btn.clicked.connect(self.cancel)
        self.cancel_btn.hide()
        self.btn_layout.addWidget(self.cancel_btn)

        self.info = QHBoxLayout()
        self.info.setContentsMargins(0, 0, 0, 0)
        self.l.addLayout(self.info)
        self.msg = QLabel()
        self.msg.setTextFormat(Qt.TextFormat.PlainText)
        self.info.addWidget(self.msg)
        self.info.addStretch()
        self.log_btn = QLabel('<a href="#">Log</a>')
        self.log_btn.linkActivated.connect(self.toggle_log)
        self.log_btn.hide()
        self.info.addWidget(self.log_btn)

        self.log = QTableWidget(0, 2)
        self.log.setHorizontalHeaderLabels(['Book', 'Message'])
        self.log.horizontalHeader().setStretchLastSection(True)
        self.log.setColumnWidth(0, 220)
        self.log.setMinimumWidth(440)
        self.log.setMinimumHeight(140)
        self.log.hide()
        self.l.addWidget(self.log)

        self.apply_config()

    def config(self, _checked=False):
        self.do_user_config(parent=self)
        self.apply_config()

    def apply_config(self):
        accounts = get_accounts()
        current_id = self.account_combo.currentData() or prefs['last_account_id']

        self.account_combo.blockSignals(True)
        self.account_combo.clear()

        if accounts:
            for acc in accounts:
                self.account_combo.addItem(acc['name'], acc['id'])
            idx = self.account_combo.findData(current_id)
            self.account_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.account_combo.setEnabled(not self.in_progress)
            self.start_btn.setEnabled(not self.in_progress)
            if not self.in_progress and self.msg.text() == 'Add a Readwise token in Configure to get started.':
                self.msg.setText('')
        else:
            self.account_combo.addItem('No accounts configured — click Configure', '')
            self.account_combo.setEnabled(False)
            self.start_btn.setEnabled(False)
            if not self.in_progress:
                self.msg.setText('Add a Readwise token in Configure to get started.')

        self.account_combo.blockSignals(False)

        selected_id = self.account_combo.currentData()
        if selected_id:
            prefs['last_account_id'] = selected_id

        self.refresh_reupload_option()

    def on_account_changed(self, _index):
        selected_id = self.account_combo.currentData()
        if selected_id:
            prefs['last_account_id'] = selected_id
        self.refresh_reupload_option()

    def refresh_reupload_option(self):
        account_id = self.account_combo.currentData()
        self.reupload_possible = (
            bool(account_id)
            and 0 < len(self.selected_book_ids) <= 100
        )
        if self.reupload_possible:
            for book_id in self.selected_book_ids:
                book_key = state.get_book_key(self.db, book_id)
                if not state.is_uploaded(account_id, book_key):
                    self.reupload_possible = False
                    break

        self.reupload_checkbox.setVisible(
            self.sync_selected_radio.isChecked() and self.reupload_possible
        )
        if not self.reupload_possible:
            self.reupload_checkbox.setChecked(False)

    def toggle_sync_selected(self, is_sync_selected):
        if hasattr(self, 'reupload_checkbox'):
            self.reupload_checkbox.setVisible(is_sync_selected and self.reupload_possible)

    def _stop_previous_thread(self):
        if self.worker_thread is not None:
            if self.worker_thread.isRunning():
                self.worker_thread.quit()
                self.worker_thread.wait(3000)
            self.worker_thread.deleteLater()
            self.worker_thread = None

    def _ask_yes_no(self, message):
        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Icon.Question)
        msg_box.setWindowTitle('Send to Readwise')
        msg_box.setTextFormat(Qt.TextFormat.PlainText)
        msg_box.setText(message)
        msg_box.addButton(QMessageBox.StandardButton.No)
        msg_box.addButton(QMessageBox.StandardButton.Yes)
        msg_box.setDefaultButton(QMessageBox.StandardButton.Yes)
        return msg_box.exec() == QMessageBox.StandardButton.Yes

    def start(self, _checked=False):
        account_id = self.account_combo.currentData()
        account = get_account_by_id(account_id)
        if not account:
            self.msg.setText('Please select or configure a Readwise account first.')
            return

        reupload = self.sync_selected_radio.isChecked() and self.reupload_checkbox.isChecked()
        if reupload:
            confirmed = self._ask_yes_no(
                'Re-upload the selected EPUB files to "{}"?\n\n'
                'Each uploaded file counts toward Readwise\'s 10 uploads/hour API limit.'.format(
                    account['name']
                )
            )
            if not confirmed:
                return

        self._stop_previous_thread()

        self.active_account = account
        self.worker = None
        self.check_results = None
        self.book_log_map = {}
        self.book_progress_map = {}
        self.uploaded_count = 0
        self.failed_count = 0

        if self.sync_selected_radio.isChecked():
            book_ids = list(self.selected_book_ids)
        else:
            book_ids = list(self.db.all_book_ids())

        self.logger.info(
            'Start upload: account="{}"; sync_selected={}; count={}'.format(
                account['name'], self.sync_selected_radio.isChecked(), len(book_ids)
            )
        )

        self.in_progress = True
        self.total = len(book_ids)
        self.update_progress(None)
        self.start_btn.hide()
        self.cancel_btn.show()
        self.config_btn.setEnabled(False)
        self.account_combo.setEnabled(False)
        self.sync_all_radio.setEnabled(False)
        self.sync_selected_radio.setEnabled(False)
        self.reupload_checkbox.setEnabled(False)

        self.worker_thread = QThread(self)
        self.worker = CheckWorker(self.db, self.logger, book_ids, account, reupload=reupload)
        self.worker.finished.connect(self.finish_check)
        self.worker.finished.connect(self.worker_thread.quit)
        self.worker.progress.connect(self.update_progress)
        self.worker.resultsAvailable.connect(self.apply_results)
        self.worker.aborted.connect(self.abort)
        self.worker.moveToThread(self.worker_thread)

        self.worker_thread.started.connect(self.worker.start)
        self.worker_thread.start()

    def apply_results(self, results):
        self.logger.info(
            'Check results: valid={}; already_uploaded={}; no_epub={}; oversized={}'.format(
                len(results['valid_ids']),
                len(results['already_uploaded_ids']),
                len(results['no_epub_ids']),
                len(results['oversized_ids']),
            )
        )
        self.check_results = results

    def finish_check(self):
        if not self.in_progress or self.check_results is None:
            self.finish_sync()
            return

        results = self.check_results
        valid_ids = results['valid_ids']
        already_uploaded_ids = results['already_uploaded_ids']
        no_epub_ids = results['no_epub_ids']
        oversized_ids = results['oversized_ids']

        if not valid_ids:
            if self.sync_selected_radio.isChecked():
                self._populate_skipped_rows(already_uploaded_ids, no_epub_ids, oversized_ids)

            self.in_progress = False
            if already_uploaded_ids and not no_epub_ids and not oversized_ids:
                self.msg.setText(
                    'Already uploaded to "{}". Check "Re-upload book files" to upload again.'.format(
                        self.active_account['name']
                    )
                )
            elif already_uploaded_ids:
                self.msg.setText(
                    'No new EPUB books to upload ({} already uploaded, {} skipped).'.format(
                        len(already_uploaded_ids),
                        len(no_epub_ids) + len(oversized_ids),
                    )
                )
            else:
                self.msg.setText('No EPUB books found. Readwise Books only supports EPUB files.')
            self.finish_sync()
            return

        if len(valid_ids) > HOURLY_UPLOAD_LIMIT:
            confirmed = self._ask_yes_no(
                'Readwise Books allows up to {} EPUB uploads per hour via the API.\n\n'
                'You have {} new EPUB books queued for "{}". Uploads will stop automatically '
                'if the hourly limit is reached, and you can resume later.\n\n'
                'Do you want to continue?'.format(
                    HOURLY_UPLOAD_LIMIT,
                    len(valid_ids),
                    self.active_account['name'],
                )
            )
            if not confirmed:
                self.in_progress = False
                self.msg.setText('Canceled.')
                self.finish_sync()
                return

        self.start_sync()

    def _populate_skipped_rows(self, already_uploaded_ids, no_epub_ids, oversized_ids):
        if not (already_uploaded_ids or no_epub_ids or oversized_ids):
            return
        self.log_btn.show()
        self.log.setRowCount(0)
        self.log.show()
        for book_id in already_uploaded_ids:
            self.update_log(book_id, 'skipped (already uploaded)')
        for book_id in no_epub_ids:
            self.update_log(book_id, 'skipped (no EPUB format)')
        for book_id in oversized_ids:
            self.update_log(book_id, 'skipped (exceeds 500 MB limit)')

    def start_sync(self):
        self._stop_previous_thread()

        self.log_btn.show()
        self.log.setRowCount(0)
        self.log.show()

        results = self.check_results
        if self.sync_selected_radio.isChecked():
            for book_id in results['already_uploaded_ids']:
                self.update_log(book_id, 'skipped (already uploaded)')
            for book_id in results['no_epub_ids']:
                self.update_log(book_id, 'skipped (no EPUB format)')
            for book_id in results['oversized_ids']:
                self.update_log(book_id, 'skipped (exceeds 500 MB limit)')

        book_ids = results['valid_ids']
        self.total = len(book_ids)
        shelf = prefs['default_shelf'] or 'want_to_read'

        self.worker_thread = QThread(self)
        self.worker = UploadManager(self.db, self.logger, book_ids, self.active_account, shelf)
        self.worker.finished.connect(self.finish_sync)
        self.worker.finished.connect(self.worker_thread.quit)
        self.worker.progress.connect(self.update_progress)
        self.worker.uploadProgress.connect(self.update_upload_progress)
        self.worker.started.connect(self.log_start)
        self.worker.skipped.connect(self.log_skip)
        self.worker.failed.connect(self.log_fail)
        self.worker.uploaded.connect(self.log_upload)
        self.worker.aborted.connect(self.abort)
        self.worker.moveToThread(self.worker_thread)

        self.worker_thread.started.connect(self.worker.start)
        self.worker_thread.start()

    def finish_sync(self):
        if self.in_progress:
            self.in_progress = False
            acct_name = self.active_account['name'] if self.active_account else 'Readwise Books'
            if self.failed_count > 0:
                self.msg.setText(
                    'Done ({} uploaded, {} failed).'.format(self.uploaded_count, self.failed_count)
                )
            else:
                unit = 'book' if self.uploaded_count == 1 else 'books'
                self.msg.setText(
                    'Done. Uploaded {} {} to "{}".'.format(self.uploaded_count, unit, acct_name)
                )

        self.cancel_btn.hide()
        self.cancel_btn.setEnabled(True)
        self.start_btn.show()
        self.config_btn.setEnabled(True)
        self.account_combo.setEnabled(bool(get_accounts()))
        self.start_btn.setEnabled(bool(get_accounts()))
        self.sync_all_radio.setEnabled(True)
        self.sync_selected_radio.setEnabled(len(self.selected_book_ids) > 0)
        self.reupload_checkbox.setEnabled(True)
        self.refresh_reupload_option()

    def abort(self, error):
        self.in_progress = False
        self.msg.setText(error)

    def cancel(self, _checked=False):
        self.in_progress = False
        self.msg.setText('Canceled.')
        self.cancel_btn.setEnabled(False)
        if self.worker:
            self.worker.cancel()

    def update_progress(self, progress):
        if self.in_progress:
            if isinstance(self.worker, UploadManager):
                msg = 'Uploading...'
            else:
                msg = 'Preparing...'
            if progress is not None:
                msg += ' {} of {}'.format(progress + 1, self.total)
            self.msg.setText(msg)

    def update_upload_progress(self, book_id, sent, total):
        if book_id not in self.book_progress_map:
            return

        progress = self.book_progress_map[book_id]
        if total > 0 and sent < total:
            progress.setMaximum(total)
            progress.setValue(sent)
        else:
            progress.setMaximum(0)

    def log_start(self, book_id):
        self.update_log(book_id, None)

    def log_fail(self, book_id, msg):
        self.failed_count += 1
        self.update_log(book_id, msg)

    def log_skip(self, book_id, msg='skipped'):
        self.update_log(book_id, msg)

    def log_upload(self, book_id, msg='uploaded'):
        self.uploaded_count += 1
        self.update_log(book_id, msg)

    def toggle_log(self, _):
        self.log.setVisible(not self.log.isVisible())

    def update_log(self, book_id, msg):
        if book_id in self.book_log_map:
            index = self.book_log_map[book_id]
        else:
            index = self.log.rowCount()
            self.book_log_map[book_id] = index

            self.log.insertRow(index)

            title = self.db.get_proxy_metadata(book_id).title or 'Book #{}'.format(book_id)
            title_item = QTableWidgetItem(title)
            title_item.setFlags(
                Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemNeverHasChildren
            )
            self.log.setItem(index, 0, title_item)

            if msg is None:
                progress = QProgressBar()
                progress.setMaximum(0)
                self.log.setCellWidget(index, 1, progress)
                self.book_progress_map[book_id] = progress

        if msg is not None:
            if book_id in self.book_progress_map:
                del self.book_progress_map[book_id]
            self.log.setCellWidget(index, 1, None)

            msg_item = QTableWidgetItem(msg)
            msg_item.setFlags(
                Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemNeverHasChildren
            )
            self.log.setItem(index, 1, msg_item)

    def maybe_cancel(self):
        if self.worker_thread and self.worker_thread.isRunning():
            reply = QMessageBox.question(
                self,
                'Send to Readwise',
                'Are you sure you want to cancel the currently running upload?',
                QMessageBox.StandardButton.No | QMessageBox.StandardButton.Yes,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.cancel()
                self._stop_previous_thread()
            else:
                return False
        else:
            self._stop_previous_thread()
        return True
