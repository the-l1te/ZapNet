"""Компонентное обновление: качаются только изменённые файлы из manifest.json."""
import hashlib, json, os, shutil, tempfile, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def safe(rel):
    p = os.path.normpath(os.path.join(ROOT, rel))
    if not p.startswith(ROOT + os.sep):
        raise ValueError("плохой путь: " + rel)
    return p


def digest(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


def update(log=print):
    """True, если файлы обновились и программу надо перезапустить."""
    base = read(os.path.join(ROOT, "app", "update.json"), {}).get("base", "")
    if not base:
        return False
    local_path = os.path.join(ROOT, "manifest.json")
    local = read(local_path, {"files": {}})
    def get(rel):
        url = base + rel + ("?t=%d" % time.time() if base.startswith("http") else "")
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.read()
    try:
        remote = json.loads(get("manifest.json").decode("utf-8"))
        ver = lambda m: tuple(int(x) for x in m.get("version", "0").split("."))
        if ver(remote) <= ver(local):
            return False
        changed = [r for r, h in remote["files"].items() if digest(safe(r)) != h]
        with tempfile.TemporaryDirectory() as tmp:
            for i, rel in enumerate(changed):
                data = get(rel)
                if hashlib.sha256(data).hexdigest() != remote["files"][rel]:
                    raise ValueError("контрольная сумма не совпала: " + rel)
                with open(os.path.join(tmp, str(i)), "wb") as f:
                    f.write(data)
            for i, rel in enumerate(changed):  # заменяем, только когда скачано всё
                os.makedirs(os.path.dirname(safe(rel)), exist_ok=True)
                shutil.move(os.path.join(tmp, str(i)), safe(rel))
        for rel in set(local.get("files", {})) - set(remote["files"]):
            if os.path.isfile(safe(rel)):
                os.remove(safe(rel))
        with open(local_path, "w", encoding="utf-8") as f:
            json.dump(remote, f, indent=1)
        log("Обновлено до %s, файлов: %d" % (remote["version"], len(changed)))
        return True
    except Exception as e:
        log("Обновление пропущено: %s" % e)
        return False
