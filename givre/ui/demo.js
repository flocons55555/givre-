"use strict";
// Données fictives pour travailler l'interface dans un navigateur : index.html?demo

const demoApi = (() => {
  const GB = 1024 ** 3, MB = 1024 ** 2;
  let phase = "idle", ready = [], timers = [];
  const folder = (id, path, size, extra = {}) => ({
    id, path, name: path.split("\\").pop(), size, count: Math.ceil(size / MB / 4), locked: null,
    selectable: true, folders: 3, program: false, cloud: false, ...extra,
  });
  const go = (delay, next, tab) => timers.push(setTimeout(() => { phase = next; if (tab) ready.push(tab); }, delay));
  return {
    drives: async () => [
      { root: "C:\\", label: "", total: 246 * GB, used: 246 * GB, free: 0 },
      { root: "E:\\", label: "Archives", total: 684 * GB, used: 431 * GB, free: 253 * GB },
    ],
    status: async () => ({ phase, ready: [...ready], files: 48213, message: "E:\\Archives\\Photos", progress: 0.4, error: "" }),
    scan: async () => { phase = "junk"; ready = []; go(400, "files", "junk"); go(900, "duplicates", "folders"); go(1500, "compare", "duplicates"); go(2000, "done", "files"); return true; },
    cancel: async () => { timers.forEach(clearTimeout); phase = "cancelled"; },
    junk: async () => [
      { id: "temp", label: "Fichiers temporaires", detail: "Fichiers de plus de 24 heures laissés par les applications.", size: 9.4 * GB, count: 18240, open: false },
      { id: "npm", label: "Cache npm", detail: "Paquets JavaScript, retéléchargés si besoin.", size: 4.1 * GB, count: 90211, open: false },
      { id: "chrome", label: "Cache de Chrome", detail: "Pages et images en cache.", size: 1.8 * GB, count: 6120, open: true },
      { id: "crash", label: "Rapports de plantage", detail: "Copies de la mémoire prises quand une application plante.", size: 640 * MB, count: 12, open: false },
      { id: "bin", label: "Corbeille", detail: "Vider la corbeille est définitif. Vérifiez son contenu avant.", size: 3.2 * GB, count: 87, open: false },
    ],
    duplicates: async () => [
      { id: 0, size: 6.2 * GB, count: 1840, items: [folder(1, "E:\\Archives\\Photos 2024", 6.2 * GB), folder(2, "C:\\Users\\demo\\Desktop\\Photos 2024 - Copie", 6.2 * GB), folder(3, "C:\\Users\\demo\\Downloads\\Photos 2024 (1)", 6.2 * GB)] },
      { id: 1, size: 840 * MB, count: 96, items: [folder(4, "C:\\Users\\demo\\Documents\\Cours", 840 * MB), folder(5, "C:\\Users\\demo\\OneDrive\\Cours", 840 * MB, { cloud: true })] },
    ],
    files: async () => [
      { id: 0, size: 1.4 * GB, items: [folder(0, "E:\\Archives\\Vacances.mp4", 1.4 * GB), folder(1, "C:\\Users\\demo\\Downloads\\Vacances (1).mp4", 1.4 * GB)] },
      { id: 1, size: 323 * MB, items: [folder(2, "C:\\Users\\demo\\Downloads\\installateur.exe", 323 * MB), folder(3, "C:\\Users\\demo\\Desktop\\setup.exe", 323 * MB), folder(4, "C:\\Users\\demo\\OneDrive\\setup.exe", 323 * MB, { cloud: true })] },
    ],
    children: async (id = null) => id === null
      ? { trail: [], hidden: 0, items: [folder(100, "C:", 91 * GB, { selectable: false }), folder(101, "E:", 431 * GB, { selectable: false })] }
      : { trail: [{ id: 100, name: "C:\\" }], hidden: 0, items: [
        folder(102, "C:\\Users", 80 * GB, { selectable: false }), folder(103, "C:\\Anciens projets", 11 * GB),
        folder(104, "C:\\Outils", 2.4 * GB, { program: true }), folder(105, "C:\\Windows", 0, { locked: "Windows", selectable: false }),
        folder(106, "C:\\Program Files", 0, { locked: "Programmes installés", selectable: false })] },
    reveal: async () => {},
    reveal_file: async () => {},
    remove: async (kind, ids) => ({ deleted: ids.length, size: 5 * GB, skipped: kind === "junk" ? 14 : 0, errors: [] }),
  };
})();
