import os
import subprocess

import pytest

from givre import app, junk, scanner, winfs
from givre.protect import Guard
from givre.service import Service


def write(path, data=b"x" * 200_000):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def guard(tmp_path):
    home = tmp_path / "Users" / "moi"
    home.mkdir(parents=True)
    return Guard(home=str(home), env={}, folders=[])


@pytest.fixture
def disk(tmp_path):
    root = tmp_path / "disk"
    root.mkdir()
    return root


def duplicates(disk, guard):
    _, nodes = scanner.scan([str(disk)], guard)
    return [sorted(os.path.relpath(n.path, disk) for n in g) for g in scanner.find_duplicates(nodes)]


def service_for(disk, guard):
    service = Service(guard, catalogue=[], drives=lambda: [])
    service._tops, service._nodes = scanner.scan([str(disk)], guard)
    service._groups = scanner.find_duplicates(service._nodes)
    service._set_twins(scanner.find_duplicate_files(service._nodes, service._groups, min_size=1000))
    return service


def node_id(service, path):
    return next(n.id for n in service._nodes if n.path == str(path))


# Protection

@pytest.mark.parametrize("path", [
    "C:\\Windows", "C:\\Windows\\System32", "D:\\Windows\\x", "C:\\Program Files\\App",
    "C:\\ProgramData", "E:\\$Recycle.Bin", "E:\\SteamLibrary\\steamapps\\common", "E:\\WindowsApps\\x",
    "C:\\Users\\moi\\AppData\\Local", "C:\\Users\\moi\\.ssh", "C:\\Users\\autre\\Documents", "c:\\WINDOWS\\Temp", "C:\\inetpub",
])
def test_system_paths_are_locked(path):
    assert Guard(home="C:\\Users\\moi", env={}, folders=[]).lock_reason(path)


@pytest.mark.parametrize("path", ["C:\\Users\\moi\\Documents\\Photos", "E:\\Archives", "C:\\WindowsPhotos"])
def test_personal_paths_are_free(path):
    assert Guard(home="C:\\Users\\moi", env={}, folders=[]).lock_reason(path) is None


def test_real_machine_refuses_vital_folders():
    guard = Guard()
    home = os.path.expanduser("~")
    for path in (os.environ["SystemRoot"], "C:\\", "C:\\Users", home, os.path.join(home, "Desktop"),
                 os.environ["LOCALAPPDATA"], os.environ["ProgramFiles"]):
        if os.path.isdir(path):
            assert guard.refuse_delete(path), path


def test_refuses_parent_of_protected_folder(tmp_path):
    (tmp_path / "a" / "app").mkdir(parents=True)
    guard = Guard(home="C:\\Users\\moi", app_dir=str(tmp_path / "a" / "app"), env={}, folders=[])
    assert guard.refuse_delete(str(tmp_path / "a"))


def test_refuses_path_through_junction(disk, guard):
    write(disk / "vrai" / "sub" / "f")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(disk / "lien"), str(disk / "vrai")], check=True, capture_output=True)
    assert guard.refuse_delete(str(disk / "lien"))
    assert guard.refuse_delete(str(disk / "lien" / "sub"))
    assert guard.refuse_delete(str(disk / "vrai")) is None


# Doublons

def test_finds_identical_folders_and_reports_only_the_largest(disk, guard):
    for name in ("a", "b"):
        write(disk / name / "sub" / "photo.jpg")
        write(disk / name / "note.txt", b"note")
    assert duplicates(disk, guard) == [["a", "b"]]


def test_same_size_but_one_byte_differs_in_the_middle(disk, guard):
    data = bytearray(400_000)
    write(disk / "a" / "f", bytes(data))
    data[200_000] = 1
    write(disk / "b" / "f", bytes(data))
    assert duplicates(disk, guard) == []


def test_identical_children_survive_when_parents_differ(disk, guard):
    write(disk / "a" / "sub" / "f")
    write(disk / "b" / "sub" / "f")
    write(disk / "b" / "autre.txt", b"1")
    assert duplicates(disk, guard) == [["a\\sub", "b\\sub"]]


def test_subfolders_of_a_project_are_not_offered(disk, guard):
    for name in ("p1", "p2"):
        write(disk / name / "package.json", name.encode())
        write(disk / name / "assets" / "f")
    assert duplicates(disk, guard) == []


def test_folder_with_junction_is_not_a_duplicate(disk, guard):
    write(disk / "cible" / "autre", b"1")
    for name in ("a", "b"):
        write(disk / name / "f")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(disk / "b" / "l"), str(disk / "cible")], check=True, capture_output=True)
    assert duplicates(disk, guard) == []


def test_folder_containing_locked_folder(disk, guard):
    for name in ("a", "b"):
        write(disk / name / "steamapps" / "f")
        write(disk / name / "f")
    assert duplicates(disk, guard) == []


# Fichiers en double

def twins(disk, guard):
    return [sorted(t["path"].removeprefix(f"{disk}\\") for t in g["items"])
            for g in service_for(disk, guard).file_groups()]


def twin_id(service, path):
    return next(t.id for t in service._twins if t.path == str(path))


def test_finds_identical_files_with_different_names(disk, guard):
    write(disk / "a" / "film.mp4")
    write(disk / "b" / "film (1).mp4")
    write(disk / "b" / "autre.mp4", b"y" * 200_000)
    assert twins(disk, guard) == [["a\\film.mp4", "b\\film (1).mp4"]]


def test_file_differing_in_the_middle_is_not_a_twin(disk, guard):
    data = bytearray(400_000)
    write(disk / "a.bin", bytes(data))
    data[200_000] = 1
    write(disk / "b.bin", bytes(data))
    assert twins(disk, guard) == []


def test_files_of_duplicate_folders_are_listed_once(disk, guard):
    for name in ("a", "b"):
        write(disk / name / "f")
    assert duplicates(disk, guard) and twins(disk, guard) == []
    write(disk / "c" / "seul")
    write(disk / "c" / "note", b"1")
    assert twins(disk, guard) == [["a\\f", "b\\f", "c\\seul"]]


@pytest.mark.parametrize("marker", ["package.json", "moteur.dll", ".egstore/x", ".git/HEAD", "jeu.exe", "Local State"])
def test_files_of_projects_programs_and_games_are_not_offered(disk, guard, marker):
    write(disk / "projet" / marker, b"1")
    write(disk / "projet" / "data" / "gros.bin")
    write(disk / "projet" / "gros.bin")
    write(disk / "libre" / "gros2.bin")
    assert twins(disk, guard) == []


def test_locked_files_and_hard_links_are_not_twins(disk, guard):
    write(disk / "a" / "f")
    os.link(disk / "a" / "f", disk / "a" / "meme-fichier")
    write(disk / "steamapps" / "f")
    assert twins(disk, guard) == []


def test_hidden_system_file_is_not_offered(disk, guard):
    write(disk / "a" / "f")
    write(disk / "b.sys")
    subprocess.run(["attrib", "+h", "+s", str(disk / "b.sys")], check=True)
    assert twins(disk, guard) == []


def test_never_deletes_the_last_file(disk, guard):
    for name in ("a", "b", "c"):
        write(disk / name / f"{name}.bin")
    os.chmod(disk / "a" / "a.bin", 0o444)
    service = service_for(disk, guard)
    before = service._tops[0].size
    report = service.delete("files", [twin_id(service, disk / n / f"{n}.bin") for n in "abc"], forever=True)
    assert report["deleted"] == 2 and len(report["errors"]) == 1
    assert (disk / "c" / "c.bin").exists() and (disk / "a").exists()
    assert service.file_groups() == [] and service._tops[0].size == before - 400_000


def test_file_or_twin_changed_since_scan_is_kept(disk, guard):
    write(disk / "a" / "f1")
    write(disk / "b" / "f2")
    service = service_for(disk, guard)
    (disk / "a" / "f1").write_bytes(b"z" * 200_000)
    ids = [t.id for t in service._twins]
    assert len(ids) == 2 and service.delete("files", ids, forever=True)["deleted"] == 0
    assert (disk / "a" / "f1").exists() and (disk / "b" / "f2").exists()


def test_folder_that_lost_a_file_leaves_its_group(disk, guard):
    for name in ("a", "b"):
        write(disk / name / "f")
    write(disk / "c" / "seul")
    write(disk / "c" / "note", b"1")
    service = service_for(disk, guard)
    assert len(service.duplicate_groups()) == 1
    assert service.delete("files", [twin_id(service, disk / "a" / "f")], forever=True)["deleted"] == 1
    assert service.duplicate_groups() == []


def test_recycle_removes_file(disk):
    write(disk / "test-givre-corbeille.txt", b"test")
    winfs.recycle(str(disk / "test-givre-corbeille.txt"))
    assert not (disk / "test-givre-corbeille.txt").exists()


# Suppression

def test_never_deletes_the_last_copy(disk, guard):
    for name in ("a", "b", "c"):
        write(disk / name / "f")
    service = service_for(disk, guard)
    ids = [node_id(service, disk / n) for n in ("a", "b", "c")]
    report = service.delete("duplicates", ids, forever=True)
    assert report["deleted"] == 2 and len(report["errors"]) == 1
    assert (disk / "c" / "f").exists()
    assert service.duplicate_groups() == []


def test_copy_changed_since_scan_is_kept(disk, guard):
    for name in ("a", "b"):
        write(disk / name / "f")
    service = service_for(disk, guard)
    (disk / "b" / "nouveau.txt").write_text("important")
    report = service.delete("duplicates", [node_id(service, disk / "b")], forever=True)
    assert report["deleted"] == 0 and (disk / "b" / "nouveau.txt").exists()


def test_delete_folder_updates_sizes_and_leaves_neighbours(disk, guard):
    write(disk / "gros" / "sub" / "f")
    write(disk / "garde" / "f")
    service = service_for(disk, guard)
    before = service._tops[0].size
    report = service.delete("folders", [node_id(service, disk / "gros")], forever=True)
    assert report["errors"] == [] and not (disk / "gros").exists()
    assert (disk / "garde" / "f").exists()
    assert service._tops[0].size == before - 200_000


def test_deleting_does_not_follow_junction(disk, guard):
    write(disk / "precieux" / "f")
    write(disk / "a" / "x")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(disk / "a" / "l"), str(disk / "precieux")], check=True, capture_output=True)
    service = service_for(disk, guard)
    service.delete("folders", [node_id(service, disk / "a")], forever=True)
    assert not (disk / "a").exists() and (disk / "precieux" / "f").exists()


def test_read_only_and_long_paths(disk, guard):
    deep = str(disk / "long")
    for _ in range(8):
        deep = os.path.join(deep, "d" * 40)
    os.makedirs(winfs.long_path(deep))
    target = winfs.long_path(os.path.join(deep, "f"))
    with open(target, "wb") as stream:
        stream.write(b"1")
    os.chmod(target, 0o444)
    service = service_for(disk, guard)
    report = service.delete("folders", [node_id(service, disk / "long")], forever=True)
    assert report["errors"] == [] and not (disk / "long").exists()


def test_locked_folder_cannot_be_deleted_by_id(disk, guard):
    write(disk / "steamapps" / "f")
    service = service_for(disk, guard)
    report = service.delete("folders", [node_id(service, disk / "steamapps")], forever=True)
    assert report["deleted"] == 0 and (disk / "steamapps" / "f").exists()


def test_recycle_removes_folder(disk):
    write(disk / "test-givre-corbeille" / "f", b"test")
    winfs.recycle(str(disk / "test-givre-corbeille"))
    assert not (disk / "test-givre-corbeille").exists()


# Caches

def test_junk_keeps_recent_files_and_links(disk):
    cache = disk / "cache"
    write(cache / "vieux", b"12345")
    write(disk / "precieux" / "f", b"1")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(cache / "l"), str(disk / "precieux")], check=True, capture_output=True)
    recent = junk.Junk("t", "t", "", (str(cache),), min_age=junk.DAY)
    assert junk.clean(recent) == (0, 0, 0) and (cache / "vieux").exists()
    # La date de création est très récente : on se place 0 s d'ancienneté.
    assert junk.clean(junk.Junk("t", "t", "", (str(cache),)))[:2] == (5, 1)
    assert cache.exists() and (disk / "precieux" / "f").exists()


def test_junk_refuses_while_application_is_open(disk):
    write(disk / "cache" / "f")
    item = junk.Junk("t", "Test", "", (str(disk / "cache"),), process="python.exe")
    service = Service(Guard(), catalogue=[item], drives=lambda: [])
    assert service.delete("junk", ["t"])["errors"]
    assert (disk / "cache" / "f").exists()


def test_catalogue_never_leaves_appdata():
    for item in junk.catalogue({"LOCALAPPDATA": "C:\\L", "APPDATA": "C:\\R"}):
        for pattern in item.patterns:
            assert pattern.startswith(("C:\\L\\", "C:\\R\\")) and ".." not in pattern


def test_downloaded_libraries_are_unblocked(disk):
    write(disk / "lib" / "a.dll", b"code")
    write(disk / "lib" / "b.txt", b"texte")
    for name in ("a.dll", "b.txt"):
        with open(f"{disk / 'lib' / name}:Zone.Identifier", "w") as mark:
            mark.write("[ZoneTransfer]\nZoneId=3\n")
    app.unblock_libraries(str(disk))
    assert not os.path.exists(f"{disk / 'lib' / 'a.dll'}:Zone.Identifier")
    assert os.path.exists(f"{disk / 'lib' / 'b.txt'}:Zone.Identifier")
    assert (disk / "lib" / "a.dll").read_bytes() == b"code"
