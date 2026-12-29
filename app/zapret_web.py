#!/usr/bin/env python3
"""Локальный веб-интерфейс для zapret. Слушает только 127.0.0.1."""

import os
import sys
import json
import time
import threading
import subprocess
import socket
import ssl
import hashlib
import zipfile
import shutil
import re
import urllib.request
import urllib.error
import tempfile
import datetime
import platform
import ctypes
import hmac
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

# Путь к директории приложения: при frozen-сборке (exe) — рядом с exe,
# в обычном запуске — рядом с этим скриптом.
if getattr(sys, "frozen", False):
    app_dir = os.path.dirname(os.path.abspath(sys.executable))
    _MEIPASS = getattr(sys, "_MEIPASS", app_dir)
else:
    app_dir = os.path.dirname(os.path.abspath(__file__))
    _MEIPASS = app_dir
web_dir = os.path.join(_MEIPASS, "web")
# если web/ не в _MEIPASS (dll-маpping при frozen), ищем рядом с exe
if not os.path.isdir(web_dir):
    web_dir = os.path.join(app_dir, "web")
data_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "zapret-web")
config_file = os.path.join(data_dir, "user.json")
old_config_file = os.path.join(app_dir, "zapret_web.json")
log_file = os.path.join(app_dir, "zapret_web.log")
backup_dir = os.path.join(app_dir, "backups")

is_windows = platform.system() == "Windows"
hidden_window = 0x08000000

default_config = {
    "tutorial_done": False,
    "strategy_uses": {},
    "last_used": "",
    "zapret_path": "",
    "port": 8765,
    "bind": "127.0.0.1",
    "pin": "",
    "auto_start_service": True,
    "auto_fix": True,
    "auto_update_check": True,
    "auto_update_apply": False,
    "update_interval_hours": 6,
    "update_mode": "branch",          # branch | release
    "repo_owner": "Flowseal",
    "repo_name": "zapret-discord-youtube",
    "repo_branch": "main",
    "unpack_target": "internal",  # internal | custom
    "unpack_path": "",            # при custom — путь к папке
    "installed_commit": "",
    "installed_version": "",
    "first_run_done": False,
    "last_update_check": 0,
    "remote_version": "",
    "remote_commit": "",
    "remote_commit_date": "",
    "service_name": "zapret",
    "language": "ru",
}

config_lock = threading.RLock()
user_config = dict(default_config)
zapret_dir = None
all_jobs = {}
jobs_lock = threading.RLock()
log_lock = threading.Lock()
recent_log = []


# Логирование

def log(msg, level="INFO"):
    line = "[%s] %s: %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), level, msg)
    with log_lock:
        recent_log.append(line)
        if len(recent_log) > 3000:
            del recent_log[:1500]
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# Конфигурация

def load_config():
    os.makedirs(data_dir, exist_ok=True)
    if not os.path.isfile(config_file) and os.path.isfile(old_config_file):
        shutil.copy(old_config_file, config_file)  # настройки из старых версий
    global user_config
    data = {}
    try:
        with open(config_file, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception:
        data = {}
    cfg = dict(default_config)
    for k, v in data.items():
        if k in cfg:
            cfg[k] = v
    # вложенные ключи не используем, все плоские
    with config_lock:
        user_config = cfg
    return cfg


def save_config():
    with config_lock:
        cfg = dict(user_config)
    try:
        tmp = config_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, config_file)
        return True
    except Exception as e:
        log("Не удалось сохранить конфигурацию: %s" % e, "ERROR")
        return False


def cfg_get(key, default=None):
    with config_lock:
        return user_config.get(key, default)


def cfg_set(key, value):
    with config_lock:
        user_config[key] = value


# Вспомогательные функции ОС

def is_admin():
    if not is_windows:
        return True
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def run(cmd, timeout=60, cwd=None, input_text=None, env=None, shell=False):
    """Выполнить команду, вернуть (rc, stdout, stderr)."""
    kwargs = dict(cwd=cwd, shell=shell,
                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                  universal_newlines=True, errors="replace",
                  stdin=subprocess.DEVNULL if input_text is None else subprocess.PIPE)
    if is_windows:
        kwargs["creationflags"] = hidden_window
        # системные утилиты пишут в кодировке консоли (cp866), иначе вместо русского каша
        if os.path.basename(str(cmd[0])).lower().split(".")[0] in ("sc", "netsh", "reg", "tasklist", "taskkill", "schtasks", "ping", "ipconfig", "net"):
            kwargs["encoding"] = "oem"
    if env is not None:
        kwargs["env"] = env
    try:
        p = subprocess.Popen(cmd, **kwargs)
        out, err = p.communicate(input=input_text, timeout=timeout)
        return p.returncode, out or "", err or ""
    except subprocess.TimeoutExpired:
        try:
            p.kill()
        except Exception:
            pass
        return 124, "", "timeout"
    except FileNotFoundError:
        return 127, "", "not found: %s" % (cmd[0] if isinstance(cmd, list) else cmd)
    except Exception as e:
        return 1, "", str(e)


def run_no_window(cmd, timeout=60, cwd=None, env=None):
    return run(cmd, timeout=timeout, cwd=cwd, env=env)


def detect_root():
    """Найти папку zapret (где лежит service.bat)."""
    p = (cfg_get("zapret_path") or "").strip()
    if p and os.path.isfile(os.path.join(p, "service.bat")):
        return os.path.abspath(p)
    parent = os.path.dirname(app_dir)
    if os.path.isfile(os.path.join(parent, "service.bat")):
        return parent
    if os.path.isfile(os.path.join(app_dir, "service.bat")):
        return app_dir
    base = parent if os.path.isdir(parent) else app_dir
    try:
        for name in sorted(os.listdir(base)):
            d = os.path.join(base, name)
            if os.path.isdir(d) and os.path.isfile(os.path.join(d, "service.bat")):
                return d
    except Exception:
        pass
    return os.path.abspath(p) if p else parent


def natkey(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def now_ts():
    return int(time.time())


def fmt_time(ts):
    if not ts:
        return "—"
    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")
    except Exception:
        return "—"


# Чтение состояния zapret

def read_local_version(root):
    try:
        with open(os.path.join(root, "service.bat"), "r", encoding="utf-8", errors="replace") as f:
            txt = f.read()
        m = re.search(r'LOCAL_VERSION\s*=\s*"?([0-9][^"\s]*)"?', txt)
        if m:
            return m.group(1)
    except Exception:
        pass
    try:
        with open(os.path.join(root, ".service", "version.txt"), "r", encoding="utf-8-sig") as f:
            return f.read().strip()
    except Exception:
        return ""


def launch_winws(cmd):
    """Запуск winws2 обычным скрытым процессом (если служба Windows не стартует)."""
    exe_dir = os.path.dirname(cmd.split('"')[1])
    p = subprocess.Popen(cmd, cwd=exe_dir, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=hidden_window if is_windows else 0)
    time.sleep(4)
    return p.poll() is None


def sc_query(name):
    state = sc_query_real(name)
    if (name == cfg_get("service_name", "zapret") and state != "RUNNING"
            and cfg_get("process_cmd") and process_running("winws2.exe")):
        return "RUNNING"
    return state


def sc_query_real(name):
    if not is_windows:
        return "UNSUPPORTED"
    rc, out, err = run(["sc", "query", name], timeout=15)
    # подпись строки переведена на язык Windows ("Состояние"), ищем по самому значению
    m = re.search(r":\s*\d+\s+(STOPPED|START_PENDING|STOP_PENDING|RUNNING|CONTINUE_PENDING|PAUSE_PENDING|PAUSED)\b", out)
    if m:
        return m.group(1)
    if rc != 0:
        return "NOT_INSTALLED"
    return "UNKNOWN"


def process_running(name):
    if not is_windows:
        try:
            rc, out, err = run(["pgrep", "-x", name], timeout=8)
            return rc == 0
        except Exception:
            return False
    rc, out, err = run(["tasklist", "/FI", "IMAGENAME eq %s" % name], timeout=15)
    return name.lower() in (out or "").lower()


def reg_query(path, value_name=None):
    if not is_windows:
        return ""
    cmd = ["reg", "query", path]
    if value_name:
        cmd.append("/v")
        cmd.append(value_name)
    rc, out, err = run(cmd, timeout=15)
    return out or ""


def get_strategy_name(root):
    if cfg_get("process_cmd"):
        return cfg_get("process_strategy", "")
    out = reg_query(r"HKLM\System\CurrentControlSet\Services\zapret", "zapret-discord-youtube")
    m = re.search(r"REG_SZ\s+(.+?)\s*$", out, re.M)
    return m.group(1).strip() if m else ""


def read_flag_file(path):
    """Файл вида mode=..., tcp=..., udp=... или просто ENABLED."""
    data = {}
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or line.startswith("rem"):
                    continue
                if "=" in line:
                    k, v = line.split("=", 1)
                    data[k.strip().lower()] = v.strip()
                else:
                    data[line.lower()] = "1"
    except Exception:
        pass
    return data


def game_filter_status(root):
    path = os.path.join(root, "utils", "game_filter.enabled")
    if not os.path.isfile(path):
        return {"exists": False, "mode": "disabled", "tcp": "1024-65535", "udp": "1024-65535",
                "status": "disabled"}
    d = read_flag_file(path)
    mode = d.get("mode", "disabled")
    if "all" in d:
        mode = "all"
    if "udp" in d:
        mode = "udp" if d.get("udp", "") == "" else "udp"
    if "tcp" in d:
        mode = "tcp" if d.get("tcp", "") == "" else mode
    # точная логика: mode=... имеет приоритет, иначе по ключам
    mode = d.get("mode", "")
    if not mode:
        if "all" in d:
            mode = "all"
        elif "udp" in d and "tcp" in d:
            mode = "all"
        elif "udp" in d:
            mode = "udp"
        elif "tcp" in d:
            mode = "tcp"
        else:
            mode = "disabled"
    tcp = d.get("tcp", "") or "12"
    udp = d.get("udp", "") or "12"
    if mode == "disabled":
        status = "disabled"
    elif mode == "all":
        status = "enabled (TCP и UDP)"
    elif mode == "tcp":
        status = "enabled (TCP)"
    elif mode == "udp":
        status = "enabled (UDP)"
    else:
        status = mode
    return {"exists": True, "mode": mode, "tcp": tcp, "udp": udp, "status": status}


youtube_modes = ["disabled", "ws-fake", "ws-disorder", "ws-disorder2"]


def youtube_ws_status(root):
    path = os.path.join(root, "utils", "youtube_ws.enabled")
    requested = ""
    if os.path.isfile(path):
        d = read_flag_file(path)
        requested = d.get("mode", "")
    if not requested:
        requested = "ws-disorder"
    mode = "disabled"
    if requested in youtube_modes:
        mode = requested
    actions = {
        "ws-fake": '--lua-desync=fake:blob=gz:tcp_seq=-10000:tcp_ack=-66000:ip_id=zero:repeats=5 --lua-desync=multidisorder:pos=1,midsld:ip_id=zero',
        "ws-disorder": '--lua-desync=multidisorder:pos=1,midsld-1:ip_id=zero',
        "ws-disorder2": '--lua-desync=multidisorder:pos=1,sld+2,midsld+2,endhost-3:ip_id=zero',
    }
    extra = {"ws-fake": "--blob=gz:0x00000000"}
    return {"requested": requested, "mode": mode, "actions": actions.get(mode, ""),
            "extra": extra.get(mode, "")}


def ipset_status(root):
    path = os.path.join(root, "lists", "ipset-all.txt")
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            raw = f.read()
    except Exception:
        return {"mode": "unknown", "lines": 0}
    lines = [l for l in raw.replace("\r", "").split("\n") if l.strip()]
    if len(lines) == 0:
        return {"mode": "any", "lines": 0}
    if any("203.0.113.113/32" in l for l in lines):
        return {"mode": "none", "lines": len(lines)}
    return {"mode": "loaded", "lines": len(lines)}


def check_updates_status(root):
    return os.path.isfile(os.path.join(root, "utils", "check_updates.enabled"))


# Редактирование листов (lists/*.txt и .service/hosts) из веб-интерфейса

# разрешённые подпапки для редактирования листов; .service — hosts
list_folders = ("lists", ".service")


def _safe_list_path(root, rel):
    """Проверить, что rel относится к разрешённым каталогам листов.
    Возвращает абсолютный путь или None."""
    rel = (rel or "").replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts:
        return None
    if parts[0] not in list_folders:
        return None
    # запрещаем обход наверх
    for p in parts:
        if p == "..":
            return None
    abs_path = os.path.normpath(os.path.join(root, *parts))
    root_norm = os.path.normpath(root)
    if abs_path != root_norm and not abs_path.startswith(root_norm + os.sep):
        return None
    return abs_path


def list_list_files(root):
    """Список редактируемых листов со статисткой."""
    out = []
    for sub in list_folders:
        adir = os.path.join(root, sub)
        if not os.path.isdir(adir):
            continue
        for name in sorted(os.listdir(adir)):
            if not name.lower().endswith(".txt") and name.lower() not in ("hosts",):
                continue
            p = os.path.join(adir, name)
            if not os.path.isfile(p):
                continue
            try:
                size = os.path.getsize(p)
            except Exception:
                size = 0
            lines = 0
            try:
                with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                    lines = sum(1 for _ in f)
            except Exception:
                pass
            out.append({
                "path": "%s/%s" % (sub, name),
                "name": name,
                "dir": sub,
                "size": size,
                "lines": lines,
            })
    return out


def read_list_file(root, rel):
    abs_path = _safe_list_path(root, rel)
    if not abs_path or not os.path.isfile(abs_path):
        return None, "лист не найден или недоступен"
    try:
        with open(abs_path, "r", encoding="utf-8-sig", errors="replace") as f:
            text = f.read()
    except Exception as e:
        return None, "не удалось прочитать: %s" % e
    return {"path": rel, "text": text}, None


def write_list_file(root, rel, text):
    abs_path = _safe_list_path(root, rel)
    if not abs_path:
        return None, "недопустимый путь листа"
    # проверка расширения
    base = os.path.basename(abs_path)
    if not (base.lower().endswith(".txt") or base.lower() == "hosts"):
        return None, "недопустимый файл листа"
    # сохраняем как-is, но для .txt/hosts используем CRLF как в оригинале
    try:
        with open(abs_path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    except Exception as e:
        return None, "не удалось сохранить: %s" % e
    return {"path": rel, "size": os.path.getsize(abs_path)}, None


def resolve_unpack_root(target=None, custom_path=None):
    """Определить, куда распаковать zapret.
    internal — во внутренний каталог апплика (zapret-app/zapret/<repo>)
    custom   — в заданный путь (пустой = откажем)
    Возвращает абсолютный путь."""
    t = (target if target is not None else cfg_get("unpack_target", "internal")) or "internal"
    if t == "internal":
        return os.path.join(app_dir, "zapret")
    cp = (custom_path if custom_path is not None else cfg_get("unpack_path", "")) or ""
    cp = cp.strip()
    if not cp:
        return None
    return os.path.abspath(cp)


def unpack_zapret(job, target=None, custom_path=None):
    """Скачать zapret из git и распаковать в указанный каталог.
    Не меняет текущий ROOT (который и так уже либо в этом каталоге, либо отделён).
    После распаковки обновляет zapret_path в конфиге и пересчёт ROOT."""
    owner, repo, branch = cfg_get("repo_owner"), cfg_get("repo_name"), cfg_get("repo_branch")
    mode = cfg_get("update_mode", "branch")

    dest_root = resolve_unpack_root(target, custom_path)
    if not dest_root:
        raise RuntimeError("Укажите путь для распаковки (настройка → распаковка)")
    dest_root = os.path.abspath(dest_root)
    # где именно внутри: <dest_root>/<repo_name>
    target_dir = os.path.join(dest_root, repo or "zapret")
    os.makedirs(dest_root, exist_ok=True)

    jlog(job, "=== Распаковка zapret из git ===")
    jlog(job, "Репозиторий: %s/%s (ветка: %s)" % (owner, repo, branch))
    jlog(job, "Место: %s" % target_dir)

    # выбор URL (branch или release)
    if mode == "release":
        rel = github_api("https://api.github.com/repos/%s/%s/releases/latest" % (owner, repo))
        tag = rel.get("tag_name", "")
        assets = [a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".zip")]
        if not assets:
            raise RuntimeError("В релизе нет zip-архива")
        asset = assets[0]
        url = asset["browser_download_url"]
        digest = (asset.get("digest") or "").replace("sha256:", "")
        jlog(job, "Релиз: %s, файл: %s" % (tag, asset.get("name")))
    else:
        tag = branch
        url = "https://codeload.github.com/%s/%s/zip/refs/heads/%s" % (owner, repo, branch)
        digest = ""
        jlog(job, "Ветка: %s" % branch)

    tmpdir = tempfile.mkdtemp(prefix="zapret_unpack_")
    zip_path = os.path.join(tmpdir, "zapret.zip")
    try:
        download_with_progress(url, zip_path, job)
        if digest:
            h = hashlib.sha256(open(zip_path, "rb").read()).hexdigest()
            if h.lower() != digest.lower():
                raise RuntimeError("Несовпадение SHA256: %s != %s" % (h, digest))
            jlog(job, "SHA256 проверен")
        with zipfile.ZipFile(zip_path) as z:
            bad = z.testzip()
            if bad:
                raise RuntimeError("Архив повреждён: %s" % bad)
            z.extractall(tmpdir)
        entries = [e for e in os.listdir(tmpdir) if os.path.isdir(os.path.join(tmpdir, e))]
        src = os.path.join(tmpdir, entries[0]) if len(entries) == 1 else tmpdir
        jlog(job, "Архив распакован: %s" % os.path.basename(src))

        # если цель существует — сдвигаем старое в backup
        if os.path.isdir(target_dir):
            bk = os.path.join(backup_dir, datetime.datetime.now().strftime("unpack_%Y%m%d_%H%M%S"))
            os.makedirs(backup_dir, exist_ok=True)
            shutil.move(target_dir, os.path.join(bk, repo or "zapret"))
            jlog(job, "Старая копия в резерве: %s" % bk)

        # переносим распакованное в цель
        if os.path.isdir(target_dir):
            shutil.rmtree(target_dir, ignore_errors=True)
        shutil.move(src, target_dir)
        if not os.path.isfile(os.path.join(target_dir, "service.bat")):
            # если archive-root не совпал — ищем внутрь
            sub = [d for d in os.listdir(target_dir)
                   if os.path.isfile(os.path.join(target_dir, d, "service.bat"))]
            if sub:
                inner = os.path.join(target_dir, sub[0])
                os.rename(inner, os.path.join(target_dir, "_inner"))
                shutil.rmtree(target_dir, ignore_errors=True)
                shutil.move(os.path.join(target_dir, "_inner"), target_dir)
        jlog(job, "Файлы перенесены в: %s" % target_dir)

        # зафиксировать коммит
        remote = get_remote_info()
        cfg_set("zapret_path", target_dir)
        cfg_set("installed_commit", remote.get("commit", ""))
        cfg_set("installed_version", remote.get("version", read_local_version(target_dir)))
        cfg_set("first_run_done", True)
        cfg_set("remote_version", remote.get("version", ""))
        cfg_set("remote_commit", remote.get("commit", ""))
        cfg_set("remote_commit_date", remote.get("commit_date", ""))
        status_cache["remote"] = {
            "version": remote.get("version", ""), "commit": remote.get("commit", ""),
            "commit_date": remote.get("commit_date", ""), "error": remote.get("error", "")}
        status_cache["update_available"] = False
        save_config()
        # пересчитать ROOT
        global zapret_dir
        zapret_dir = target_dir
        jlog(job, "Обновлено. Папка zapret: %s" % target_dir)
        return {"ok": True, "path": target_dir, "commit": remote.get("commit", ""),
                "version": read_local_version(target_dir)}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def list_strategies(root):
    out = []
    try:
        names = [n for n in os.listdir(root)
                 if n.lower().endswith(".bat") and n.lower().startswith("general")]
        names.sort(key=lambda n: (0 if n.lower() == "general.bat" else 1, natkey(n)))
    except Exception:
        names = []
    for n in names:
        out.append({
            "name": n,
            "file": n,
            "description": strategy_description(n),
        })
    return out


def strategy_description(name):
    n = name.lower()
    if n == "general.bat":
        return "Базовая стратегия (рекомендуется начать с неё)"
    if "fake tls auto" in n:
        return "TLS AUTO с подбором fake-пакетов — обычно самая устойчивая к блокировкам"
    if "simple fake" in n:
        return "Простое разделение/подмена пакетов"
    if "fake tls auto alt" in n:
        return "TLS AUTO, альтернативный набор"
    if n.startswith("general (alt"):
        return "Альтернативная стратегия"
    if "exp" in n:
        return "Экспериментальная стратегия"
    return "Стратегия обхода"


# Парсер bat-файлов (как в service.bat)

def parse_strategy(root, filename):
    """Вернуть список аргументов winws2, как их строит service.bat."""
    path = os.path.join(root, filename)
    args = ["--chdir"]
    capture = 0
    gf = game_filter_status(root)
    yws = youtube_ws_status(root)
    gf_tcp = gf["tcp"] if gf["mode"] in ("all", "tcp") else "12"
    gf_udp = gf["udp"] if gf["mode"] in ("all", "udp") else "12"
    yt_options = ""
    yt_profile = ""
    if yws["mode"] != "disabled":
        yt_options = ('--wf-tcp-empty=1 --ipcache-hostname=1 --lua-init=@"..\\lua\\wssize-retry.lua" '
                      + (' ' + yws["extra"] if yws["extra"] else ""))
        yt_profile = ('--name=GooglevideoWS --filter-tcp=443 --hostlist-domains=googlevideo.com '
                      '--payload=all --lua-desync=wssize_first_retry '
                      '--lua-desync=wssize_fixer:wsize=1:scale=1 --payload=tls_client_hello '
                      + yws["actions"] + ' --new')
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            if line.strip() == "" or line.lstrip().startswith(";"):
                continue
            if capture == 0:
                if line[:6].lower() == "start " and "winws2.exe" in line:
                    line = line[line.find("winws2.exe") + len("winws2.exe"):].lstrip('"')
                    capture = 1
            if capture == 1:
                if line.endswith("^"):
                    line = line[:-1]
                else:
                    capture = 2
                line = line.strip()
                line = line.replace("^!", "!").replace("%BIN%", ".\\")
                line = line.replace("%LISTS%", "..\\lists\\")
                line = line.replace("%LUA%", "..\\lua\\")
                line = line.replace("%GameFilterTCP%", gf_tcp)
                line = line.replace("%GameFilterUDP%", gf_udp)
                line = line.replace("%GameFilter%", gf_tcp)
                line = line.replace("%YoutubeWSOptions%", yt_options)
                line = line.replace("%YoutubeWSProfile%", yt_profile)
                args.append(line)
    return args


def build_binpath(root, filename):
    args = parse_strategy(root, filename)
    args_str = " ".join(args)
    bin_path = '"%s\\winws2.exe" %s' % (os.path.join(root, "bin"), args_str)
    return bin_path, args


# Управление службой

def free_winws(job=None):
    """Закрыть чужие копии winws: вторая копия с тем же фильтром не запускается."""
    if process_running("winws.exe") or process_running("winws2.exe"):
        jlog(job, "Найден уже запущенный winws, закрываю...")
        stop_all_winws()
        for _ in range(20):
            time.sleep(0.5)
            if not (process_running("winws.exe") or process_running("winws2.exe")):
                return
        raise RuntimeError("Не удалось закрыть старый winws2. Перезагрузите компьютер и повторите")


def ensure_user_lists(root):
    """Пользовательские списки, которые обычно создаёт service.bat."""
    for name, text in (("ipset-exclude-user.txt", "203.0.113.113/32\n"),
                       ("list-general-user.txt", "domain.example.abc\n"),
                       ("list-exclude-user.txt", "domain.example.abc\n")):
        p = os.path.join(root, "lists", name)
        if os.path.isdir(os.path.dirname(p)) and not os.path.isfile(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)


def install_strategy(root, filename, job=None):
    bin_path, args = build_binpath(root, filename)
    cfg_set("process_cmd", ""); cfg_set("last_strategy", filename); save_config()
    jlog(job, "Стратегия: %s" % filename)
    jlog(job, "Аргументы (%d): %s" % (len(args), " ".join(args)[:400]))
    ensure_user_lists(root)
    run(["netsh", "interface", "tcp", "set", "global", "timestamps=enabled"], timeout=20)
    run(["net", "stop", "zapret"], timeout=30)
    run(["sc", "delete", "zapret"], timeout=30)
    time.sleep(1.0)
    free_winws(job)
    # без cmd-скрипта: нет лимита в 8191 символ и проблем с кавычками и кириллицей
    rc, out, err = run(["sc", "create", "zapret", "binPath=", bin_path,
                        "DisplayName=", "zapret", "start=", "auto"], timeout=30)
    jlog(job, "sc create: " + (out + err).strip())
    if rc != 0:
        raise RuntimeError("Не удалось создать службу (код %s): %s" % (rc, (out + err).strip()[:200]))
    run(["sc", "description", "zapret", "Zapret DPI bypass software"])
    run(["reg", "add", "HKLM\\System\\CurrentControlSet\\Services\\zapret", "/v",
         "zapret-discord-youtube", "/t", "REG_SZ", "/d", filename, "/f"])
    rc, out, err = run(["sc", "start", "zapret"], timeout=30)
    jlog(job, "sc start: " + (out + err).strip())
    for _ in range(10):
        time.sleep(1.0)
        if sc_query("zapret") != "START_PENDING":
            break
    if sc_query("zapret") not in ("RUNNING", "START_PENDING"):
        jlog(job, "Почему не стартовала служба:\n" + run(["sc", "query", "zapret"], timeout=15)[1].strip())
        free_winws(job)
        run(["sc", "delete", "zapret"], timeout=30)
        if launch_winws(bin_path):
            cfg_set("process_cmd", bin_path); cfg_set("process_strategy", filename)
            cfg_set("first_run_done", True); save_config()
            jlog(job, "Служба Windows не стартовала, winws2 запущен в фоне напрямую. "
                      "Чтобы он включался после перезагрузки, включите «Автозапуск»")
            return {"state": "RUNNING", "strategy": filename, "args": args}
        # запускаем winws2 напрямую, чтобы увидеть, на что он ругается
        _, out, err = run(bin_path, timeout=5, cwd=os.path.join(root, "bin"))
        why = (out + "\n" + err).strip()
        jlog(job, "Ответ winws2:\n" + why[-2000:], "ERROR")
        stop_all_winws()
        raise RuntimeError("winws2 не запустился: " + (why[-300:] or "нет вывода"))
    cfg_set("first_run_done", True)
    state = sc_query("zapret")
    return {"state": state, "strategy": filename, "args": args}


def remove_service(root, job=None):
    cfg_set("process_cmd", ""); save_config()
    jlog(job, "Остановка и удаление службы zapret...")
    run(["net", "stop", "zapret"], timeout=30)
    run(["sc", "delete", "zapret"], timeout=30)
    if process_running("winws.exe") or process_running("winws2.exe"):
        jlog(job, "Завершение процессов winws...")
        run(["taskkill", "/IM", "winws.exe", "/IM", "winws2.exe", "/F"], timeout=20)
    run(["net", "stop", "WinDivert"], timeout=20)
    if sc_query("WinDivert") != "NOT_INSTALLED":
        run(["sc", "delete", "WinDivert"], timeout=20)
    run(["net", "stop", "WinDivert14"], timeout=20)
    run(["sc", "delete", "WinDivert14"], timeout=20)
    return {"state": sc_query("zapret")}


def start_service(root, job=None):
    if not cfg_get("process_cmd") and sc_query("zapret") != "RUNNING":
        name = cfg_get("last_strategy") or "general.bat"
        jlog(job, "Запускаю стратегию %s" % name)
        return install_strategy(root, name, job)
    if sc_query("zapret") != "RUNNING":
        free_winws(job)
        if cfg_get("process_cmd"):
            ok = launch_winws(cfg_get("process_cmd"))
            return {"state": "RUNNING" if ok else "STOPPED"}
    rc, out, err = run(["sc", "start", "zapret"], timeout=30)
    time.sleep(1.0)
    return {"state": sc_query("zapret"), "rc": rc, "out": out, "err": err}


def stop_service(root, job=None):
    run(["net", "stop", "zapret"], timeout=30)
    if process_running("winws2.exe"):
        run(["taskkill", "/IM", "winws2.exe", "/F"], timeout=20)
    time.sleep(0.5)
    return {"state": sc_query("zapret")}


def check_and_start(root, job=None):
    """Кнопка «Запустить»: сначала проверить стратегию на сайтах и только потом ставить."""
    if sc_query("zapret") == "RUNNING":
        return {"state": "RUNNING"}
    names = [x["name"] for x in list_strategies(root)]
    if not names:
        raise RuntimeError("Стратегии не найдены, сначала скачайте zapret")
    memory = user_memory()
    first = [n for n in (memory["last"], memory["usual"], "general.bat") if n in names]
    order = list(dict.fromkeys(first + names))
    urls = [t.url for t in load_targets(root) if t.url]
    best, best_score = None, 0
    stop_service(root, job)
    try:
        for i, name in enumerate(order):
            if job:
                job["progress"] = int(i * 90 / len(order))
                job["current"] = name
            jlog(job, "Проверяю %s (%d из %d)" % (name, i + 1, len(order)))
            stop_all_winws()
            if not start_strategy_process(root, name):
                jlog(job, "  не запустилась")
                continue
            time.sleep(1.0)
            with ThreadPoolExecutor(8) as pool:
                checked = list(pool.map(lambda u: test_url(u, timeout=4), urls))
            score = sum(1 for r in checked if r["http"] or r["tls12"] or r["tls13"])
            jlog(job, "  открылось %d из %d" % (score, len(urls)))
            if score > best_score:
                best, best_score = name, score
            if score == len(urls):
                break
    finally:
        stop_all_winws()
    if not best:
        raise RuntimeError("Ни одна стратегия не открыла сайты. Проверьте интернет и запустите диагностику")
    jlog(job, "Выбрана %s: открылось %d из %d" % (best, best_score, len(urls)))
    result = install_strategy(root, best, job)
    remember_strategy(best)
    return result


def restart_service(root, job=None):
    stop_service(root, job)
    return start_service(root, job)


# Тесты соединения

class Target:
    def __init__(self, name, url="", ping=""):
        self.name = name
        self.url = url
        self.ping = ping


def load_targets(root):
    path = os.path.join(root, "utils", "targets.txt")
    targets = []
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                m = re.match(r'^(\w+)\s*=\s*"?([^"]+)"?\s*$', line)
                if not m:
                    continue
                name, val = m.group(1), m.group(2).strip()
                if val.upper().startswith("PING:"):
                    targets.append(Target(name, ping=val.split(":", 1)[1]))
                else:
                    targets.append(Target(name, url=val))
    except Exception:
        pass
    if not targets:
        targets = [
            Target("DiscordMain", url="https://discord.com"),
            Target("YouTubeWeb", url="https://www.youtube.com"),
            Target("GoogleMain", url="https://www.google.com"),
        ]
    return targets


def curl_binary():
    if is_windows:
        p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
        if os.path.isfile(p):
            return p
    return shutil.which("curl")


curl_errors = {6: "имя не находится в DNS", 7: "соединение отклонено", 28: "нет ответа за отведённое время",
               35: "обрывается защищённое соединение", 56: "соединение сброшено", 60: "подменён сертификат"}


def describe_results(results, dpi):
    """Человеческий итог: что не открылось, что открылось и что с этим делать."""
    groups, failed, partial = {}, [], []
    for r in results:
        if r.get("kind") != "url":
            continue
        group = next((g for g in ("Discord", "YouTube", "Google", "Cloudflare") if r["name"].startswith(g)), r["name"])
        answered = [k for k in ("http", "tls12", "tls13") if r.get(k)]
        total = groups.setdefault(group, [0, 0])
        total[1] += 1
        host = r["url"].split("//")[-1].strip("/")
        if answered:
            total[0] += 1
            if len(answered) + len(r.get("skipped", [])) < 3:
                partial.append(host)
        else:
            failed.append("%s (%s)" % (host, r.get("error") or "нет ответа"))
    lines = []
    if failed:
        lines.append("Не открываются: " + ", ".join(failed) + ".")
    if partial:
        lines.append("Открываются не по всем протоколам: " + ", ".join(partial) + ".")
    lines.append("Открылось: " + ", ".join("%s %d из %d" % (g, a, b) for g, (a, b) in groups.items()) + ".")
    pings = [r for r in results if r.get("kind") == "ping"]
    if pings and not any(r.get("ok") for r in pings):
        lines.append("Ping не проходит. Сайты от этого не зависят: ping часто просто закрыт.")
    if dpi in ("stalled", "partial", "fail"):
        lines.append("Загрузка обрывается на 16-20 КБ, это похоже на замедление провайдером.")
    if failed or dpi in ("stalled", "partial", "fail"):
        lines.append("Что делать: откройте «Стратегии» и нажмите «Подобрать автоматически».")
    return "\n".join(lines), failed


def test_url(url, timeout=5):
    res = {"http": None, "tls12": None, "tls13": None, "error": ""}
    curl = curl_binary()
    if curl:
        devnull = "NUL" if is_windows else "/dev/null"
        base = [curl, "-q", "--noproxy", "*", "-I", "-s", "-m", str(timeout),
                "--connect-timeout", "2", "-o", devnull, "-w", "%{http_code}"]
        variants = [
            ("http", ["--http1.1"]),
            ("tls12", ["--tlsv1.2", "--tls-max", "1.2"]),
            ("tls13", ["--tlsv1.3", "--tls-max", "1.3"]),
        ]
        with ThreadPoolExecutor(len(variants)) as pool:
            done = list(pool.map(lambda v: run(base + v[1] + [url], timeout=timeout + 4), variants))
        for (key, _), (rc, out, err) in zip(variants, done):
            code = (out or "").strip()
            if code and code != "000":
                res[key] = code
            elif rc in (2, 4):
                res.setdefault("skipped", []).append(key)
            elif not res["error"]:
                res["error"] = curl_errors.get(rc, "ошибка curl %s" % rc)
    else:
        try:
            ctx = ssl.create_default_context()
            req = urllib.request.Request(url, method="HEAD",
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                res["http"] = str(r.status)
                res["tls13"] = "200"
        except Exception as e:
            res["error"] = str(e)[:200]
    return res


def ping_host(host):
    if is_windows:
        cmd = ["ping", "-n", "2", "-w", "1500", host]
    else:
        cmd = ["ping", "-c", "2", "-W", "1", host]
    rc, out, err = run(cmd, timeout=10)
    txt = (out or "") + (err or "")
    # в каждой строке с ответом есть TTL, а подписи в итогах переведены на язык системы
    recv = len(re.findall(r"ttl[=:]\s*\d+", txt, re.I))
    loss = max(0, 2 - recv) * 50
    return {"sent": 2, "received": recv,
            "loss": loss, "ok": recv > 0, "raw": txt[-200:]}


def resolve_host(host):
    result = {"ok": False, "ips": [], "error": ""}
    box = {}

    def worker():
        try:
            infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
            box["ips"] = sorted(set(i[4][0] for i in infos))
        except Exception as e:
            box["error"] = str(e)

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    t.join(4.0)
    if t.is_alive():
        result["error"] = "timeout"
        return result
    if box.get("ips"):
        result.update({"ok": True, "ips": box["ips"][:6]})
    else:
        result["error"] = box.get("error", "no answer")
    return result


def dpi_freeze_check():
    """Эвристика: запрос диапазона 16-20 КБ с хостов Google/YouTube.
    Возвращает признак вероятной DPI-заморозки (приблизительно)."""
    curl = curl_binary()
    if not curl:
        return {"supported": False, "verdict": "unknown", "detail": "curl не найден"}
    devnull = "NUL" if is_windows else "/dev/null"
    url = "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"
    cmd = [curl, "-q", "--noproxy", "*", "-r", "0-20480", "-s", "-m", "8",
           "--connect-timeout", "3", "-o", devnull, "-w",
           "%{http_code} %{size_download} %{time_total} %{speed_download}"]
    rc, out, err = run(cmd + [url], timeout=12)
    parts = (out or "").strip().split()
    detail = "rc=%s out=%s err=%s" % (rc, (out or "").strip(), (err or "").strip()[:150])
    if len(parts) < 4:
        return {"supported": True, "verdict": "unknown", "detail": detail}
    code, size, ttime, speed = parts[0], parts[1], parts[2], parts[3]
    try:
        size_i = int(float(size))
    except Exception:
        size_i = 0
    if code == "000":
        return {"supported": True, "verdict": "fail", "detail": detail}
    if rc == 18 or size_i == 0:
        return {"supported": True, "verdict": "stalled", "detail": detail}
    if size_i < 20480:
        return {"supported": True, "verdict": "partial", "detail": detail}
    return {"supported": True, "verdict": "ok", "detail": detail}


def run_quick_test(job):
    root = zapret_dir
    jlog(job, "=== Быстрый тест соединения ===")
    results = []
    targets = load_targets(root)
    jlog(job, "Цели загружены: %d" % len(targets))

    for h in ["discord.com", "youtube.com", "www.google.com"]:
        r = resolve_host(h)
        results.append({"name": "DNS " + h, "kind": "dns", **r})
        jlog(job, "DNS %s: %s" % (h, ", ".join(r["ips"]) if r["ok"] else "ОШИБКА " + r["error"]))

    for ip in ["1.1.1.1", "8.8.8.8"]:
        r = ping_host(ip)
        results.append({"name": "Ping " + ip, "kind": "ping", **r})
        jlog(job, "Ping %s: получено %s/2" % (ip, r["received"]))

    jlog(job, "Проверяю сайты одновременно...")
    with ThreadPoolExecutor(8) as pool:
        done = {t.url: pool.submit(test_url, t.url) for t in targets if not t.ping}
    for t in targets:
        if t.ping:
            r = ping_host(t.ping)
            results.append({"name": t.name, "kind": "ping", **r})
            jlog(job, "%s: ping %s" % (t.name, "OK" if r["ok"] else "нет"))
            continue
        r = done[t.url].result()
        ok = any(r.get(k) for k in ("http", "tls12", "tls13"))
        results.append({"name": t.name, "kind": "url", "url": t.url, **r})
        jlog(job, "%s (%s): %s" % (t.name, t.url,
                                   "OK " + str([r.get(k) for k in ('http','tls12','tls13') if r.get(k)])
                                   if ok else "ОШИБКА " + (r.get("error") or "")))

    dpi = dpi_freeze_check()
    jlog(job, "Проверка DPI-заморозки: %s (%s)" % (dpi["verdict"], dpi["detail"]))
    results.append({"name": "DPI 16-20KB", "kind": "dpi", **dpi})

    ping_ok = any(r.get("ok") for r in results if r["kind"] == "ping")
    url_ok = any(r.get("kind") == "url" and any(r.get(k) for k in ("http", "tls12", "tls13"))
                 for r in results)
    discord_ok = any(r.get("kind") == "url" and "discord" in r.get("url", "").lower()
                     and any(r.get(k) for k in ("http", "tls12", "tls13")) for r in results)
    youtube_ok = any(r.get("kind") == "url" and ("youtube" in r.get("url", "").lower()
                      or "ytimg" in r.get("url", "") or "googlevideo" in r.get("url", ""))
                      and any(r.get(k) for k in ("http", "tls12", "tls13")) for r in results)
    dns_ok = all(r.get("ok") for r in results if r["kind"] == "dns")

    text, failed = describe_results(results, dpi["verdict"])
    if not ping_ok and not url_ok:
        verdict = "no_internet"
        text = "Не открылся ни один сайт и не прошёл ни один ping. Проверьте кабель или Wi-Fi и роутер."
    elif not dns_ok:
        verdict = "dns_problem"
        text = "DNS не находит часть сайтов, включите Secure DNS в браузере.\n" + text
    elif failed:
        verdict = "blocked"
    elif dpi["verdict"] in ("stalled", "partial", "fail"):
        verdict = "dpi_suspected"
    else:
        verdict = "ok"
    jlog(job, "Итог: %s" % text)
    return {"results": results, "verdict": verdict, "text": text,
            "summary": {"ping": ping_ok, "dns": dns_ok, "internet": ping_ok or url_ok,
                        "discord": discord_ok, "youtube": youtube_ok, "dpi": dpi["verdict"]},
            "checked_at": now_ts()}


# Полный тест стратегий

def stop_all_winws():
    run(["taskkill", "/IM", "winws.exe", "/IM", "winws2.exe", "/F"], timeout=20)


def start_strategy_process(root, filename):
    bat = os.path.join(root, filename)
    env = dict(os.environ)
    env["NO_UPDATE_CHECK"] = "1"
    try:
        subprocess.Popen(["cmd", "/c", bat], cwd=root, env=env,
                         creationflags=hidden_window if is_windows else 0,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return False
    for _ in range(25):
        time.sleep(0.2)
        if process_running("winws2.exe"):
            return True
    return process_running("winws2.exe")


def score_targets(results):
    score = 0
    for r in results:
        if r.get("kind") == "url" and any(r.get(k) for k in ("http", "tls12", "tls13")):
            score += 1
    return score


def run_full_test(job, configs, auto_install):
    root = zapret_dir
    jlog(job, "=== Полный тест стратегий ===")
    jlog(job, "Режим: %s, автоустановка лучшей: %s" %
           ("все конфиги" if configs == "all" else "выбранные", "да" if auto_install else "нет"))
    all_strats = [s["name"] for s in list_strategies(root)]
    if configs == "all":
        selected = all_strats
    else:
        selected = [c for c in configs if c in all_strats]
    if not selected:
        raise RuntimeError("Не выбрано ни одной стратегии")

    targets = load_targets(root)
    url_targets = [t for t in targets if t.url]
    jlog(job, "Стратегий: %d, целей: %d" % (len(selected), len(url_targets)))

    prev_strategy = get_strategy_name(root)
    prev_state = sc_query("zapret")
    jlog(job, "Предыдущая стратегия: %s (служба: %s)" % (prev_strategy or "—", prev_state))

    # останавливаем службу, чтобы bat-файлы могли запускаться
    stop_service(root, job)
    stop_all_winws()
    time.sleep(1.0)

    table = []
    best = None
    total = len(selected)
    try:
        job["table"] = table
        for idx, name in enumerate(selected, 1):
            job["current"] = name
            job["progress"] = int((idx - 1) * 90 / total)
            jlog(job, "")
            jlog(job, "[%d/%d] %s" % (idx, total, name))
            started = start_strategy_process(root, name)
            if not started:
                jlog(job, "  не удалось запустить (winws2 не появился) — пропуск")
                table.append({"name": name, "score": 0, "total": len(url_targets),
                              "results": [], "started": False})
                continue
            time.sleep(1.0)
            results = []
            jlog(job, "  проверяю сайты одновременно (%d)..." % len(url_targets))
            with ThreadPoolExecutor(8) as pool:
                checked = list(pool.map(lambda t: test_url(t.url, timeout=4), url_targets))
            for t, r in zip(url_targets, checked):
                ok = any(r.get(k) for k in ("http", "tls12", "tls13"))
                results.append({"name": t.name, "kind": "url", "url": t.url, "ok": ok, **r})
                jlog(job, "  %-22s %s" % (t.name, "OK" if ok else "нет"))
            score = score_targets(results)
            table.append({"name": name, "score": score, "total": len(url_targets),
                          "results": results, "started": True})
            jlog(job, "  Итого: %d/%d" % (score, len(url_targets)))
            if best is None or score > best["score"]:
                best = {"name": name, "score": score}
            stop_all_winws()
            time.sleep(0.5)
    except BaseException:  # отмена или сбой: вернуть обход, который работал до теста
        stop_all_winws()
        time.sleep(0.5)
        if prev_state == "RUNNING":
            if cfg_get("process_cmd"):
                launch_winws(cfg_get("process_cmd"))
            else:
                run(["sc", "start", "zapret"], timeout=20)
        raise
    stop_all_winws()
    time.sleep(0.5)

    job["progress"] = 90
    installed = None
    if auto_install and best and best["score"] > 0:
        jlog(job, "")
        jlog(job, "Устанавливаю лучшую стратегию: %s (%d/%d)" %
               (best["name"], best["score"], len(url_targets)))
        try:
            installed = install_strategy(root, best["name"], job)
        except Exception as e:
            jlog(job, "Ошибка установки: %s" % e, "ERROR")
            installed = None
    elif prev_strategy and prev_state not in ("NOT_INSTALLED", "UNSUPPORTED"):
        jlog(job, "Возвращаю прежнюю стратегию: %s" % prev_strategy)
        try:
            install_strategy(root, prev_strategy, job)
        except Exception as e:
            jlog(job, "Не удалось вернуть стратегию: %s" % e, "ERROR")
    else:
        jlog(job, "Служба не установлена — оставляю остановленной")

    job["progress"] = 100
    jlog(job, "")
    jlog(job, "=== Тест завершён. Лучшая: %s (%s/%s) ===" %
           (best["name"] if best else "—", best["score"] if best else 0, len(url_targets)))
    return {"table": table, "best": best, "installed": installed,
            "targets": len(url_targets), "finished_at": now_ts()}


# Диагностика

state_names = {"RUNNING": "работает", "STOPPED": "остановлена", "NOT_INSTALLED": "не загружен",
               "START_PENDING": "запускается", "STOP_PENDING": "останавливается"}


def run_diagnostics(job, auto_fix=None):
    root = zapret_dir
    if auto_fix is None:
        auto_fix = bool(cfg_get("auto_fix", True))
    jlog(job, "=== Диагностика ===")
    issues = []

    def add(level, title, detail="", fix=None, fix_label=""):
        issues.append({"level": level, "title": title, "detail": detail,
                       "fix": fix, "fix_label": fix_label})
        jlog(job, "[%s] %s %s" % (level.upper(), title, detail))

    if not is_windows:
        add("warn", "Не Windows", "Диагностика служб доступна только в Windows.", None)

    # BFE
    if is_windows:
        state = sc_query("BFE")
        if state == "RUNNING":
            add("ok", "База фильтрации (BFE)", "работает")
        else:
            add("error", "База фильтрации (BFE) не работает",
                "BFE необходим для работы zapret.", "start_bfe", "Запустить BFE")

    # прокси
    proxy_enabled = False
    proxy_server = ""
    if is_windows:
        out = reg_query(r"HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings", "ProxyEnable")
        m = re.search(r"0x([0-9a-fA-F]+)", out)
        if m:
            proxy_enabled = int(m.group(1), 16) == 1
        if proxy_enabled:
            out2 = reg_query(r"HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings", "ProxyServer")
            m2 = re.search(r"REG_SZ\s+(.+?)\s*$", out2, re.M)
            proxy_server = m2.group(1).strip() if m2 else ""
    if proxy_enabled:
        add("warn", "Включён системный прокси", proxy_server or "адрес не найден",
            "disable_proxy", "Отключить прокси")
    else:
        add("ok", "Прокси", "системный прокси не включён")

    # TCP timestamps
    ts_ok = False
    if is_windows:
        rc, out, err = run(["netsh", "interface", "tcp", "show", "global"], timeout=20)
        ts_ok = timestamps_enabled(out)
    if is_windows:
        if ts_ok:
            add("ok", "TCP timestamps", "включены")
        else:
            add("warn", "TCP timestamps выключены", "включаю автоматически...",
                "tcp_timestamps", "Включить TCP timestamps")
            if auto_fix:
                r = fix_tcp_timestamps()
                if r:
                    add("ok", "TCP timestamps", "включены автоматически")
                else:
                    add("error", "TCP timestamps", "не удалось включить автоматически")

    # процесс Adguard
    if process_running("AdguardSvc.exe") or process_running("AdGuard.exe"):
        add("warn", "Найден AdGuard", "может конфликтовать с Discord", None)
    else:
        add("ok", "AdGuard", "не найден")

    # конфликтующие службы
    if is_windows:
        conflicts = []
        for svc in ["Killer", "Intel Connectivity", "TracSrvWrapper", "EPWD",
                    "SmartByte", "GoodbyeDPI", "discordfix_zapret", "winws1", "winws2"]:
            rc, out, err = run(["sc", "query", svc], timeout=10)
            if rc == 0:  # подписи в выводе переведены, смотрим только на код
                conflicts.append(svc)
        bypass = [c for c in conflicts if c in bypass_services]
        others = [c for c in conflicts if c not in bypass_services]
        if bypass:
            if auto_fix:
                remove_conflicts(bypass)
                add("ok", "Другие обходы", "удалены: " + ", ".join(bypass))
            else:
                add("error", "Мешают другие обходы", ", ".join(bypass), "remove_conflicts", "Удалить их")
        if others:  # это чужие программы и VPN, сами их не трогаем
            add("warn", "Службы, которые могут мешать", ", ".join(others) + ". Если обход не работает, отключите эти программы.")
        if not conflicts:
            add("ok", "Конфликтующие службы", "не найдены")

    # кириллица в пути
    if zapret_dir and re.search(r"[а-яА-ЯёЁ]", zapret_dir):
        add("warn", "Путь содержит кириллицу", zapret_dir, None)
    else:
        add("ok", "Путь установки", "без кириллицы")

    # OneDrive
    if zapret_dir and "onedrive" in zapret_dir.lower():
        add("warn", "Папка OneDrive", "zapret находится в OneDrive — это может мешать работе. Лучше перенести, например, в C:\\zapret", None)

    # WinDivert
    if is_windows:
        if process_running("winws2.exe"):
            add("ok", "winws2.exe", "работает")
        else:
            add("warn", "winws2.exe не работает", "обход не активен")
        wstate = sc_query("WinDivert")
        if wstate == "RUNNING" and not process_running("winws2.exe"):
            add("warn", "WinDivert активен без winws2", "остаточный конфликт",
                "reset_windivert", "Сбросить WinDivert")
        else:
            add("ok", "WinDivert", state_names.get(wstate, wstate))
        if not os.path.isfile(os.path.join(root, "bin", "WinDivert64.sys")):
            add("error", "WinDivert64.sys не найден", "файл драйвера отсутствует")
        else:
            add("ok", "WinDivert64.sys", "найден")

    # DNS over HTTPS
    doh = 0
    if is_windows:
        rc, out, err = run(["powershell", "-NoProfile", "-Command",
                            "Get-ChildItem -Recurse -Path 'HKLM:System\\CurrentControlSet\\Services\\Dnscache\\InterfaceSpecificParameters\\' "
                            "-ErrorAction SilentlyContinue | Get-ItemProperty | "
                            "Where-Object { $_.DohFlags -gt 0 } | Measure-Object | "
                            "Select-Object -ExpandProperty Count"], timeout=25)
        try:
            doh = int((out or "0").strip())
        except Exception:
            doh = 0
    if doh > 0:
        add("ok", "Secure DNS", "настроен в системе")
    else:
        add("warn", "Secure DNS не настроен",
            "включите DNS-over-HTTPS в браузере (dns.google) — это важно для YouTube", None)

    # hosts
    if is_windows:
        hosts_path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                  "System32", "drivers", "etc", "hosts")
        try:
            with open(hosts_path, "r", encoding="utf-8", errors="replace") as f:
                htxt = "".join(l for l in f if not l.lstrip().startswith("#")).lower()
            if "youtube.com" in htxt or "youtu.be" in htxt:
                add("warn", "hosts содержит записи YouTube", "может мешать работе",
                    "fix_hosts", "Исправить hosts")
            else:
                add("ok", "hosts", "без лишних записей YouTube")
        except Exception:
            pass

    # состояние службы
    state = sc_query("zapret")
    strat = get_strategy_name(root)
    if state == "RUNNING":
        add("ok", "Служба zapret", "работает" + (", стратегия " + strat if strat else ""))
    elif state == "NOT_INSTALLED":
        add("warn", "Служба zapret не установлена", "выберите стратегию и установите её",
            None)
    else:
        add("warn", "Служба zapret", state_names.get(state, state))

    # авто-исправления при проблемах связи
    if auto_fix and is_windows:
        jlog(job, "Авто-исправление: очистка DNS и перезапуск службы при необходимости...")
        run(["ipconfig", "/flushdns"], timeout=20)
        if state in ("STOPPED", "STOP_PENDING") and strat:
            start_service(root, job)

    if is_windows:
        add("ok", "Кэш Discord", "очистите, если Discord не подключается. Discord закроется.",
            "clear_discord_cache", "Очистить кэш")

    counts = {"ok": 0, "warn": 0, "error": 0}
    for i in issues:
        counts[i["level"]] = counts.get(i["level"], 0) + 1
    jlog(job, "Итог диагностики: ок=%d, предупреждений=%d, ошибок=%d" %
           (counts["ok"], counts["warn"], counts["error"]))
    return {"issues": issues, "counts": counts, "checked_at": now_ts()}


def timestamps_enabled(out):
    # в netsh на любом языке строка про метки времени содержит "1323"
    return bool(re.search(r"(1323|timestamps)[^\n]*:\s*(enabled|allowed|включен|разрешен)", out or "", re.I))


def clean_hosts(path):
    """Убрать из hosts записи YouTube, оригинал сохранить рядом с настройками."""
    with open(path, "rb") as f:
        raw = f.read()
    keep = [l for l in raw.splitlines(True)
            if l.lstrip().startswith(b"#") or not (b"youtube.com" in l.lower() or b"youtu.be" in l.lower())]
    with open(os.path.join(data_dir, "hosts.backup"), "wb") as f:
        f.write(raw)
    with open(path, "wb") as f:
        f.write(b"".join(keep))
    return len(raw.splitlines()) - len(keep)


def fix_tcp_timestamps():
    if not is_windows:
        return False
    rc, out, err = run(["netsh", "interface", "tcp", "set", "global", "timestamps=enabled"], timeout=20)
    return rc == 0


bypass_services = ["GoodbyeDPI", "discordfix_zapret", "winws1", "winws2"]


def remove_conflicts(services):
    for svc in services:
        run(["net", "stop", svc], timeout=20)
        run(["sc", "delete", svc], timeout=20)
    run(["net", "stop", "WinDivert"], timeout=20)
    run(["sc", "delete", "WinDivert"], timeout=20)
    run(["net", "stop", "WinDivert14"], timeout=20)
    run(["sc", "delete", "WinDivert14"], timeout=20)


def clear_discord_cache(job=None):
    if not is_windows:
        return {"ok": False, "detail": "не Windows"}
    import glob
    base = os.environ.get("APPDATA", "")
    cleared = []
    for name, proc in [("Discord", "Discord.exe"), ("Discord PTB", "DiscordPTB.exe"),
                       ("Discord Canary", "DiscordCanary.exe"),
                       ("Discord Development", "DiscordDevelopment.exe")]:
        d = os.path.join(base, name.replace("Discord ", "discord").replace("Discord", "discord").lower())
        # точные имена папок
        folder = {"Discord": "discord", "Discord PTB": "discordptb",
                  "Discord Canary": "discordcanary", "Discord Development": "discorddevelopment"}[name]
        d = os.path.join(base, folder)
        if not os.path.isdir(d):
            continue
        if process_running(proc):
            run(["taskkill", "/IM", proc, "/F"], timeout=15)
        for sub in ["Cache", "Code Cache", "GPUCache"]:
            p = os.path.join(d, sub)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
                cleared.append(p)
    return {"ok": True, "cleared": cleared}


def reset_windivert(job=None):
    run(["net", "stop", "WinDivert"], timeout=20)
    run(["sc", "delete", "WinDivert"], timeout=20)
    run(["net", "stop", "WinDivert14"], timeout=20)
    run(["sc", "delete", "WinDivert14"], timeout=20)
    return {"ok": True}


def apply_fix(fix_id, job=None):
    if fix_id == "tcp_timestamps":
        return {"ok": fix_tcp_timestamps(), "detail": "TCP timestamps"}
    if fix_id == "flush_dns":
        rc, out, err = run(["ipconfig", "/flushdns"], timeout=20)
        return {"ok": rc == 0, "detail": (out or "").strip()}
    if fix_id == "reset_windivert":
        return reset_windivert(job)
    if fix_id == "remove_conflicts":
        remove_conflicts(bypass_services)
        return {"ok": True, "detail": "конфликтующие службы удалены"}
    if fix_id == "clear_discord_cache":
        return clear_discord_cache(job)
    if fix_id == "fix_hosts":
        path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "drivers", "etc", "hosts")
        removed = clean_hosts(path)
        run(["ipconfig", "/flushdns"], timeout=20)
        return {"ok": True, "detail": "убрано строк: %d" % removed}
    if fix_id == "start_bfe":
        rc, out, err = run(["net", "start", "BFE"], timeout=30)
        return {"ok": rc == 0, "detail": (err or out).strip()}
    if fix_id == "disable_proxy":
        rc, out, err = run(["reg", "add", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings",
                            "/v", "ProxyEnable", "/t", "REG_DWORD", "/d", "0", "/f"], timeout=20)
        return {"ok": rc == 0, "detail": (err or out).strip()}
    if fix_id == "update_ipset":
        return ipset_update(job)
    if fix_id == "restart_service":
        return restart_service(zapret_dir, job)
    if fix_id == "start_service":
        return start_service(zapret_dir, job)
    if fix_id == "stop_service":
        return stop_service(zapret_dir, job)
    return {"ok": False, "detail": "неизвестное исправление: %s" % fix_id}


# Списки, hosts, настройки

def http_get(url, timeout=15, headers=None):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "zapret-web/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_raw(owner, repo, branch, path, timeout=15):
    url = "https://raw.githubusercontent.com/%s/%s/%s/%s" % (owner, repo, branch, path)
    return http_get(url, timeout=timeout)


def ipset_update(job=None):
    root = zapret_dir
    owner, repo, branch = cfg_get("repo_owner"), cfg_get("repo_name"), cfg_get("repo_branch")
    jlog(job, "Обновление ipset из %s/%s@%s..." % (owner, repo, branch))
    data = fetch_raw(owner, repo, branch, ".service/ipset-service.txt", timeout=25)
    text = data.decode("utf-8", errors="replace")
    lines = [l for l in text.replace("\r", "").split("\n") if l.strip()]
    jlog(job, "Загружено строк: %d" % len(lines))
    list_path = os.path.join(root, "lists", "ipset-all.txt")
    backup = os.path.join(root, "lists", "ipset-all.txt.backup")
    cur = ipset_status(root)
    with open(backup, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")
    with open(list_path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")
    jlog(job, "IPSet переключён в режим loaded (was %s)" % cur["mode"])
    return {"ok": True, "lines": len(lines), "mode": "loaded"}


def ipset_set_mode(mode, job=None):
    root = zapret_dir
    list_path = os.path.join(root, "lists", "ipset-all.txt")
    backup = os.path.join(root, "lists", "ipset-all.txt.backup")
    cur = ipset_status(root)
    if mode == cur["mode"]:
        return {"ok": True, "mode": mode, "changed": False}
    if mode == "none":
        if os.path.isfile(list_path):
            if os.path.isfile(backup):
                os.remove(backup)
            os.rename(list_path, backup)
        with open(list_path, "w", encoding="utf-8", newline="\r\n") as f:
            f.write("203.0.113.113/32\n")
    elif mode == "any":
        with open(list_path, "w", encoding="utf-8") as f:
            f.write("")
    elif mode == "loaded":
        if os.path.isfile(backup):
            if os.path.isfile(list_path):
                os.remove(list_path)
            os.rename(backup, list_path)
        else:
            return {"ok": False, "detail": "нет резервной копии ipset-all.txt.backup — обновите список"}
    else:
        return {"ok": False, "detail": "неизвестный режим: %s" % mode}
    return {"ok": True, "mode": ipset_status(root)["mode"], "changed": True}


def set_game_filter(mode, job=None):
    root = zapret_dir
    st = game_filter_status(root)
    path = os.path.join(root, "utils", "game_filter.enabled")
    if mode == "disabled":
        try:
            os.remove(path)
        except Exception:
            pass
        return {"ok": True, "mode": "disabled"}
    tcp = st.get("tcp") or "1024-65535"
    udp = st.get("udp") or "1024-65535"
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("mode=%s\r\ntcp=%s\r\nudp=%s\r\n" % (mode, tcp, udp))
    return {"ok": True, "mode": mode}


def set_youtube_ws(mode, job=None):
    root = zapret_dir
    path = os.path.join(root, "utils", "youtube_ws.enabled")
    if mode == "disabled":
        try:
            os.remove(path)
        except Exception:
            pass
        return {"ok": True, "mode": "disabled"}
    if mode not in youtube_modes:
        return {"ok": False, "detail": "неизвестный режим: %s" % mode}
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("mode=%s\r\n" % mode)
    return {"ok": True, "mode": mode}


def set_check_updates(enabled, job=None):
    root = zapret_dir
    path = os.path.join(root, "utils", "check_updates.enabled")
    if enabled:
        with open(path, "w", encoding="utf-8") as f:
            f.write("ENABLED\n")
    else:
        try:
            os.remove(path)
        except Exception:
            pass
    return {"ok": True, "enabled": enabled}


hosts_begin = "# BEGIN zapret-web hosts"
hosts_end = "# END zapret-web hosts"


def hosts_update(job=None, apply=True):
    root = zapret_dir
    owner, repo, branch = cfg_get("repo_owner"), cfg_get("repo_name"), cfg_get("repo_branch")
    jlog(job, "Загрузка hosts из репозитория...")
    data = fetch_raw(owner, repo, branch, ".service/hosts", timeout=20)
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()
    lines = [l for l in text.split("\n") if l.strip()]
    jlog(job, "Загружено записей: %d" % len(lines))
    if not apply:
        return {"ok": True, "dry_run": True, "lines": len(lines)}
    if not is_windows:
        return {"ok": False, "detail": "hosts можно менять только в Windows"}
    hosts_path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                              "System32", "drivers", "etc", "hosts")
    try:
        with open(hosts_path, "r", encoding="utf-8", errors="replace") as f:
            current = f.read()
    except Exception:
        current = ""
    # удаляем прежний блок zapret-web
    pattern = re.compile(re.escape(hosts_begin) + r".*?" + re.escape(hosts_end) + r"[^\n]*\n?",
                         re.S)
    current = pattern.sub("", current)
    if not current.endswith("\n") and current:
        current += "\n"
    block = "\n%s\n%s\n%s\n" % (hosts_begin, "\n".join(lines), hosts_end)
    try:
        with open(hosts_path, "w", encoding="utf-8") as f:
            f.write(current + block)
    except Exception as e:
        return {"ok": False, "detail": "не удалось записать hosts (нужен администратор): %s" % e}
    run(["ipconfig", "/flushdns"], timeout=20)
    jlog(job, "hosts обновлён")
    return {"ok": True, "lines": len(lines)}


# Обновление из GitHub

def github_api(url, timeout=15):
    return json.loads(http_get(url, timeout=timeout,
                               headers={"User-Agent": "zapret-web/1.0",
                                        "Accept": "application/vnd.github+json"}).decode("utf-8"))


def get_remote_info():
    owner, repo, branch = cfg_get("repo_owner"), cfg_get("repo_name"), cfg_get("repo_branch")
    out = {"version": "", "commit": "", "commit_date": "", "error": ""}
    try:
        data = github_api("https://api.github.com/repos/%s/%s/commits/%s" % (owner, repo, branch))
        out["commit"] = data.get("sha", "")
        out["commit_date"] = (data.get("commit", {}).get("committer", {}) or {}).get("date", "")
    except Exception as e:
        out["error"] = "commit: %s" % e
        # падение на git ls-remote — не тратит лимит API GitHub
        try:
            rc, so, _ = run(["git", "ls-remote", "https://github.com/%s/%s.git" % (owner, repo),
                             "refs/heads/%s" % branch], cwd=app_dir, timeout=30)
            if rc == 0 and so.strip():
                out["commit"] = so.strip().split()[0]
            else:
                out["error"] += "; ls-remote rc=%d" % rc
        except Exception as e2:
            out["error"] += "; ls-remote: %s" % e2
    try:
        raw = fetch_raw(owner, repo, branch, ".service/version.txt", timeout=10)
        out["version"] = raw.decode("utf-8-sig").strip()
    except Exception as e:
        out["error"] = (out["error"] + "; " if out["error"] else "") + "version: %s" % e
    return out


def check_updates(job=None):
    remote = get_remote_info()
    local_version = read_local_version(zapret_dir) if zapret_dir else ""
    installed_commit = cfg_get("installed_commit", "")
    commit_known = bool(installed_commit)
    update_available = False
    if remote.get("commit") and installed_commit:
        update_available = remote["commit"] != installed_commit
    elif remote.get("version") and local_version:
        update_available = remote["version"] != local_version
    if not commit_known:
        # первый запуск: локальный коммит неизвестен, предлагаем обновиться и зафиксировать базовую линию
        update_available = True
    cfg_set("last_update_check", now_ts())
    cfg_set("remote_version", remote.get("version", ""))
    cfg_set("remote_commit", remote.get("commit", ""))
    cfg_set("remote_commit_date", remote.get("commit_date", ""))
    save_config()
    result = {"remote": remote, "local_version": local_version,
              "installed_commit": installed_commit, "commit_known": commit_known,
              "update_available": update_available,
              "mode": cfg_get("update_mode")}
    jlog(job, "Проверка обновлений: локальная %s, удалённая %s, коммит %s, доступно=%s" %
           (local_version, remote.get("version"), remote.get("commit", "")[:10], update_available))
    return result


def download_with_progress(url, dest, job=None, timeout=20):
    began = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": "zapret-web/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        total = int(r.headers.get("Content-Length", 0) or 0)
        done = 0
        last = 0
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if job:
                    if job.get("cancel") or time.time() - began > 600:
                        raise RuntimeError("Отменено или загрузка дольше 10 минут")
                    job["beat"] = time.time()
                    job["current"] = "скачано %.1f МБ" % (done / 1048576)
                if total and job:
                    pct = int(done * 100 / total)
                    if pct >= last + 10:
                        last = pct
                        job["progress"] = min(pct, 90)
                        jlog(job, "загрузка: %d%%" % pct)
    return dest


def apply_update(job=None):
    root = zapret_dir
    owner, repo, branch = cfg_get("repo_owner"), cfg_get("repo_name"), cfg_get("repo_branch")
    mode = cfg_get("update_mode", "branch")
    jlog(job, "=== Обновление компонентов (%s) ===" % mode)
    if mode == "release":
        rel = github_api("https://api.github.com/repos/%s/%s/releases/latest" % (owner, repo))
        tag = rel.get("tag_name", "")
        assets = [a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".zip")]
        if not assets:
            raise RuntimeError("В релизе нет zip-архива")
        asset = assets[0]
        url = asset["browser_download_url"]
        digest = (asset.get("digest") or "").replace("sha256:", "")
        jlog(job, "Релиз: %s, файл: %s" % (tag, asset.get("name")))
    else:
        tag = branch
        url = "https://codeload.github.com/%s/%s/zip/refs/heads/%s" % (owner, repo, branch)
        digest = ""
        jlog(job, "Ветка: %s" % branch)

    tmpdir = tempfile.mkdtemp(prefix="zapret_update_")
    zip_path = os.path.join(tmpdir, "update.zip")
    try:
        download_with_progress(url, zip_path, job)
        if digest:
            h = hashlib.sha256(open(zip_path, "rb").read()).hexdigest()
            if h.lower() != digest.lower():
                raise RuntimeError("Несовпадение SHA256 архива: %s != %s" % (h, digest))
            jlog(job, "SHA256 архива проверен")
        with zipfile.ZipFile(zip_path) as z:
            bad = z.testzip()
            if bad:
                raise RuntimeError("Архив повреждён: %s" % bad)
            z.extractall(tmpdir)
        # найти корневую папку архива
        entries = [e for e in os.listdir(tmpdir) if os.path.isdir(os.path.join(tmpdir, e))]
        src = os.path.join(tmpdir, entries[0]) if len(entries) == 1 else tmpdir
        jlog(job, "Архив распакован: %s" % os.path.basename(src))

        was_running = sc_query("zapret") == "RUNNING"
        if was_running:
            jlog(job, "Останавливаю службу для обновления...")
            stop_service(root, job)

        # резервная копия
        backup = os.path.join(backup_dir, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        os.makedirs(backup, exist_ok=True)
        for item in ["bin", "lua", "lists", "utils", ".service"]:
            s = os.path.join(root, item)
            if os.path.isdir(s):
                shutil.copytree(s, os.path.join(backup, item),
                                ignore=shutil.ignore_patterns("*-user.txt", "*.enabled",
                                                              "test results", "__pycache__"))
        for f in os.listdir(root):
            if f.lower().endswith(".bat"):
                try:
                    shutil.copy2(os.path.join(root, f), os.path.join(backup, f))
                except Exception:
                    pass
        jlog(job, "Резервная копия: %s" % backup)

        copied = []
        # bin
        s = os.path.join(src, "bin")
        if os.path.isdir(s):
            os.makedirs(os.path.join(root, "bin"), exist_ok=True)
            for f in os.listdir(s):
                shutil.copy2(os.path.join(s, f), os.path.join(root, "bin", f))
                copied.append("bin/" + f)
        # lua
        s = os.path.join(src, "lua")
        if os.path.isdir(s):
            os.makedirs(os.path.join(root, "lua"), exist_ok=True)
            for f in os.listdir(s):
                shutil.copy2(os.path.join(s, f), os.path.join(root, "lua", f))
                copied.append("lua/" + f)
        # lists (без пользовательских и текущего режима)
        s = os.path.join(src, "lists")
        if os.path.isdir(s):
            os.makedirs(os.path.join(root, "lists"), exist_ok=True)
            for f in os.listdir(s):
                if f.endswith("-user.txt") or f == "ipset-all.txt":
                    continue
                shutil.copy2(os.path.join(s, f), os.path.join(root, "lists", f))
                copied.append("lists/" + f)
        # utils (без флагов и результатов)
        s = os.path.join(src, "utils")
        if os.path.isdir(s):
            os.makedirs(os.path.join(root, "utils"), exist_ok=True)
            for f in os.listdir(s):
                if f.endswith(".enabled") or f.lower() == "test results":
                    continue
                shutil.copy2(os.path.join(s, f), os.path.join(root, "utils", f))
                copied.append("utils/" + f)
        # .service
        s = os.path.join(src, ".service")
        if os.path.isdir(s):
            os.makedirs(os.path.join(root, ".service"), exist_ok=True)
            for f in os.listdir(s):
                shutil.copy2(os.path.join(s, f), os.path.join(root, ".service", f))
                copied.append(".service/" + f)
        # *.bat в корне
        for f in os.listdir(src):
            if f.lower().endswith(".bat"):
                shutil.copy2(os.path.join(src, f), os.path.join(root, f))
                copied.append(f)
        # README / LICENSE
        for f in ["README.md", "LICENSE.txt"]:
            sp = os.path.join(src, f)
            if os.path.isfile(sp):
                shutil.copy2(sp, os.path.join(root, f))
                copied.append(f)

        jlog(job, "Скопировано файлов: %d" % len(copied))

        # зафиксировать коммит
        remote = get_remote_info()
        cfg_set("installed_commit", remote.get("commit", ""))
        cfg_set("installed_version", remote.get("version", read_local_version(root)))
        cfg_set("first_run_done", True)
        cfg_set("remote_version", remote.get("version", ""))
        cfg_set("remote_commit", remote.get("commit", ""))
        cfg_set("remote_commit_date", remote.get("commit_date", ""))
        status_cache["remote"] = {
            "version": remote.get("version", ""),
            "commit": remote.get("commit", ""),
            "commit_date": remote.get("commit_date", ""),
            "error": remote.get("error", "")}
        status_cache["update_available"] = False
        save_config()

        if was_running:
            jlog(job, "Перезапуск службы...")
            start_service(root, job)

        jlog(job, "Обновление завершено. Версия: %s" % read_local_version(root))
        return {"ok": True, "copied": len(copied), "backup": backup,
                "version": read_local_version(root), "commit": remote.get("commit", ""),
                "was_running": was_running}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# Джобы

def jlog(job, msg, level="INFO"):
    if job is None:
        return
    if job.get("cancel"):
        raise RuntimeError("Отменено")
    job["beat"] = time.time()
    line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg)
    with jobs_lock:
        job["log"].append(line)
        if len(job["log"]) > 3000:
            del job["log"][:1500]
    log(msg, level)


def new_job(jtype, title=""):
    jid = uuid.uuid4().hex[:12]
    job = {"id": jid, "type": jtype, "title": title, "status": "running",
           "progress": 0, "log": [], "beat": time.time(), "result": None, "error": "",
           "started": now_ts(), "finished": 0}
    with jobs_lock:
        all_jobs[jid] = job
    return job


def job_thread(job, _func, **kwargs):
    def wrapper():
        try:
            result = _func(job, **kwargs)
            if job.get("cancel"):
                return
            job["result"] = result
            job["status"] = "done"
            job["progress"] = 100
        except Exception as e:
            if job.get("cancel"):
                return
            job["error"] = str(e)
            job["status"] = "error"
            jlog(job, "ОШИБКА: %s" % e, "ERROR")
            log("Джоб %s: %s\n%s" % (job["id"], e, traceback.format_exc()), "ERROR")
        finally:
            job["finished"] = now_ts()
    t = threading.Thread(target=wrapper, daemon=True)
    t.start()
    return job


def get_job(jid):
    with jobs_lock:
        j = all_jobs.get(jid)
        if not j:
            return None
        return {"id": j["id"], "type": j["type"], "title": j["title"],
                "status": j["status"], "progress": j["progress"],
                "log": list(j["log"]), "result": j["result"],
                "current": j.get("current", ""), "table": list(j.get("table", [])),
                "error": j["error"], "started": j["started"], "finished": j["finished"]}


# Статус

stall = 180


def user_memory():
    uses = cfg_get("strategy_uses") or {}
    return {"last": cfg_get("last_used", ""), "usual": max(uses, key=uses.get) if uses else "",
            "tutorial_done": bool(cfg_get("tutorial_done"))}


def remember_strategy(name):
    uses = dict(cfg_get("strategy_uses") or {})
    uses[name] = uses.get(name, 0) + 1
    cfg_set("strategy_uses", uses)
    cfg_set("last_used", name)
    save_config()


def build_status():
    # сторож: задача без единого признака жизни снимается сама
    for j in list(all_jobs.values()):
        if j["status"] == "running" and time.time() - j["beat"] > stall:
            log("Задача зависла и снята: %s" % j["title"], "ERROR")
            j.update(cancel=True, status="error",
                     error="Нет ответа %d с. Проверьте доступ к GitHub и антивирус" % stall)
    root = zapret_dir
    root_ok = bool(root and os.path.isfile(os.path.join(root, "service.bat")))
    version = read_local_version(root) if root_ok else ""
    service_state = sc_query(cfg_get("service_name", "zapret")) if root_ok else "UNSUPPORTED"
    strategy = get_strategy_name(root) if root_ok else ""
    winws = process_running("winws2.exe") if root_ok else False
    windivert = sc_query("WinDivert") if root_ok else "UNSUPPORTED"
    gf = game_filter_status(root) if root_ok else {}
    yws = youtube_ws_status(root) if root_ok else {}
    ips = ipset_status(root) if root_ok else {}
    strats = list_strategies(root) if root_ok else []
    remote = {"version": "", "commit": "", "commit_date": "", "error": ""}
    update_available = False
    if root_ok and cfg_get("auto_update_check") and cfg_get("last_update_check"):
        # не дёргать сеть на каждую отрисовку — только кэш или сохранённые данные проверки
        cached = status_cache.get("remote")
        remote = cached or {
            "version": cfg_get("remote_version", ""),
            "commit": cfg_get("remote_commit", ""),
            "commit_date": cfg_get("remote_commit_date", ""),
            "error": ""}
        update_available = status_cache.get("update_available")
        if update_available is None:
            # вычислить из сохранённых данных, если кэш пуст
            rcomm = remote.get("commit", "")
            lcomm = cfg_get("installed_commit", "")
            if rcomm and lcomm:
                update_available = rcomm != lcomm
            elif remote.get("version") and cfg_get("installed_version"):
                update_available = remote["version"] != cfg_get("installed_version")
            else:
                update_available = False
            if not cfg_get("installed_commit") and not cfg_get("first_run_done"):
                update_available = True
    return {
        "platform": platform.system(),
        "is_windows": is_windows,
        "admin": is_admin(),
        "app_dir": app_dir,
        "zapret_root": root,
        "root_ok": root_ok,
        "version": version,
        "remote": remote,
        "update_available": update_available,
        "last_update_check": cfg_get("last_update_check", 0),
        "service": {"name": cfg_get("service_name", "zapret"), "state": service_state,
                    "strategy": strategy, "winws_running": winws,
                    "windivert": windivert},
        "settings": {"game_filter": gf, "youtube_ws": yws, "ipset": ips,
                     "check_updates": check_updates_status(root) if root_ok else False,
                     "auto_start_service": cfg_get("auto_start_service"),
                     "auto_fix": cfg_get("auto_fix")},
        "strategies": strats,
        "strategy_count": len(strats),
        "config": {k: v for k, v in user_config.items() if k != "pin"},
        "pin_set": bool(cfg_get("pin")),
        "server_time": now_ts(),
        "build": app_version,
        "memory": user_memory(),
        "app_update": app_update_state,
        "job": next(({k: j.get(k, "") for k in ("id", "type", "title", "progress", "current")}
                     for j in list(all_jobs.values()) if j["status"] == "running" and j["type"] != "update_check"), None),
        "autostart": is_windows and run(["schtasks", "/query", "/tn", "ZapretWeb"])[0] == 0,
    }


status_cache = {"remote": {}, "update_available": None}


# HTTP сервер

class Handler(object):
    pass


from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ApiHandler(BaseHTTPRequestHandler):
    server_version = "ZapretWeb/1.0"

    def log_message(self, fmt, *args):
        pass

    # --- утилиты ---
    def _send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass

    def _send_text(self, text, code=200, ctype="text/plain; charset=utf-8"):
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
        except Exception:
            n = 0
        if n <= 0:
            return {}
        try:
            raw = self.rfile.read(n)
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _check_pin(self):
        pin = cfg_get("pin", "")
        if not pin:
            return True
        got = self.headers.get("X-Zapret-Pin", "")
        if not got:
            got = (self.path.split("pin=", 1)[1].split("&", 1)[0]
                   if "pin=" in self.path else "")
        try:
            return hmac.compare_digest(hashlib.sha256(got.encode()).hexdigest(),
                                       hashlib.sha256(pin.encode()).hexdigest())
        except Exception:
            return False

    # --- HTTP ---
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            return self._serve_index()
        if path.startswith("/assets/"):
            return self._serve_static(path)
        if path in ("/last-ui.css", "/last-ui.js", "/extra.js", "/app.css", "/extra.css"):
            return self._serve_static(path)
        if path.startswith("/api/"):
            if not self._check_pin():
                return self._send_json({"error": "unauthorized"}, 401)
            return self._api_get(path)
        return self._send_text("Not found", 404)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/"):
            return self._send_text("Not found", 404)
        if not self._check_pin():
            return self._send_json({"error": "unauthorized"}, 401)
        return self._api_post(path)

    def _serve_index(self):
        p = os.path.join(web_dir, "index.html")
        try:
            with open(p, "r", encoding="utf-8") as f:
                html = f.read()
        except Exception:
            html = "<h1>zapret-web: index.html не найден</h1>"
        self._send_text(html, 200, "text/html; charset=utf-8")

    mime_types = {
        ".ico": "image/x-icon",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".ico": "image/x-icon",
        ".woff2": "font/woff2",
        ".woff": "font/woff",
        ".json": "application/json; charset=utf-8",
    }

    def _serve_static(self, path):
        # путь начинается с /assets/... или /last-ui.css|js — ограничиваем корневой WEB_DIR
        rel = path.lstrip("/")
        safe = os.path.normpath(rel).replace("\\", "/")
        if safe.startswith("..") or "/.." in safe or safe.startswith("/"):
            return self._send_text("Forbidden", 403)
        p = os.path.join(web_dir, safe)
        if not os.path.isfile(p):
            return self._send_text("Not found", 404)
        ext = os.path.splitext(p)[1].lower()
        ctype = self.mime_types.get(ext, "application/octet-stream")
        try:
            with open(p, "rb") as f:
                data = f.read()
        except Exception:
            return self._send_text("Not found", 404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass

    def _api_get(self, path):
        if path == "/api/status":
            return self._send_json(build_status())
        if path == "/api/log":
            with log_lock:
                data = list(recent_log)
            return self._send_json({"log": data})
        if path.startswith("/api/job/"):
            jid = path.rsplit("/", 1)[-1]
            job = get_job(jid)
            if not job:
                return self._send_json({"error": "no job"}, 404)
            return self._send_json(job)
        if path == "/api/jobs":
            with jobs_lock:
                items = [{"id": j["id"], "type": j["type"], "title": j["title"],
                          "status": j["status"], "progress": j["progress"],
                          "started": j["started"], "finished": j["finished"]}
                         for j in list(all_jobs.values())[-20:]]
            return self._send_json({"jobs": items})
        if path == "/api/lists":
            if not zapret_dir or not os.path.isdir(zapret_dir):
                return self._send_json({"files": []})
            ensure_user_lists(zapret_dir)
            return self._send_json({"files": list_list_files(zapret_dir)})
        if path == "/api/list":
            from urllib.parse import unquote_plus, urlparse, parse_qs
            qs = parse_qs(urlparse(self.path).query)
            rel = qs.get("path", [""])[0]
            if not rel:
                return self._send_json({"error": "path обязателен"}, 400)
            data, err = read_list_file(zapret_dir, unquote_plus(rel))
            if err:
                return self._send_json({"error": err}, 404)
            return self._send_json(data)
        return self._send_json({"error": "unknown"}, 404)

    def _api_post(self, path):
        body = self._body()
        action = body.get("action", "")

        if action == "login":
            pin = body.get("pin", "")
            ok = False
            if cfg_get("pin"):
                ok = hmac.compare_digest(hashlib.sha256(pin.encode()).hexdigest(),
                                         hashlib.sha256(cfg_get("pin").encode()).hexdigest())
            return self._send_json({"ok": ok or not cfg_get("pin")})

        if "X-Zapret-Pin" not in self.headers:
            return self._send_json({"error": "forbidden"}, 403)
        heavy = ("quick_test", "full_test", "diagnostics", "fix", "install_strategy", "remove_service", "unpack_zapret",
                 "start_service", "stop_service", "restart_service", "update_apply")
        if action in heavy and any(j["status"] == "running" and j["type"] != "update_check" for j in list(all_jobs.values())):
            return self._send_json({"error": "Дождитесь окончания текущей задачи"}, 409)

        if action in heavy and app_busy():
            return self._send_json({"error": "Идёт обновление программы"}, 409)

        if action == "app_update_check":
            app_update_check()
            return self._send_json(app_update_state)

        if action == "app_update_apply":
            threading.Thread(target=app_update_apply, daemon=True).start()
            return self._send_json({"ok": True})

        if action == "tutorial_done":
            cfg_set("tutorial_done", True)
            save_config()
            return self._send_json({"ok": True})

        if action == "cancel":
            for j in list(all_jobs.values()):
                if j["status"] == "running":
                    j.update(cancel=True, status="error", error="Отменено")
            return self._send_json({"ok": True})

        if action == "autostart":
            if body.get("on"):
                exe = sys.executable.replace("python.exe", "pythonw.exe")
                cmd = '"%s" "%s" --background' % (exe, os.path.abspath(__file__))
                rc = run(["schtasks", "/create", "/tn", "ZapretWeb", "/sc", "onlogon",
                          "/rl", "highest", "/f", "/tr", cmd])[0]
            else:
                rc = run(["schtasks", "/delete", "/tn", "ZapretWeb", "/f"])[0]
            return self._send_json({"ok": rc == 0})

        if action == "shutdown":
            def bye():
                for j in list(all_jobs.values()):
                    j["cancel"] = True
                if is_windows:
                    run(["sc", "stop", cfg_get("service_name", "zapret")])
                    stop_all_winws()
                    time.sleep(1.5)
                    run(["sc", "stop", "WinDivert"])
                log("Работа завершена пользователем")
                os._exit(0)
            threading.Timer(0.5, bye).start()
            return self._send_json({"ok": True})

        if action == "quick_test":
            job = new_job("quick_test", "Быстрый тест соединения")
            job_thread(job, run_quick_test)
            return self._send_json({"job": job["id"]})

        if action == "full_test":
            configs = body.get("configs", "all")
            auto_install = bool(body.get("auto_install", False))
            job = new_job("full_test", "Полный тест стратегий")
            job_thread(job, run_full_test, configs=configs, auto_install=auto_install)
            return self._send_json({"job": job["id"]})

        if action == "diagnostics":
            job = new_job("diagnostics", "Диагностика")
            job_thread(job, run_diagnostics, auto_fix=body.get("auto_fix"))
            return self._send_json({"job": job["id"]})

        if action == "fix":
            fix_id = body.get("fix", "")
            job = new_job("fix", "Исправление: %s" % fix_id)
            job_thread(job, _job_fix, fix_id=fix_id)
            return self._send_json({"job": job["id"]})

        if action == "install_strategy":
            name = body.get("name", "")
            if not name or not os.path.isfile(os.path.join(zapret_dir, name)):
                return self._send_json({"error": "Стратегия не найдена: %s" % name}, 400)
            remember_strategy(name)
            job = new_job("install", "Установка стратегии %s" % name)
            job_thread(job, _job_install, name=name)
            return self._send_json({"job": job["id"]})

        if action == "remove_service":
            job = new_job("remove", "Удаление службы")
            job_thread(job, _job_remove)
            return self._send_json({"job": job["id"]})

        if action in ("start_service", "stop_service", "restart_service"):
            job = new_job(action, action)
            fn = {"start_service": check_and_start, "stop_service": stop_service,
                  "restart_service": restart_service}[action]
            job_thread(job, _job_simple, fn=fn)
            return self._send_json({"job": job["id"]})

        if action == "set_option":
            key = body.get("key", "")
            value = body.get("value")
            return self._handle_set_option(key, value)

        if action == "update_check":
            job = new_job("update_check", "Проверка обновлений")
            job_thread(job, _job_update_check)
            return self._send_json({"job": job["id"]})

        if action == "update_apply":
            job = new_job("update_apply", "Обновление компонентов")
            job_thread(job, apply_update)
            return self._send_json({"job": job["id"]})

        if action == "save_settings":
            return self._handle_save_settings(body)

        if action == "list_save":
            rel = body.get("path", "")
            text = body.get("text", "")
            if not rel:
                return self._send_json({"error": "path обязателен"}, 400)
            if zapret_dir is None:
                return self._send_json({"error": "папка zapret не найдена"}, 400)
            data, err = write_list_file(zapret_dir, rel, text)
            if err:
                return self._send_json({"error": err}, 400)
            log("Лист обновлён: %s" % rel)
            return self._send_json({"ok": True, **data})

        if action == "unpack_zapret":
            target = body.get("target")  # internal | custom
            custom_path = body.get("custom_path")
            job = new_job("unpack", "Распаковка zapret")
            job_thread(job, unpack_zapret, target=target, custom_path=custom_path)
            return self._send_json({"job": job["id"]})

        return self._send_json({"error": "unknown action: %s" % action}, 400)

    def _handle_set_option(self, key, value):
        try:
            if key == "ipset_mode":
                r = ipset_set_mode(str(value))
            elif key == "game_filter":
                os.makedirs(os.path.join(zapret_dir, "utils"), exist_ok=True)
                active = get_strategy_name(zapret_dir)
                r = set_game_filter(str(value))
                if active and os.path.isfile(os.path.join(zapret_dir, active)):  # применить сразу
                    job = new_job("install_strategy", "Применяю Game Filter")
                    job_thread(job, _job_install, name=active)
            elif key == "youtube_ws":
                r = set_youtube_ws(str(value))
            elif key == "check_updates":
                r = set_check_updates(bool(value))
            elif key == "auto_fix":
                cfg_set("auto_fix", bool(value)); save_config(); r = {"ok": True}
            elif key == "auto_start_service":
                cfg_set("auto_start_service", bool(value)); save_config(); r = {"ok": True}
            else:
                return self._send_json({"error": "неизвестная опция: %s" % key}, 400)
            return self._send_json(r)
        except Exception as e:
            return self._send_json({"ok": False, "detail": str(e)}, 500)

    def _handle_save_settings(self, body):
        allowed = ["zapret_path", "port", "bind", "pin", "auto_update_check",
                   "auto_update_apply", "update_interval_hours", "update_mode",
                   "repo_owner", "repo_name", "repo_branch", "language",
                   "unpack_target", "unpack_path"]
        try:
            for k in allowed:
                if k in body:
                    cfg_set(k, body[k])
            if body.get("zapret_path"):
                global zapret_dir
                zapret_dir = detect_root()
            save_config()
            return self._send_json({"ok": True, "zapret_root": zapret_dir})
        except Exception as e:
            return self._send_json({"ok": False, "detail": str(e)}, 500)


def _job_install(job, name):
    jlog(job, "Установка стратегии %s..." % name)
    result = install_strategy(zapret_dir, name, job)
    jlog(job, "Служба: %s, стратегия: %s" % (result["state"], result["strategy"]))
    return result


def _job_remove(job):
    return remove_service(zapret_dir, job)


def _job_simple(job, fn):
    jlog(job, "Выполняю: %s" % job["title"])
    result = fn(zapret_dir, job)
    state = result.get("state") if isinstance(result, dict) else None
    if state:
        jlog(job, "Состояние службы: %s" % state)
    if fn in (start_service, check_and_start, restart_service) and state not in ("RUNNING", "START_PENDING"):
        raise RuntimeError("Служба не запустилась (%s). Нажмите «Установить» у стратегии ещё раз" % state)
    return result


def _job_fix(job, fix_id):
    jlog(job, "Применение исправления: %s" % fix_id)
    result = apply_fix(fix_id, job)
    jlog(job, "Результат: %s" % json.dumps(result, ensure_ascii=False))
    if isinstance(result, dict) and result.get("ok") is False:
        raise RuntimeError(result.get("detail") or "исправить не удалось")
    return result


def _job_update_check(job):
    result = check_updates(job)
    status_cache["remote"] = result["remote"]
    status_cache["update_available"] = result["update_available"]
    return result


# Автозапуск и периодические задачи

def startup_tasks():
    global zapret_dir
    zapret_dir = detect_root()
    log("Zapret Web запущен. Платформа: %s, папка zapret: %s" %
        (platform.system(), zapret_dir))
    if not os.path.isfile(os.path.join(zapret_dir, "service.bat")):
        log("Внимание: service.bat не найден в %s" % zapret_dir, "WARN")
    if not is_windows:
        return
    if not os.path.isfile(os.path.join(zapret_dir, "service.bat")):
        job_thread(new_job("unpack", "Первая установка zapret"), unpack_zapret, target="internal")
        return
    # проверка обновлений по расписанию
    if cfg_get("auto_update_check"):
        last = int(cfg_get("last_update_check", 0) or 0)
        interval = int(cfg_get("update_interval_hours", 6) or 6) * 3600
        if now_ts() - last > interval:
            try:
                job = new_job("update_check", "Автоматическая проверка обновлений")
                job_thread(job, _job_update_check)
            except Exception as e:
                log("Автопроверка обновлений: %s" % e, "ERROR")
    if cfg_get("process_cmd") and not process_running("winws2.exe"):
        try:
            launch_winws(cfg_get("process_cmd"))
        except Exception as e:
            log("Автозапуск winws2: %s" % e, "ERROR")
    # автозапуск службы
    if cfg_get("auto_start_service"):
        state = sc_query(cfg_get("service_name", "zapret"))
        if state == "STOPPED":
            strat = get_strategy_name(zapret_dir)
            if strat:
                log("Автозапуск службы zapret...")
                try:
                    start_service(zapret_dir)
                except Exception as e:
                    log("Автозапуск: %s" % e, "ERROR")


# main

app_version = "0.6.8"


app_update_state = {"state": "idle", "latest": None, "done": 0, "total": 0, "file": "", "error": ""}
app_update_lock = threading.Lock()
web_server = None
restart_requested = False


def app_busy():
    return app_update_state["state"] in ("waiting", "downloading", "restarting")


def app_update_check():
    import updater
    with app_update_lock:
        if app_busy():
            return
        try:
            latest = updater.check()
            app_update_state.update(state="available" if latest else "idle", latest=latest, error="")
        except Exception as e:
            app_update_state.update(state="error", error="Не удалось проверить обновление: %s" % e)
            log(app_update_state["error"], "WARN")


def app_update_apply():
    """Ждёт конца задач, качает обновление и перезапускает программу."""
    global restart_requested
    import updater
    with app_update_lock:
        if app_update_state["state"] not in ("available", "error") or not app_update_state["latest"]:
            return
        app_update_state.update(state="waiting", done=0, total=0, file="", error="")
    while any(j["status"] == "running" for j in list(all_jobs.values())):
        time.sleep(1)
    app_update_state["state"] = "downloading"
    messages = []

    def report(msg):
        messages.append(msg)
        log(msg)

    ok = updater.update(report, lambda d, t, f: app_update_state.update(done=d, total=t, file=f))
    if not ok:
        app_update_state.update(state="error", error=messages[-1] if messages else "Обновление не установлено")
        return
    app_update_state["state"] = "restarting"
    restart_requested = True
    time.sleep(2.5)  # страница успевает показать, что идёт перезапуск
    web_server.shutdown()


def app_update_loop():
    time.sleep(6)
    app_update_check()
    if app_update_state["state"] == "available":  # при запуске ставим сразу
        app_update_apply()
    while True:  # дальше только сообщаем, ставит пользователь
        time.sleep(1800)
        app_update_check()


def main():
    if sys.stdout is None:  # pythonw
        sys.stdout = sys.stderr = open(os.devnull, "w")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    load_config()
    global zapret_dir
    zapret_dir = detect_root()

    port = 8765
    bind = "127.0.0.1"
    port_set = False
    bind_set = False
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--port" and i + 1 < len(args):
            port = int(args[i + 1]); port_set = True; i += 2
        elif args[i] == "--bind" and i + 1 < len(args):
            bind = args[i + 1]; bind_set = True; i += 2
        elif args[i] == "--root" and i + 1 < len(args):
            cfg_set("zapret_path", args[i + 1]); i += 2
            zapret_dir = detect_root()
        elif args[i] in ("--help", "-h"):
            print(__doc__)
            return
        else:
            i += 1

    if not port_set:
        port = int(cfg_get("port", port) or port)
    if not bind_set:
        bind = "127.0.0.1"  # только этот компьютер

    background = "--background" in args
    try:
        import urllib.request
        web = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base = "http://127.0.0.1:%s/" % port
        web.open(base, timeout=2)
        try:
            old = json.load(web.open(base + "api/status", timeout=20)).get("build") != app_version
            if old:  # запущена прошлая версия: закрываем её
                web.open(urllib.request.Request(base + "api/action", b'{"action":"shutdown"}',
                                                {"X-Zapret-Pin": ""}), timeout=10)
                time.sleep(4)
                raise OSError("restart")
        except ValueError:
            pass
        if not background:
            import webbrowser
            webbrowser.open("http://127.0.0.1:%s/" % port)
        return
    except OSError:
        pass
    startup_tasks()

    try:
        server = ThreadingHTTPServer((bind, port), ApiHandler)
    except OSError as e:
        print("Не удалось запустить сервер на %s:%s: %s" % (bind, port, e))
        sys.exit(1)
    server.daemon_threads = True
    url = "http://%s:%s/" % (bind, port)
    log("Откройте в браузере: %s" % url)
    print("Zapret Web запущен: %s" % url)
    if is_windows and not background:
        try:
            import webbrowser
            threading.Timer(1.0, lambda: webbrowser.open(url)).start()
        except Exception:
            pass
    global web_server
    web_server = server
    threading.Thread(target=app_update_loop, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    if restart_requested:
        server.server_close()
        rest = [a for a in sys.argv[1:] if a != "--background"]
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--background"] + rest)


if __name__ == "__main__":
    main()
