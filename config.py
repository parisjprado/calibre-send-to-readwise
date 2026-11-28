__license__ = 'GPL v3'

import html
import os
import uuid

from qt.core import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QNetworkAccessManager,
    QNetworkReply,
    QPushButton,
    QScrollArea,
    Qt,
    QVBoxLayout,
    QWidget,
)

from calibre.utils.config import JSONConfig

prefs = JSONConfig('plugins/send_to_readwise')

prefs.defaults['accounts'] = []
prefs.defaults['last_account_id'] = ''
prefs.defaults['default_shelf'] = 'want_to_read'
prefs.defaults['api_base'] = 'https://readwise.io/books/api/v1'
prefs.defaults['debug'] = False

SHELF_CHOICES = [
    ('Want to Read', 'want_to_read'),
    ('Currently Reading', 'currently_reading'),
    ('Finished', 'finished'),
    ('Did Not Finish', 'did_not_finish'),
]


def restrict_file_permissions(file_path):
    """Ensure sensitive config/state/log files are readable only by the current user on POSIX."""
    if os.name != 'posix' or not file_path:
        return
    try:
        if os.path.exists(file_path):
            os.chmod(file_path, 0o600)
    except OSError:
        pass


def has_invalid_token_chars(raw_token):
    token = (raw_token or '').strip()
    if token.lower().startswith('token '):
        token = token[6:].strip()
    return any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in token)


def clean_token(raw_token):
    token = (raw_token or '').strip()
    if token.lower().startswith('token '):
        token = token[6:].strip()
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in token):
        return ''
    return token


def get_accounts():
    accounts = prefs['accounts'] or []
    valid = []
    for idx, acc in enumerate(accounts, 1):
        if not isinstance(acc, dict):
            continue
        token = clean_token(acc.get('token', ''))
        if not token:
            continue
        acc_id = str(acc.get('id') or '').strip() or 'account_{}'.format(idx)
        name = str(acc.get('name') or '').strip() or 'Account {}'.format(idx)
        valid.append({'id': acc_id, 'name': name, 'token': token})
    return valid


def get_account_by_id(account_id):
    for acc in get_accounts():
        if acc['id'] == account_id:
            return acc
    return None


restrict_file_permissions(getattr(prefs, 'file_path', None))


class AccountRow(QWidget):
    def __init__(self, parent_config, account_id=None, name='', token='', show_tokens=False):
        QWidget.__init__(self, parent_config)
        self.parent_config = parent_config
        self.account_id = account_id or uuid.uuid4().hex[:12]

        layout = QHBoxLayout()
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(6)
        self.setLayout(layout)

        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText('Account name (e.g. Personal)')
        self.name_edit.setText(name)
        self.name_edit.setMinimumWidth(140)
        layout.addWidget(self.name_edit, 2)

        self.token_edit = QLineEdit(self)
        self.token_edit.setPlaceholderText('Paste Readwise access token')
        self.token_edit.setText(token)
        self.token_edit.setMinimumWidth(220)
        self.set_show_token(show_tokens)
        self.token_edit.textChanged.connect(self.reset_test_button)
        layout.addWidget(self.token_edit, 3)

        self.test_btn = QPushButton('Test', self)
        self.test_btn.setToolTip('Verify that this token works with Readwise Books')
        self.test_btn.setFixedWidth(84)
        self.test_btn.clicked.connect(lambda _=False: self.parent_config.test_row(self))
        layout.addWidget(self.test_btn)

        self.remove_btn = QPushButton('Remove', self)
        self.remove_btn.setToolTip('Remove this account')
        self.remove_btn.clicked.connect(lambda _=False: self.parent_config.remove_row(self))
        layout.addWidget(self.remove_btn)

    def set_show_token(self, visible):
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.token_edit.setEchoMode(mode)

    def reset_test_button(self, _text=None):
        self.test_btn.setText('Test')
        self.test_btn.setEnabled(True)
        self.test_btn.setToolTip('Verify that this token works with Readwise Books')


class ConfigWidget(QWidget):
    def __init__(self):
        QWidget.__init__(self)
        self.rows = []
        self._network = QNetworkAccessManager(self)
        self._active_replies = set()

        self.l = QVBoxLayout()
        self.l.setContentsMargins(0, 0, 0, 0)
        self.l.setSpacing(10)
        self.setLayout(self.l)

        self.help_msg = QLabel('''
            <h2 style="text-align: center">Get Started</h2>
            <p>
                Add one or more Readwise access tokens below and give each token a<br>
                name so you can pick which Readwise Books account to upload to.
            </p>
        ''')
        self.l.addWidget(self.help_msg)

        self.link_form = QFormLayout()
        self.link_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.link = QLabel('<a href="https://readwise.io/access_token">https://readwise.io/access_token</a>')
        self.link.setOpenExternalLinks(True)
        self.link_form.addRow('Get your token:', self.link)
        self.l.addLayout(self.link_form)

        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(2, 4, 2, 0)
        header_layout.setSpacing(6)
        name_hdr = QLabel('<b>Account Name</b>')
        token_hdr = QLabel('<b>Readwise Token</b>')
        spacer_hdr = QLabel('')
        spacer_hdr.setFixedWidth(160)
        header_layout.addWidget(name_hdr, 2)
        header_layout.addWidget(token_hdr, 3)
        header_layout.addWidget(spacer_hdr)
        self.l.addLayout(header_layout)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setMinimumHeight(130)
        self.scroll.setMaximumHeight(240)

        self.rows_container = QWidget(self.scroll)
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setContentsMargins(0, 0, 4, 0)
        self.rows_layout.setSpacing(4)
        self.rows_layout.addStretch()
        self.rows_container.setLayout(self.rows_layout)
        self.scroll.setWidget(self.rows_container)
        self.l.addWidget(self.scroll)

        acct_controls = QHBoxLayout()
        acct_controls.setContentsMargins(0, 0, 0, 0)

        self.add_account_btn = QPushButton('+ Add Account', self)
        self.add_account_btn.clicked.connect(self.add_blank_row)
        acct_controls.addWidget(self.add_account_btn)

        acct_controls.addStretch()

        self.show_tokens_checkbox = QCheckBox('Show tokens', self)
        self.show_tokens_checkbox.setChecked(False)
        self.show_tokens_checkbox.toggled.connect(self.toggle_show_tokens)
        acct_controls.addWidget(self.show_tokens_checkbox)

        self.l.addLayout(acct_controls)

        saved_accounts = get_accounts()
        if saved_accounts:
            for acc in saved_accounts:
                self.add_row(account_id=acc['id'], name=acc['name'], token=acc['token'])
        else:
            self.add_row()

        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.l.addLayout(self.form)

        self.default_shelf = QComboBox(self)
        for label, value in SHELF_CHOICES:
            self.default_shelf.addItem(label, value)
        saved_shelf = prefs['default_shelf']
        idx = self.default_shelf.findData(saved_shelf)
        self.default_shelf.setCurrentIndex(idx if idx >= 0 else 0)
        self.form.addRow('Default Shelf:', self.default_shelf)

        self.debug = QCheckBox(self)
        self.debug.setChecked(bool(prefs['debug']))
        self.form.addRow('Debug Logging:', self.debug)

        self.setMinimumWidth(560)
        self.setMinimumHeight(self.sizeHint().height())

    def add_row(self, account_id=None, name='', token=''):
        row = AccountRow(
            self,
            account_id=account_id,
            name=name,
            token=token,
            show_tokens=self.show_tokens_checkbox.isChecked(),
        )
        insert_pos = max(0, self.rows_layout.count() - 1)
        self.rows_layout.insertWidget(insert_pos, row)
        self.rows.append(row)
        return row

    def add_blank_row(self, _checked=False):
        row = self.add_row()
        row.name_edit.setFocus()
        self.scroll.ensureWidgetVisible(row)

    def remove_row(self, row):
        if len(self.rows) <= 1:
            row.name_edit.clear()
            row.token_edit.clear()
            row.reset_test_button()
            row.account_id = uuid.uuid4().hex[:12]
            return
        if row in self.rows:
            self.rows.remove(row)
            self.rows_layout.removeWidget(row)
            row.deleteLater()

    def toggle_show_tokens(self, visible):
        for row in self.rows:
            row.set_show_token(visible)

    def closeEvent(self, event):
        self._abort_active_replies()
        QWidget.closeEvent(self, event)

    def _abort_active_replies(self):
        for reply in list(self._active_replies):
            try:
                reply.abort()
            except RuntimeError:
                pass
        self._active_replies.clear()

    def _show_warning(self, message):
        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Icon.Warning)
        msg_box.setWindowTitle('Send to Readwise')
        msg_box.setTextFormat(Qt.TextFormat.PlainText)
        msg_box.setText(message)
        msg_box.exec()

    def test_row(self, row):
        from calibre_plugins.send_to_readwise import api

        raw_token = row.token_edit.text()
        if has_invalid_token_chars(raw_token):
            row.test_btn.setText('Invalid ✗')
            row.test_btn.setToolTip('Token contains unexpected whitespace or control characters.')
            return

        token = clean_token(raw_token)
        if not token:
            row.test_btn.setText('No token')
            row.test_btn.setToolTip('Paste a Readwise access token first')
            return

        try:
            req = api.build_request('/books', token, params={'limit': '1'})
        except ValueError as err:
            row.test_btn.setText('Error ✗')
            row.test_btn.setToolTip(html.escape(str(err)))
            return

        row.test_btn.setEnabled(False)
        row.test_btn.setText('Testing...')

        reply = self._network.get(req)
        self._active_replies.add(reply)
        reply.finished.connect(lambda r=reply, target=row: self._on_test_finished(r, target))

    def _on_test_finished(self, reply, row):
        from calibre_plugins.send_to_readwise import api

        self._active_replies.discard(reply)
        error = reply.error()
        err_info = api.parse_error_response(reply)
        status_code = err_info['status_code']
        reply.deleteLater()

        if row not in self.rows:
            return

        row.test_btn.setEnabled(True)
        if error == QNetworkReply.NetworkError.NoError:
            row.test_btn.setText('Valid ✓')
            row.test_btn.setToolTip('Connected to Readwise Books successfully!')
        elif status_code == 401:
            row.test_btn.setText('Invalid ✗')
            row.test_btn.setToolTip('Token was rejected (401 Unauthorized). Check your token at readwise.io/access_token.')
        elif status_code == 403:
            row.test_btn.setText('No Books ✗')
            row.test_btn.setToolTip('This Readwise account does not have Readwise Books enabled (403 Forbidden).')
        elif status_code == 429:
            row.test_btn.setText('Rate limit')
            row.test_btn.setToolTip('Readwise API rate limit reached. Try again shortly.')
        else:
            row.test_btn.setText('Error ✗')
            detail = err_info['message'] or 'Network error ({})'.format(error)
            row.test_btn.setToolTip(html.escape(str(detail)[:300]))

    def validate(self):
        for row in self.rows:
            name = row.name_edit.text().strip()
            raw_token = row.token_edit.text()
            if has_invalid_token_chars(raw_token):
                label = name or 'Unnamed account'
                self._show_warning(
                    'Account "{}" has a token containing unexpected whitespace or control characters.\n\n'
                    'Please re-copy your token from readwise.io/access_token.'.format(label)
                )
                row.token_edit.setFocus()
                return False
            token = clean_token(raw_token)
            if name and not token:
                self._show_warning(
                    'Account "{}" is missing a Readwise access token.\n\n'
                    'Please paste a token or remove the row before saving.'.format(name)
                )
                row.token_edit.setFocus()
                return False
        return True

    def save_settings(self):
        self._abort_active_replies()
        saved_accounts = []
        for row in self.rows:
            token = clean_token(row.token_edit.text())
            if not token:
                continue
            name = row.name_edit.text().strip()
            if not name:
                name = 'Account {}'.format(len(saved_accounts) + 1)
            saved_accounts.append({
                'id': row.account_id,
                'name': name,
                'token': token,
            })

        prefs['accounts'] = saved_accounts

        valid_ids = {acc['id'] for acc in saved_accounts}
        if prefs['last_account_id'] not in valid_ids:
            prefs['last_account_id'] = saved_accounts[0]['id'] if saved_accounts else ''

        prefs['default_shelf'] = self.default_shelf.currentData() or 'want_to_read'
        prefs['debug'] = self.debug.isChecked()
        restrict_file_permissions(getattr(prefs, 'file_path', None))
