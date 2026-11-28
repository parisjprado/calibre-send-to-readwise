__license__ = 'GPL v3'

from qt.core import QApplication, QMenu, QPalette

from calibre.gui2.actions import InterfaceAction
from calibre_plugins.send_to_readwise.main import MainDialog


class InterfacePlugin(InterfaceAction):
    name = 'Send to Readwise'

    # Empty tuple registers the action in Calibre's Shortcuts settings with no default keybinding
    action_spec = (
        'Send to Readwise',
        None,
        'Upload your books to Readwise Books',
        (),
    )

    def genesis(self):
        self.menu = QMenu(self.gui)
        self.sync_selected_action = self.create_menu_action(
            self.menu,
            'upload_selected',
            'Upload selected books',
            shortcut=False,
            triggered=self.sync_selected,
        )
        self.sync_all_action = self.create_menu_action(
            self.menu,
            'upload_all',
            'Upload all books',
            shortcut=False,
            triggered=self.sync_all,
        )
        self.menu.addSeparator()
        self.configure_action = self.create_menu_action(
            self.menu,
            'configure',
            'Configure...',
            shortcut=False,
            triggered=self.show_configuration,
        )
        self.menu.aboutToShow.connect(self.update_menu)

        self.qaction.setMenu(self.menu)
        self.qaction.triggered.connect(self.sync_selected)

        self.update_icon()
        app = QApplication.instance()
        if app is not None and hasattr(app, 'palette_changed'):
            app.palette_changed.connect(self.update_icon)

    def _is_dark_theme(self):
        app = QApplication.instance()
        if app is not None:
            if hasattr(app, 'is_dark_theme'):
                try:
                    val = app.is_dark_theme
                    return bool(val() if callable(val) else val)
                except Exception:
                    pass
            try:
                return app.palette().color(QPalette.ColorRole.Window).lightness() < 128
            except Exception:
                pass
        return False

    def _load_icon(self):
        icon_name = (
            'images/icon-for-dark-theme.png'
            if self._is_dark_theme()
            else 'images/icon.png'
        )
        return get_icons(icon_name, 'Send to Readwise')

    def update_icon(self):
        icon = self._load_icon()
        self.qaction.setIcon(icon)
        if hasattr(self, 'menuless_qaction') and self.menuless_qaction is not None:
            self.menuless_qaction.setIcon(icon)
        dialog = getattr(self, '_dialog', None)
        if dialog is not None and dialog.isVisible():
            dialog.setWindowIcon(icon)

    def _get_selected_book_ids(self):
        if hasattr(self.gui.library_view, 'get_selected_ids'):
            return list(self.gui.library_view.get_selected_ids())
        rows = self.gui.library_view.selectionModel().selectedRows()
        model = self.gui.library_view.model()
        return [model.id(row) for row in rows if model.id(row) is not None]

    def sync_all(self):
        self.show_dialog(is_sync_selected=False)

    def sync_selected(self):
        self.show_dialog(is_sync_selected=True)

    def show_configuration(self):
        base_plugin_object = self.interface_action_base_plugin
        if base_plugin_object is None:
            return
        base_plugin_object.do_user_config(parent=self.gui)

    def show_dialog(self, is_sync_selected=True):
        existing = getattr(self, '_dialog', None)
        if existing is not None and existing.isVisible():
            if existing.sync.in_progress:
                existing.raise_()
                existing.activateWindow()
                return
            existing.close()

        base_plugin_object = self.interface_action_base_plugin
        if base_plugin_object is None:
            return
        do_user_config = base_plugin_object.do_user_config

        selected_book_ids = self._get_selected_book_ids()

        self._dialog = MainDialog(
            self.gui,
            self.qaction.icon(),
            do_user_config,
            selected_book_ids,
            is_sync_selected,
        )
        self._dialog.show()

    def update_menu(self):
        self.sync_selected_action.setEnabled(len(self._get_selected_book_ids()) > 0)

    def apply_settings(self):
        dialog = getattr(self, '_dialog', None)
        if dialog is not None and dialog.isVisible():
            dialog.sync.apply_config()

    def shutting_down(self):
        dialog = getattr(self, '_dialog', None)
        if dialog is not None:
            if dialog.sync.in_progress:
                dialog.sync.cancel()
            dialog.sync._stop_previous_thread()
            dialog.close()
        return True
