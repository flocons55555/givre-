"""État de l'application. L'interface ne transmet que des identifiants, jamais de chemins."""

import os
import subprocess
import threading

from givre import junk, scanner, winfs

MAX_CHILDREN = 400
MAX_GROUPS = 400


class Service:
    def __init__(self, guard, catalogue=None, drives=winfs.list_drives):
        self._guard = guard
        self._catalogue = junk.catalogue() if catalogue is None else catalogue
        self._list_drives = drives
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._reset()

    def _reset(self):
        self._phase = "idle"
        self._message = ""
        self._progress = None
        self._files = 0
        self._error = ""
        self._tops, self._nodes, self._groups = [], [], []
        self._twins, self._twin_groups = [], []
        self._junk_sizes = {}
        self._ready = []

    # Lecture

    def drives(self):
        return self._list_drives()

    def status(self):
        return {
            "phase": self._phase, "message": self._message, "progress": self._progress,
            "files": self._files, "error": self._error, "ready": list(self._ready),
        }

    def junk_items(self):
        running = winfs.running_processes()
        items = []
        for item in self._catalogue:
            size, count = self._junk_sizes.get(item.id, (0, 0))
            if count:
                is_open = bool(item.process) and (running is None or item.process in running)
                items.append({"id": item.id, "label": item.label, "detail": item.detail,
                              "size": size, "count": count, "open": is_open})
        items.sort(key=lambda i: i["size"], reverse=True)
        size, count = winfs.recycle_bin_info()
        if count:
            items.append({"id": "bin", "label": "Corbeille", "size": size, "count": count, "open": False,
                          "detail": "Vider la corbeille est définitif. Vérifiez son contenu avant."})
        return items

    def duplicate_groups(self):
        result = []
        for index, group in enumerate(self._groups):
            alive = [n for n in group if not n.gone]
            # Un dossier dont on a retiré un fichier n'est plus identique aux autres.
            largest = max((n.size for n in alive), default=0)
            alive = [n for n in alive if n.size == largest]
            if len(alive) > 1:
                result.append({"id": index, "size": alive[0].size, "count": alive[0].count,
                               "items": [self._describe(n) for n in alive]})
            if len(result) == MAX_GROUPS:
                break
        return result

    def file_groups(self):
        result = []
        for index, group in enumerate(self._twin_groups):
            alive = [t for t in group if not t.gone]
            if len(alive) > 1:
                items = [{"id": t.id, "name": t.name, "path": t.path, "size": t.size,
                          "program": False, "cloud": self._guard.is_cloud(t.path)} for t in alive]
                result.append({"id": index, "size": alive[0].size, "items": items})
            if len(result) == MAX_GROUPS:
                break
        return result

    def children(self, node_id=None):
        """Contenu d'un dossier, du plus lourd au plus léger."""
        if node_id is None:
            nodes, trail = self._tops, []
        else:
            node = self._nodes[node_id]
            nodes, trail = node.dirs, []
            while node:
                trail.insert(0, {"id": node.id, "name": node.name})
                node = node.parent
        alive = sorted((n for n in nodes if not n.removed), key=lambda n: n.size, reverse=True)
        return {"trail": trail, "hidden": max(0, len(alive) - MAX_CHILDREN),
                "items": [self._describe(n) for n in alive[:MAX_CHILDREN]]}

    def _describe(self, node):
        path = node.path
        return {"id": node.id, "name": node.name, "path": path, "size": node.size, "count": node.count,
                "locked": node.locked, "selectable": node.selectable, "folders": len(node.dirs),
                "program": node.program, "cloud": self._guard.is_cloud(path)}

    def reveal(self, node_id):
        path = self._nodes[node_id].path
        if os.path.isdir(path):
            os.startfile(path)

    def reveal_file(self, twin_id):
        """Ouvre l'Explorateur sur le fichier, sans l'exécuter."""
        path = self._twins[twin_id].path
        if os.path.isfile(path):
            subprocess.Popen(f'explorer /select,"{path}"')

    # Analyse

    def start_scan(self, roots):
        known = {d["root"] for d in self._list_drives()}
        roots = [r for r in roots if r in known]
        if not roots or not self._lock.acquire(blocking=False):
            return False
        self._reset()
        self._cancel.clear()
        self._phase = "junk"
        threading.Thread(target=self._scan, args=(roots,), daemon=True).start()
        return True

    def cancel(self):
        self._cancel.set()

    def _scan(self, roots):
        try:
            for item in self._catalogue:
                self._message = item.label
                self._junk_sizes[item.id] = junk.measure(item, self._cancel.is_set)
            self._ready.append("junk")
            self._phase = "files"
            self._tops, self._nodes = scanner.scan(roots, self._guard, self._tick_files, self._cancel.is_set)
            self._ready.append("folders")
            self._phase, self._message, self._progress = "duplicates", "", 0
            self._groups = scanner.find_duplicates(self._nodes, self._tick_hash, self._cancel.is_set)
            self._ready.append("duplicates")
            self._phase, self._progress = "compare", 0
            self._set_twins(scanner.find_duplicate_files(
                self._nodes, self._groups, self._tick_hash, self._cancel.is_set))
            self._ready.append("files")
            self._phase = "done"
        except scanner.Cancelled:
            self._phase = "cancelled"
        except Exception as error:  # Un fil ne doit pas mourir sans le dire à l'écran.
            self._phase, self._error = "error", f"{type(error).__name__} : {error}"
        finally:
            self._message, self._progress = "", None
            self._lock.release()

    def _set_twins(self, groups):
        self._twin_groups = groups
        self._twins = [twin for group in groups for twin in group]
        for index, twin in enumerate(self._twins):
            twin.id = index

    def _tick_files(self, count, path):
        self._files, self._message = count, path

    def _tick_hash(self, done, total):
        self._progress = min(1, done / total) if total else 1

    # Suppression

    def delete(self, kind, ids, forever=False):
        """Supprime la sélection, un élément à la fois, en revérifiant chacun."""
        if kind not in ("junk", "duplicates", "files", "folders"):
            raise ValueError(kind)
        if not self._lock.acquire(blocking=False):
            return {"deleted": 0, "size": 0, "errors": [{"name": "Givre", "reason": "Une opération est déjà en cours."}]}
        previous, self._phase = self._phase, "deleting"
        self._cancel.clear()
        report = {"deleted": 0, "size": 0, "skipped": 0, "errors": []}
        try:
            for position, item in enumerate(ids):
                if self._cancel.is_set():
                    break
                self._progress = position / len(ids)
                name = str(item)
                try:
                    if kind == "junk":
                        name, size = self._delete_junk(item, report)
                    elif kind == "files":
                        twin = self._twins[item]
                        name, size = twin.path, twin.size
                        self._message = name
                        self._delete_file(twin, forever)
                    else:
                        node = self._nodes[item]
                        name, size = node.path, node.size
                        self._message = name
                        self._delete_folder(node, kind, forever)
                    report["deleted"] += 1
                    report["size"] += size
                except OSError as error:
                    report["errors"].append({"name": name, "reason": error.strerror or str(error)})
        finally:
            self._phase, self._message, self._progress = previous, "", None
            self._lock.release()
        return report

    def _delete_junk(self, item_id, report):
        if item_id == "bin":
            size, _ = winfs.recycle_bin_info()
            winfs.empty_recycle_bin()
            return "Corbeille", size
        item = next((j for j in self._catalogue if j.id == item_id), None)
        if item is None:
            raise OSError("Catégorie inconnue.")
        self._message = item.label
        if item.process:
            running = winfs.running_processes()
            if running is None or item.process in running:
                raise OSError(f"{item.label} : fermez l'application, puis recommencez.")
        size, _, skipped = junk.clean(item, self._cancel.is_set)
        report["skipped"] += skipped
        self._junk_sizes[item.id] = junk.measure(item)
        return item.label, size

    def _delete_folder(self, node, kind, forever):
        if node.gone:
            raise OSError("Le dossier est déjà supprimé.")
        path = node.path
        reason = None if node.selectable else "Ce dossier est protégé ou contient un dossier protégé."
        reason = reason or self._guard.refuse_delete(path)
        if reason:
            raise OSError(reason)
        if kind == "duplicates":
            self._require_other_copy(node)
        (winfs.delete_forever if forever else winfs.recycle)(path)
        self._forget(node)

    def _delete_file(self, twin, forever):
        if twin.gone:
            raise OSError("Le fichier est déjà supprimé.")
        path = twin.path
        reason = self._guard.refuse_delete_file(path)
        if reason:
            raise OSError(reason)
        self._require_other_file(twin)
        (winfs.delete_forever if forever else winfs.recycle)(path)
        twin.removed = True
        twin.parent.files.remove((twin.name, twin.size))
        self._shrink(twin.parent, twin.size, 1)

    def _require_other_file(self, twin):
        """Relit les deux fichiers : une copie identique doit exister à cet instant."""
        group = next(g for g in self._twin_groups if twin in g)
        path = twin.path
        wanted = scanner.hash_file(path)
        for other in group:
            if other is twin or other.gone:
                continue
            try:
                if not os.path.samefile(path, other.path) and scanner.hash_file(other.path) == wanted:
                    return
            except OSError:
                continue
        raise OSError("Aucune autre copie identique n'a été trouvée. Fichier conservé.")

    def _require_other_copy(self, node):
        """Relit les deux dossiers : une copie identique doit exister à cet instant."""
        group = next((g for g in self._groups if node in g), [])
        path = node.path
        wanted = scanner.fingerprint(path)
        for other in group:
            if other is node or other.gone:
                continue
            twin = other.path
            if (wanted and os.path.isdir(twin) and not os.path.samefile(path, twin)
                    and scanner.fingerprint(twin) == wanted):
                return
        raise OSError("Aucune autre copie identique n'a été trouvée. Dossier conservé.")

    def _forget(self, node):
        node.removed = True
        self._shrink(node.parent, node.size, node.count)

    def _shrink(self, node, size, count):
        while node:
            node.size -= size
            node.count -= count
            node = node.parent
