"""Règles qui décident ce que Givre n'a jamais le droit de supprimer."""

import os
import winreg

WINDOWS = "Windows"
# À la racine de n'importe quel disque.
ROOT_NAMES = {
    "windows": WINDOWS, "windows.old": WINDOWS, "boot": WINDOWS, "efi": WINDOWS,
    "recovery": WINDOWS, "perflogs": WINDOWS, "programdata": WINDOWS,
    "$recycle.bin": WINDOWS, "system volume information": WINDOWS,
    "$winreagent": WINDOWS, "$windows.~bt": WINDOWS, "$windows.~ws": WINDOWS,
    "$sysreset": WINDOWS, "config.msi": WINDOWS, "msocache": WINDOWS,
    "documents and settings": WINDOWS, "onedrivetemp": WINDOWS,
    # Créé par une mise à jour de sécurité : Microsoft demande de le conserver.
    "inetpub": WINDOWS,
    "program files": "Programmes installés", "program files (x86)": "Programmes installés",
}
# À n'importe quel niveau : à désinstaller, pas à effacer.
ANYWHERE_NAMES = {
    "windowsapps": "Applications Microsoft Store", "wpsystem": WINDOWS,
    "xboxgames": "Jeux Xbox", "steamapps": "Jeux Steam",
}
SHELL_FOLDERS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"


def norm(path):
    return os.path.normcase(os.path.abspath(path)).rstrip("\\")


def is_within(path, parent):
    return path == parent or path.startswith(parent + "\\")


def shell_folders():
    """Bureau, Documents, Téléchargements… même s'ils ont été déplacés."""
    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SHELL_FOLDERS) as key:
            for index in range(winreg.QueryInfoKey(key)[1]):
                value = winreg.EnumValue(key, index)[1]
                if isinstance(value, str) and value:
                    found.append(os.path.expandvars(value))
    except OSError:
        pass
    return found


class Guard:
    def __init__(self, home=None, app_dir=None, env=None, folders=None):
        env = os.environ if env is None else env
        self.home = norm(home or os.path.expanduser("~"))
        self.locked = {}
        for name in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
            if env.get(name):
                self.locked[norm(env[name])] = "Programmes installés" if "ProgramFiles" in name or "ProgramW" in name else WINDOWS
        for name in ("APPDATA", "LOCALAPPDATA"):
            if env.get(name):
                self.locked[norm(env[name])] = "Réglages des applications"
        self.locked[self.home + "\\appdata"] = "Réglages des applications"
        if app_dir:
            self.locked[norm(app_dir)] = "Givre"
        self.containers = {self.home, os.path.dirname(self.home)}
        for name in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"):
            self.containers.add(norm(os.path.join(self.home, name)))
        self.containers.update(norm(p) for p in (shell_folders() if folders is None else folders))
        self.cloud = {norm(env[n]) for n in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial") if env.get(n)}
        self.containers |= self.cloud

    def lock_reason(self, path):
        """Raison du verrouillage si le dossier, ou un parent, est protégé."""
        path = norm(path)
        for locked, reason in self.locked.items():
            if is_within(path, locked):
                return reason
        parts = path.split("\\")[1:]
        if parts and parts[0] in ROOT_NAMES:
            return ROOT_NAMES[parts[0]]
        for part in parts:
            if part in ANYWHERE_NAMES:
                return ANYWHERE_NAMES[part]
        if path != self.home and is_within(path, self.home):
            if path[len(self.home) + 1:].startswith("."):
                return "Réglages des applications"
        elif not is_within(self.home, path) and is_within(path, os.path.dirname(self.home)):
            return "Autre compte Windows"
        return None

    def is_container(self, path):
        """Dossier que l'on peut ouvrir dans Givre, mais pas supprimer."""
        path = norm(path)
        return path.endswith(":") or path in self.containers

    def is_cloud(self, path):
        return any(is_within(norm(path), root) for root in self.cloud)

    def refuse_delete(self, path):
        """Dernier contrôle avant suppression d'un dossier. Renvoie la raison du refus, ou None."""
        if not os.path.isdir(path):
            return "Le dossier n'existe plus."
        return self._refuse(path)

    def refuse_delete_file(self, path):
        if not os.path.isfile(path):
            return "Le fichier n'existe plus."
        return self._refuse(path)

    def _refuse(self, path):
        wanted = norm(path)
        # Un lien dans le chemin mènerait ailleurs que là où l'utilisateur croit.
        if norm(os.path.realpath(path)) != wanted:
            return "Le chemin passe par un lien."
        reason = self.lock_reason(path)
        if reason:
            return f"Emplacement protégé : {reason}."
        if self.is_container(path):
            return "Dossier principal de Windows."
        for other in (*self.locked, *self.containers):
            if is_within(other, wanted):
                return "Ce dossier contient un dossier protégé."
        return None
