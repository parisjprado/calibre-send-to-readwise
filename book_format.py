__license__ = 'GPL v3'

import os


class BookFormat:
    SUPPORTED_FMTS = ['EPUB']
    MAX_FILE_SIZE = 500_000_000  # 500 MB Readwise Books API limit
    MAX_FILENAME_LEN = 255

    def __init__(self, db, book_id):
        self.file_path = None
        self.fmt = None
        self.file_name = None
        self.file_size = 0

        fmts = db.formats(book_id) or ()
        matched_fmt = None
        for fmt in fmts:
            if str(fmt).upper() in self.SUPPORTED_FMTS:
                matched_fmt = fmt
                break

        if matched_fmt:
            abspath = db.format_abspath(book_id, matched_fmt)
            if abspath and os.path.isfile(abspath):
                self.fmt = str(matched_fmt).upper()
                self.file_path = abspath
                self.file_size = os.path.getsize(abspath)
                self.file_name = self.build_safe_filename(abspath, book_id)

    @classmethod
    def build_safe_filename(cls, file_path, book_id):
        """Ensure file_name is 1..255 characters and ends with lowercase .epub."""
        raw_name = os.path.basename(file_path).strip()
        stem, _ = os.path.splitext(raw_name)
        stem = ''.join(
            ch for ch in stem
            if ord(ch) >= 32 and ord(ch) != 127 and ch not in ('/', '\\')
        ).strip()
        if not stem or stem in ('.', '..'):
            stem = 'book_{}'.format(book_id)

        suffix = '.epub'
        max_stem_len = cls.MAX_FILENAME_LEN - len(suffix)
        if len(stem) > max_stem_len:
            stem = stem[:max_stem_len].rstrip()
            if not stem or stem in ('.', '..'):
                stem = 'book_{}'.format(book_id)

        return stem + suffix
