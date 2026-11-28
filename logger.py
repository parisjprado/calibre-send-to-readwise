__license__ = 'GPL v3'

from datetime import datetime

from calibre_plugins.send_to_readwise.config import prefs


class Logger:
    def __init__(self, path):
        self.path = path

    def info(self, msg):
        if prefs['debug']:
            line = '%s %s\n' % (datetime.now(), msg)
            print(line, end='')
            try:
                with open(self.path, 'a', encoding='utf-8') as f:
                    f.write(line)
            except OSError:
                pass
