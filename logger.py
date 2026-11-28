__license__ = 'GPL v3'

from datetime import datetime
import os
import threading

from calibre_plugins.send_to_readwise.config import prefs, restrict_file_permissions


class Logger:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()

    def info(self, msg):
        if not prefs['debug']:
            return
        safe_msg = ''.join(
            ' ' if (ord(ch) < 32 or ord(ch) == 127) else ch
            for ch in str(msg)
        )
        line = '%s %s\n' % (datetime.now(), safe_msg)
        with self._lock:
            print(line, end='')
            try:
                parent = os.path.dirname(self.path)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
                fd = os.open(self.path, flags, 0o600)
                try:
                    f = os.fdopen(fd, 'a', encoding='utf-8')
                except Exception:
                    os.close(fd)
                    raise
                with f:
                    f.write(line)
                restrict_file_permissions(self.path)
            except OSError:
                pass
