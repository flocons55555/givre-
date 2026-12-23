"""Parcours des disques et recherche de dossiers identiques."""

import hashlib
import os
from collections import defaultdict

from givre import winfs

MIN_DUPLICATE_SIZE = 100 * 1024
SAMPLE = 64 * 1024

# Un dossier qui contient l'un de ces éléments forme un tout : en retirer
# un sous-dossier « en double » casserait le projet ou le programme.
PROJECT_FILES = {
    "package.json", "pyproject.toml", "setup.py", "requirements.txt", "cargo.toml",
    "go.mod", "pom.xml", "build.gradle", "composer.json", "cmakelists.txt", "makefile",
}
PROJECT_SUFFIXES = (".sln", ".csproj", ".uproject", ".dll")
WHOLE_NAMES = {".git", "node_modules", ".venv", "venv", "site-packages", "__pycache__"}


class Cancelled(Exception):
    pass


class Node:
    __slots__ = (
        "id", "name", "parent", "dirs", "files", "size", "count", "locked", "container",
        "whole", "inner", "program", "incomplete", "has_locked", "removed", "sig",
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
        self.incomplete = self.has_locked = self.removed = False
        self.sig = None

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
                    node.files.append((entry.name, info.st_size))
                    names.append(entry.name.lower())
    except OSError:
        node.incomplete = True
    if not node.container:
        node.program = any(n.endswith(".exe") for n in names) and any(n.endswith(".dll") for n in names)
        node.whole = node.name.lower() in WHOLE_NAMES or ".git" in names or _marks_project(names)
    for child in node.dirs:
        child.inner = not child.container and (node.whole or node.inner)
        stack.append((child, os.path.join(path, child.name)))


def hash_file(path, full=True):
    digest = hashlib.blake2b(digest_size=20)
    with open(winfs.long_path(path), "rb", buffering=0) as stream:
        if full:
            while chunk := stream.read(1 << 20):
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
