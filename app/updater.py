"""Компонентное обновление: качаются только изменённые файлы из manifest.json."""
import hashlib, json, os, shutil, tempfile, time, urllib.request

app_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def safe(rel):
    p = os.path.normpath(os.path.join(app_root, rel))
    if not p.startswith(app_root + os.sep):
        raise ValueError("плохой путь: " + rel)
    return p


def digest(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


def fetch(base, rel):
    url = base + rel + ("?t=%d" % time.time() if base.startswith("http") else "")
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read()


def version(v):
    return tuple(int(x) for x in str(v).split("."))


def current():
    return read(os.path.join(app_root, "manifest.json"), {}).get("version", "0")


def check():
    """Номер новой версии на GitHub или None. Ошибки сети пробрасываются."""
    base = read(os.path.join(app_root, "app", "update.json"), {}).get("base", "")
    if not base:
        return None
    latest = json.loads(fetch(base, "manifest.json").decode("utf-8")).get("version", "0")
    return latest if version(latest) > version(current()) else None


def update(log=print, progress=lambda done, total, name: None):
    """True, если файлы обновились и программу надо перезапустить."""
    base = read(os.path.join(app_root, "app", "update.json"), {}).get("base", "")
    if not base:
        return False
    local_path = os.path.join(app_root, "manifest.json")
    local = read(local_path, {"files": {}})
    get = lambda rel: fetch(base, rel)
    try:
        remote = json.loads(get("manifest.json").decode("utf-8"))
        if version(remote.get("version", "0")) <= version(local.get("version", "0")):
            return False
        changed = [r for r, h in remote["files"].items() if digest(safe(r)) != h]
        with tempfile.TemporaryDirectory() as tmp:
            for i, rel in enumerate(changed):
                progress(i, len(changed), rel)
                data = get(rel)
                if hashlib.sha256(data).hexdigest() != remote["files"][rel]:
                    raise ValueError("контрольная сумма не совпала: " + rel)
                with open(os.path.join(tmp, str(i)), "wb") as f:
                    f.write(data)
            progress(len(changed), len(changed), "")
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
