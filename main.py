__license__ = 'GPL v3'

from qt.core import QDialog, QLayout, QVBoxLayout

from calibre_plugins.send_to_readwise.intro import IntroWidget
from calibre_plugins.send_to_readwise.sync import SyncWidget


class MainDialog(QDialog):
    def __init__(self, gui, icon, do_user_config, selected_book_ids, is_sync_selected):
        QDialog.__init__(self, gui)

        self.gui = gui
        self.setWindowTitle('Send to Readwise')
        if icon is not None:
            self.setWindowIcon(icon)

        self.l = QVBoxLayout()
        self.l.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self.setLayout(self.l)

        self.intro = IntroWidget(gui)
        self.l.addWidget(self.intro)

        self.sync = SyncWidget(gui, do_user_config, selected_book_ids, is_sync_selected)
        self.l.addWidget(self.sync)

        self.adjustSize()

    def reject(self):
        if self.sync.maybe_cancel():
            QDialog.reject(self)
