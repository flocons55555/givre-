"""Fenêtre de Givre."""

import atexit
import os
import shutil
import sys
import tempfile

import webview

from givre import winfs
from givre.protect import Guard
from givre.service import Service

NEEDED_SPACE = 300 * 1024 * 1024


class Api:
    """Fonctions visibles depuis l'interface."""

    def __init__(self, service):
        self._service = service

    def drives(self):
        return self._service.drives()

    def status(self):
        return self._service.status()

    def scan(self, roots):
        return self._service.start_scan(roots)

    def cancel(self):
        self._service.cancel()

    def junk(self):
        return self._service.junk_items()

    def duplicates(self):
        return self._service.duplicate_groups()

    def files(self):
        return self._service.file_groups()

    def children(self, node_id=None):
        return self._service.children(node_id)

    def reveal(self, node_id):
        self._service.reveal(node_id)

    def reveal_file(self, twin_id):
        self._service.reveal_file(twin_id)

    def remove(self, kind, ids, forever=False):
        return self._service.delete(kind, ids, bool(forever))


def app_folder():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def browser_storage():
    """Dossier de travail de WebView2, sur un disque qui a encore de la place.

    Un nettoyeur doit démarrer même quand C: est plein.
    """
    drives = sorted(winfs.list_drives(), key=lambda d: d["free"], reverse=True)
    for parent in (tempfile.gettempdir() if _has_temp() else None, app_folder(), *(d["root"] for d in drives)):
        try:
            if parent and shutil.disk_usage(parent).free >= NEEDED_SPACE:
                folder = tempfile.mkdtemp(prefix="givre-", dir=parent)
                atexit.register(shutil.rmtree, folder, ignore_errors=True)
                return folder
        except OSError:
            continue
    return None


def _has_temp():
    try:
        return bool(tempfile.gettempdir())
    except OSError:
        return False


def unblock_libraries(folder):
    """Retire la marque « venu d'Internet » des bibliothèques livrées avec Givre.

    L'Explorateur la pose sur chaque fichier extrait d'un zip téléchargé, et .NET
    refuse de charger une bibliothèque marquée : la fenêtre ne s'ouvrirait pas.
    """
    for parent, _, names in os.walk(folder):
        for name in names:
            if name.lower().endswith(".dll"):
                try:
                    os.remove(os.path.join(parent, name) + ":Zone.Identifier")
                except OSError:
                    pass


def main():
    if getattr(sys, "frozen", False):
        unblock_libraries(sys._MEIPASS)
    storage = browser_storage()
    service = Service(Guard(app_dir=app_folder()))
    page = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "index.html")
    webview.create_window("Givre", page, js_api=Api(service), width=1180, height=780,
                          min_size=(900, 620), background_color="#0A3440")
    webview.start(private_mode=True, storage_path=storage)
