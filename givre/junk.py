"""Caches connus, que les applications recréent toutes seules."""

import glob
import os
import stat
import time
from dataclasses import dataclass

from givre import winfs
from givre.protect import norm

DAY = 24 * 3600
CHROMIUM = ("Cache", "Code Cache", "GPUCache")


@dataclass(frozen=True)
class Junk:
    id: str
    label: str
    detail: str
    patterns: tuple
    process: str = ""
    min_age: int = 0


def _browser(id_, label, folder, process):
    patterns = tuple(f"{folder}\\{profile}\\{c}" for profile in ("Default", "Profile *") for c in CHROMIUM)
    return Junk(id_, label, "Pages et images en cache. Mots de passe et historique conservés.", patterns, process)


def _electron(id_, label, folder, process, extra=()):
    return Junk(id_, label, "Cache de l'application. Compte et réglages conservés.",
                tuple(f"{folder}\\{c}" for c in CHROMIUM + tuple(extra)), process)


def catalogue(env=None):
    env = os.environ if env is None else env
    local, roaming = env.get("LOCALAPPDATA"), env.get("APPDATA")
    if not local or not roaming:
        return []
    return [
        Junk("temp", "Fichiers temporaires", "Fichiers de plus de 24 heures laissés par les applications.",
             (f"{local}\\Temp",), min_age=DAY),
        _browser("chrome", "Cache de Chrome", f"{local}\\Google\\Chrome\\User Data", "chrome.exe"),
        _browser("edge", "Cache d'Edge", f"{local}\\Microsoft\\Edge\\User Data", "msedge.exe"),
        _browser("brave", "Cache de Brave", f"{local}\\BraveSoftware\\Brave-Browser\\User Data", "brave.exe"),
        Junk("firefox", "Cache de Firefox", "Pages et images en cache. Mots de passe et historique conservés.",
             (f"{local}\\Mozilla\\Firefox\\Profiles\\*\\cache2",), "firefox.exe"),
        _electron("discord", "Cache de Discord", f"{roaming}\\discord", "discord.exe"),
        _electron("slack", "Cache de Slack", f"{roaming}\\Slack", "slack.exe"),
        _electron("vscode", "Cache de VS Code", f"{roaming}\\Code", "code.exe", ("CachedData", "CachedExtensionVSIXs")),
        Junk("npm", "Cache npm", "Paquets JavaScript, retéléchargés si besoin.", (f"{local}\\npm-cache\\_cacache",)),
        Junk("pip", "Cache pip", "Paquets Python, retéléchargés si besoin.", (f"{local}\\pip\\cache",)),
        Junk("yarn", "Cache Yarn", "Paquets JavaScript, retéléchargés si besoin.", (f"{local}\\Yarn\\Cache",)),
        Junk("nuget", "Cache NuGet", "Paquets .NET, retéléchargés si besoin.", (f"{local}\\NuGet\\v3-cache",)),
        Junk("shaders", "Cache graphique", "Shaders recalculés au prochain lancement des jeux.",
             (f"{local}\\NVIDIA\\DXCache", f"{local}\\NVIDIA\\GLCache", f"{local}\\AMD\\DxCache", f"{local}\\D3DSCache")),
        Junk("crash", "Rapports de plantage", "Copies de la mémoire prises quand une application plante.",
             (f"{local}\\CrashDumps", f"{local}\\Microsoft\\Windows\\WER\\ReportArchive",
              f"{local}\\Microsoft\\Windows\\WER\\ReportQueue")),
    ]


def folders(junk):
    """Dossiers réels de la catégorie. Un chemin qui passe par un lien est ignoré."""
    for pattern in junk.patterns:
        for path in glob.glob(pattern):
            if os.path.isdir(path) and norm(os.path.realpath(path)) == norm(path):
                yield path


def _old_enough(info, limit):
    return max(info.st_mtime, info.st_birthtime) <= limit


def _walk(path, limit, remove, totals, cancelled):
    """Compte, et supprime si demandé. Renvoie True si le dossier est vidé."""
    empty = True
    try:
        entries = list(os.scandir(path))
    except OSError:
        return False
    for entry in entries:
        if cancelled():
            return False
        try:
            info = entry.stat(follow_symlinks=False)
            if entry.is_symlink() or entry.is_junction():
                empty = False
            elif entry.is_dir(follow_symlinks=False):
                cleared = _walk(entry.path, limit, remove, totals, cancelled)
                if remove and cleared and info.st_birthtime <= limit:
                    os.rmdir(entry.path)
                else:
                    empty = False
            elif not _old_enough(info, limit):
                empty = False
            else:
                if remove:
                    if info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                        os.chmod(entry.path, stat.S_IWRITE)
                    os.unlink(entry.path)
                totals[0] += info.st_size
                totals[1] += 1
        except OSError:
            empty = False
            totals[2] += 1
    return empty


def _run(junk, remove, cancelled):
    limit = time.time() - junk.min_age
    totals = [0, 0, 0]
    for path in folders(junk):
        _walk(winfs.long_path(path), limit, remove, totals, cancelled)
    return totals


def measure(junk, cancelled=lambda: False):
    size, count, _ = _run(junk, False, cancelled)
    return size, count


def clean(junk, cancelled=lambda: False):
    """Renvoie (octets libérés, fichiers supprimés, fichiers ignorés car utilisés)."""
    return tuple(_run(junk, True, cancelled))
