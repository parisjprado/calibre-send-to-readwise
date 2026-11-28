__license__ = 'GPL v3'

from calibre.customize import InterfaceActionBase


class SendToReadwisePlugin(InterfaceActionBase):
    name = 'Send to Readwise'
    description = (
        'Upload DRM-free EPUB eBooks from Calibre directly to Readwise Books, '
        'with support for multiple Readwise accounts.'
    )
    supported_platforms = ['windows', 'osx', 'linux']
    author = 'Paris Prado'
    version = (1, 0, 2)
    minimum_calibre_version = (6, 2, 1)

    actual_plugin = 'calibre_plugins.send_to_readwise.ui:InterfacePlugin'

    def is_customizable(self):
        return True

    def config_widget(self):
        from calibre_plugins.send_to_readwise.config import ConfigWidget
        return ConfigWidget()

    def save_settings(self, config_widget):
        config_widget.save_settings()

        ac = self.actual_plugin_
        if ac is not None:
            ac.apply_settings()
