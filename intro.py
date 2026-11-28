__license__ = 'GPL v3'

from qt.core import QLabel, QVBoxLayout, QWidget


class IntroWidget(QWidget):
    def __init__(self, gui):
        QWidget.__init__(self, gui)

        self.l = QVBoxLayout()
        self.l.setContentsMargins(0, 0, 0, 0)
        self.l.addWidget(QLabel('''
            <h2 style="text-align: center">
                Send EPUB Books to Readwise Books
            </h2>
            <p>
                Upload DRM-free EPUB eBooks directly from Calibre to any of your<br>
                configured Readwise Books accounts.
            </p>
            <ul>
                <li>Choose which Readwise account to upload to</li>
                <li>Upload selected books or your entire Calibre library</li>
                <li>Tracks uploads per account to avoid duplicates</li>
                <li>Supports DRM-free EPUB files up to 500 MB</li>
            </ul>
            <p></p>
        '''))
        self.setLayout(self.l)
