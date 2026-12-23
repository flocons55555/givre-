"""Accès à Windows : disques, corbeille, attributs de fichiers."""

import ctypes
import os
import shutil
import stat
import subprocess
from ctypes import wintypes

REPARSE = 0x400
HIDDEN_SYSTEM = 0x2 | 0x4
# Fichier « en ligne uniquement » (OneDrive, Google Drive) : le lire le téléchargerait.
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000

DRIVE_FIXED = 3
FO_DELETE = 3
# ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI | WANTNUKEWARNING
# WANTNUKEWARNING : Windows prévient si l'élément ne tient pas dans la corbeille.
RECYCLE_FLAGS = 0x40 | 0x10 | 0x4 | 0x400 | 0x4000


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", ctypes.c_void_p),
        ("pTo", ctypes.c_void_p),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


class SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("i64Size", ctypes.c_int64),
        ("i64NumItems", ctypes.c_int64),
    ]


def long_path(path):
    """Préfixe qui lève la limite de 260 caractères."""
    path = os.path.abspath(path)
    if path.startswith("\\\\"):
        return path
    return "\\\\?\\" + path


def list_drives():
    """Disques internes, sans les lecteurs virtuels ni les doublons (subst)."""
    kernel32 = ctypes.windll.kernel32
    mask = kernel32.GetLogicalDrives()
    drives, seen = [], set()
    for index in range(26):
        if not mask >> index & 1:
            continue
        root = f"{chr(65 + index)}:\\"
        if kernel32.GetDriveTypeW(root) != DRIVE_FIXED:
            continue
        label = ctypes.create_unicode_buffer(261)
        serial = wintypes.DWORD()
        if not kernel32.GetVolumeInformationW(
            root, label, 261, ctypes.byref(serial), None, None, None, 0
        ):
            continue
        if serial.value in seen or "google drive" in label.value.lower():
            continue
        seen.add(serial.value)
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        drives.append({
            "root": root, "label": label.value,
            "total": usage.total, "used": usage.used, "free": usage.free,
        })
    return drives


def recycle(path):
    """Envoie un dossier ou un fichier à la corbeille. Lève OSError en cas d'échec."""
    if len(path) >= 259:
        raise OSError("Chemin trop long pour la corbeille de Windows.")
    source = ctypes.create_unicode_buffer(path + "\0")
    operation = SHFILEOPSTRUCTW(
        wFunc=FO_DELETE, pFrom=ctypes.addressof(source), fFlags=RECYCLE_FLAGS
    )
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    if operation.fAnyOperationsAborted:
        raise OSError("Suppression annulée.")
    if code:
        raise OSError(f"Windows a refusé la suppression (code {code}).")
    if os.path.lexists(path):
        raise OSError("L'élément est toujours présent, il est peut-être utilisé.")


def delete_forever(path):
    """Supprime un dossier ou un fichier sans passer par la corbeille."""
    if os.path.isfile(path):
        os.chmod(long_path(path), stat.S_IWRITE)
        os.remove(long_path(path))
        return
    failures = []

    def retry_writable(function, target, error):
        try:
            os.chmod(target, stat.S_IWRITE)
            function(target)
        except OSError:
            failures.append(target)

    shutil.rmtree(long_path(path), onexc=retry_writable)
    if os.path.lexists(path):
        raise OSError(f"Suppression partielle : {len(failures)} élément(s) utilisés ou protégés.")


def recycle_bin_info():
    info = SHQUERYRBINFO(cbSize=ctypes.sizeof(SHQUERYRBINFO))
    if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)):
        return 0, 0
    return info.i64Size, info.i64NumItems


def empty_recycle_bin():
    # Sans confirmation, sans fenêtre, sans son : Givre demande déjà confirmation.
    code = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x1 | 0x2 | 0x4)
    if code and recycle_bin_info()[1]:
        raise OSError("Windows n'a pas pu vider la corbeille.")


def running_processes():
    """Noms des programmes ouverts, ou None si Windows ne répond pas."""
    try:
        output = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"], capture_output=True, timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW, check=True,
        ).stdout.decode("mbcs", "replace")
    except (OSError, subprocess.SubprocessError):
        return None
    return {line.split('","')[0].strip('"').lower() for line in output.splitlines() if line}
