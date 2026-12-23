"""Parcours des disques et recherche de dossiers et de fichiers identiques."""

import hashlib
import os
from collections import defaultdict

from givre import winfs

MIN_DUPLICATE_SIZE = 100 * 1024
MIN_FILE_SIZE = 1024 * 1024
SAMPLE = 64 * 1024

# Un dossier qui contient l'un de ces éléments forme un tout : en retirer
# un sous-dossier « en double » casserait le projet ou le programme.
PROJECT_FILES = {
    "package.json", "pyproject.toml", "setup.py", "requirements.txt", "cargo.toml",
    "go.mod", "pom.xml", "build.gradle", "composer.json", "cmakelists.txt", "makefile",
}
PROJECT_SUFFIXES = (".sln", ".csproj", ".uproject", ".dll")
# Créé par Epic Games à la racine de chaque jeu.
WHOLE_MARKERS = {".git", ".egstore"}
WHOLE_NAMES = {".git", "node_modules", ".venv", "venv", "site-packages", "__pycache__"}


class Cancelled(Exception):
    pass


class Node:
    __slots__ = (
        "id", "name", "parent", "dirs", "files", "size", "count", "locked", "container",
        "whole", "inner", "program", "incomplete", "has_locked", "removed", "sig", "unreadable", "apart",
    )

    def __init__(self, name, parent):
        self.id = 0
        self.name = name
        self.parent = parent
        self.dirs = []
        self.files = []
        self.size = self.count = 0
        self.locked = None
        self.container = self.whole = self.inner = self.program = False
        self.incomplete = self.has_locked = self.removed = self.apart = False
        self.sig = None
        self.unreadable = None  # Noms des fichiers à ne pas lire : en ligne, ou réservés à Windows.

    @property
    def path(self):
        parts, node = [], self
        while node:
            parts.append(node.name)
            node = node.parent
        return os.path.join(*reversed(parts))

    @property
    def gone(self):
        node = self
        while node:
            if node.removed:
                return True
            node = node.parent
        return False

    @property
    def selectable(self):
        return not (self.locked or self.container or self.has_locked)


class Twin:
    """Fichier qui existe en plusieurs exemplaires."""
    __slots__ = ("id", "name", "parent", "size", "removed")

    def __init__(self, name, parent, size):
        self.id = 0
        self.name = name
        self.parent = parent
        self.size = size
        self.removed = False

    @property
    def path(self):
        return os.path.join(self.parent.path, self.name)

    @property
    def gone(self):
        return self.removed or self.parent.gone


def _marks_project(names):
    return any(n in PROJECT_FILES or n.endswith(PROJECT_SUFFIXES) for n in names)


def scan(roots, guard, tick=lambda count, path: None, cancelled=lambda: False):
    """Renvoie (racines, tous les dossiers, parents avant enfants)."""
    nodes, tops, total = [], [], 0
    for root in roots:
        top = Node(os.path.abspath(root), None)
        top.container = True
        tops.append(top)
        stack = [(top, top.name)]
        while stack:
            if cancelled():
                raise Cancelled
            node, path = stack.pop()
            node.id = len(nodes)
            nodes.append(node)
            if node.locked:
                continue
            _read_folder(node, path, guard, stack)
            total += len(node.files)
            if not node.id % 200:
                tick(total, path)
    for node in reversed(nodes):
        node.size += sum(size for _, size in node.files)
        node.count += len(node.files)
        parent = node.parent
        if parent:
            parent.size += node.size
            parent.count += node.count
            parent.incomplete |= node.incomplete
            parent.has_locked |= bool(node.locked) or node.has_locked or node.container
            parent.program |= node.program and not parent.container
    tick(total, "")
    return tops, nodes


def _read_folder(node, path, guard, stack):
    names = []
    try:
        with os.scandir(winfs.long_path(path)) as entries:
            for entry in entries:
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    node.incomplete = True
                    continue
                attributes = info.st_file_attributes
                # Liens et jonctions ne sont jamais suivis. Les fichiers OneDrive
                # sont aussi des points d'analyse, mais restent de vrais fichiers.
                if entry.is_symlink() or entry.is_junction():
                    node.incomplete = True
                elif entry.is_dir(follow_symlinks=False):
                    child = Node(entry.name, node)
                    child_path = os.path.join(path, entry.name)
                    child.locked = guard.lock_reason(child_path)
                    if attributes & winfs.HIDDEN_SYSTEM == winfs.HIDDEN_SYSTEM:
                        child.locked = child.locked or "Windows"
                    child.container = guard.is_container(child_path)
                    node.dirs.append(child)
                    names.append(entry.name.lower())
                else:
                    if attributes & winfs.CLOUD_ONLY:
                        node.incomplete = True
                    if attributes & winfs.CLOUD_ONLY or attributes & winfs.HIDDEN_SYSTEM == winfs.HIDDEN_SYSTEM:
                        node.unreadable = (node.unreadable or set()) | {entry.name}
                    node.files.append((entry.name, info.st_size))
                    names.append(entry.name.lower())
    except OSError:
        node.incomplete = True
    if not node.container:
        node.program = any(n.endswith(".exe") for n in names) and any(n.endswith(".dll") for n in names)
        node.whole = node.name.lower() in WHOLE_NAMES or not WHOLE_MARKERS.isdisjoint(names) or _marks_project(names)
        # Jeu, programme ou profil de navigateur : ses fichiers vont ensemble.
        node.apart |= node.whole or "local state" in names or any(n.endswith(".exe") for n in names)
    for child in node.dirs:
        child.apart = not child.container and node.apart
        child.inner = not child.container and (node.whole or node.inner)
        stack.append((child, os.path.join(path, child.name)))


def hash_file(path, full=True, cancelled=lambda: False):
    digest = hashlib.blake2b(digest_size=20)
    with open(winfs.long_path(path), "rb", buffering=0) as stream:
        if full:
            while chunk := stream.read(1 << 20):
                if cancelled():
                    raise Cancelled
                digest.update(chunk)
        else:
            digest.update(stream.read(SAMPLE))
            size = os.fstat(stream.fileno()).st_size
            if size > SAMPLE:
                stream.seek(max(SAMPLE, size - SAMPLE))
                digest.update(stream.read(SAMPLE))
    return digest.digest()


def _combine(files, folders):
    """Empreinte d'un dossier, à partir de (nom, empreinte) triés."""
    digest = hashlib.blake2b(digest_size=20)
    for kind, items in ((b"F", files), (b"D", folders)):
        for name, value in sorted(items):
            raw = name.encode("utf-8", "surrogatepass")
            digest.update(kind + len(raw).to_bytes(4, "big") + raw + len(value).to_bytes(2, "big") + value)
    return digest.digest()


def _groups(pairs):
    found = defaultdict(list)
    for node, signature in pairs:
        if signature is not None:
            found[signature].append(node)
    return [group for group in found.values() if len(group) > 1]


def find_duplicates(nodes, tick=lambda done, total: None, cancelled=lambda: False,
                    min_size=MIN_DUPLICATE_SIZE):
    """Groupes de dossiers dont tous les fichiers sont identiques (empreinte BLAKE2b).

    Trois passes, de la moins chère à la plus chère : noms et tailles,
    début et fin des fichiers, puis contenu entier.
    """
    for node in reversed(nodes):
        if node.incomplete or node.locked or node.has_locked:
            node.sig = None
        else:
            node.sig = _combine(
                [(n.lower(), str(s).encode()) for n, s in node.files],
                [(d.name.lower(), d.sig) for d in node.dirs],
            )
    groups = _groups(
        (n, n.sig) for n in nodes
        if n.selectable and not n.inner and n.size >= min_size
    )
    for full in (False, True):
        candidates = [node for group in groups for node in group]
        # Les dossiers de tête seulement, pour ne pas compter deux fois les octets.
        chosen = set(candidates)
        total = sum(_read_cost(n, full) for n in candidates if not _has_ancestor(n, chosen))
        memo, done = {}, 0

        def signature(node):
            nonlocal done
            if node in memo:
                return memo[node]
            if cancelled():
                raise Cancelled
            base, files, result = node.path, [], None
            try:
                for name, size in node.files:
                    if cancelled():
                        raise Cancelled
                    files.append((name.lower(), hash_file(os.path.join(base, name), full)))
                    done += size if full else min(size, 2 * SAMPLE)
                    tick(done, total)
                folders = [(d.name.lower(), signature(d)) for d in node.dirs]
                if all(value for _, value in folders):
                    result = _combine(files, folders)
            except OSError:
                pass
            memo[node] = result
            return result

        # Le regroupement reste borné au groupe précédent : tailles déjà égales.
        groups = [
            smaller for group in groups
            for smaller in _groups((n, signature(n)) for n in group)
        ]
    return sorted(_largest_only(groups), key=lambda g: g[0].size * (len(g) - 1), reverse=True)


def find_duplicate_files(nodes, folder_groups=(), tick=lambda done, total: None,
                         cancelled=lambda: False, min_size=MIN_FILE_SIZE):
    """Groupes de fichiers au contenu identique, quel que soit leur nom.

    Les fichiers d'un projet ou d'un programme sont écartés : chacun a besoin du sien.
    """
    groups = _groups(
        (Twin(name, node, size), size)
        for node in nodes if not (node.locked or node.apart)
        for name, size in node.files
        if size >= min_size and name not in (node.unreadable or ())
    )
    groups = [group for group in map(_distinct, groups) if len(group) > 1]
    for full in (False, True):
        total = sum(t.size if full else 2 * SAMPLE for group in groups for t in group)
        done, smaller = 0, []
        for group in groups:
            pairs = []
            for twin in group:
                if cancelled():
                    raise Cancelled
                try:
                    pairs.append((twin, hash_file(twin.path, full, cancelled)))
                except OSError:
                    pass
                done += twin.size if full else 2 * SAMPLE
                tick(done, total)
            smaller += _groups(pairs)
        groups = smaller
    owner = {node: index for index, group in enumerate(folder_groups) for node in group}
    groups = [group for group in groups if not _covered(group, owner)]
    return sorted(groups, key=lambda g: g[0].size * (len(g) - 1), reverse=True)


def _distinct(group):
    """Retire les liens physiques : plusieurs noms, mais une seule fois la place."""
    found = {}
    for twin in group:
        try:
            info = os.stat(winfs.long_path(twin.path))
        except OSError:
            continue
        found.setdefault((info.st_dev, info.st_ino), twin)
    return list(found.values())


def _covered(group, owner):
    """Vrai si ces fichiers sont déjà proposés avec leurs dossiers en double."""
    folders = set()
    for twin in group:
        node = twin.parent
        while node and node not in owner:
            node = node.parent
        folders.add(node)
    return None not in folders and len(folders) == len(group) and len({owner[f] for f in folders}) == 1


def _read_cost(node, full):
    if full:
        return node.size
    return sum(min(s, 2 * SAMPLE) for _, s in node.files) + sum(_read_cost(d, full) for d in node.dirs)


def _has_ancestor(node, chosen):
    parent = node.parent
    while parent:
        if parent in chosen:
            return True
        parent = parent.parent
    return False


def _largest_only(groups):
    """Retire les sous-dossiers déjà couverts par des parents identiques."""
    owner = {node: index for index, group in enumerate(groups) for node in group}
    kept = []
    for group in groups:
        parents = {node.parent for node in group}
        owners = {owner.get(parent) for parent in parents}
        if len(parents) == len(group) and len(owners) == 1 and None not in owners:
            continue
        kept.append(group)
    return kept


def fingerprint(path):
    """Empreinte complète relue sur le disque, ou None si un élément est illisible."""
    files, folders = [], []
    try:
        with os.scandir(winfs.long_path(path)) as entries:
            for entry in entries:
                if entry.is_symlink() or entry.is_junction():
                    return None
                child = os.path.join(path, entry.name)
                if entry.is_dir(follow_symlinks=False):
                    value = fingerprint(child)
                    if value is None:
                        return None
                    folders.append((entry.name.lower(), value))
                elif entry.stat(follow_symlinks=False).st_file_attributes & winfs.CLOUD_ONLY:
                    return None
                else:
                    files.append((entry.name.lower(), hash_file(child)))
    except OSError:
        return None
    return _combine(files, folders)
