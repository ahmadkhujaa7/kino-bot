"""Xavfsiz yangilash: GitHub'dan yangi versiyani olib, sinab, o'rnatadi.

Jarayon (run.py ichida bajariladi, bot va panel shu paytda ishlashda davom etadi):
  1. git fetch — yangi versiyani yuklab olish
  2. Bazadan zaxira nusxa (backups/)
  3. Yangi kod alohida vaqtinchalik papkaga chiqariladi
  4. Kerak bo'lsa kutubxonalar o'rnatiladi (requirements.txt o'zgargan bo'lsa)
  5. selftest.py — yangi kod bazaning NUSXASIDA sinovdan o'tkaziladi
  6. Faqat sinov o'tsa: kod almashtiriladi va bot + panel qayta ishga tushiriladi
  7. Ishga tushmasa — avtomatik eski versiyaga qaytariladi

.env, kino.db, media/, backups/ git'da yo'q, shuning uchun yangilash ularga tegmaydi.
"""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
BACKUPS = ROOT / "backups"
STATUS_FILE = DATA / "update_status.json"
REQUEST_FILE = DATA / "update_request.json"
HEARTBEAT_FILE = DATA / "supervisor.json"
HISTORY_FILE = DATA / "update_history.json"
LOG_FILE = DATA / "update.log"
KEEP_BACKUPS = 10

ACTIVE_STATES = ("queued", "running")


class UpdateError(Exception):
    pass


# ---------------- Yordamchilar ----------------

def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)  # atomar yozish — yarim yozilgan fayl qolmaydi


def _branch() -> str:
    return os.getenv("UPDATE_BRANCH", "main")


def _db_path() -> Path:
    return Path(os.getenv("DB_PATH", str(ROOT / "kino.db")))


def _all_databases() -> dict[str, Path]:
    """Zaxiralanadigan barcha bazalar: zip ichidagi nomi → fayl.
    legacy.db — birinchi kino bot (DB_PATH), panel.db — platforma, bots/<id>/bot.db — qolgan botlar."""
    files = {"legacy.db": _db_path(), "panel.db": Path(os.getenv("PANEL_DB", str(ROOT / "panel.db")))}
    bots_dir = Path(os.getenv("BOTS_DIR", str(ROOT / "data" / "bots")))
    if bots_dir.exists():
        for f in sorted(bots_dir.glob("*/bot.db")):
            files[f"bots/{f.parent.name}/bot.db"] = f
    return {k: v for k, v in files.items() if v.exists()}


def git(*args, timeout: int = 60, check: bool = True) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except FileNotFoundError:
        raise UpdateError("Serverda git o'rnatilmagan")
    except subprocess.TimeoutExpired:
        raise UpdateError(f"git {args[0]} juda uzoq davom etdi")
    if check and r.returncode != 0:
        raise UpdateError((r.stderr or r.stdout).strip() or f"git {args[0]} xato bilan tugadi")
    return r.stdout.strip()


# ---------------- Panel uchun: holat va so'rovlar ----------------

def is_git_repo() -> bool:
    return (ROOT / ".git").exists() and shutil.which("git") is not None


def current_version() -> dict:
    info = {"version": (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else "?"}
    if is_git_repo():
        try:
            out = git("log", "-1", "--format=%H%x1f%h%x1f%s%x1f%cd", "--date=format:%d.%m.%Y %H:%M")
            info.update(zip(("commit", "short", "subject", "date"), out.split("\x1f")))
        except UpdateError:
            pass
    return info


def fetch() -> None:
    git("fetch", "--quiet", "origin", _branch(), timeout=120)


def pending_commits() -> list[dict]:
    """Serverda hali o'rnatilmagan yangi commitlar (fetch'dan keyin)."""
    out = git("log", f"HEAD..origin/{_branch()}", "--format=%h%x1f%s%x1f%cd", "--date=format:%d.%m.%Y %H:%M")
    return [dict(zip(("short", "subject", "date"), line.split("\x1f"))) for line in out.splitlines() if line]


def remote_version() -> str:
    try:
        return git("show", f"origin/{_branch()}:VERSION").strip()
    except UpdateError:
        return ""


def read_status() -> dict:
    return _read_json(STATUS_FILE, {"state": "idle"})


def history() -> list[dict]:
    return _read_json(HISTORY_FILE, [])


def supervisor_info() -> dict | None:
    hb = _read_json(HEARTBEAT_FILE, None)
    if hb and time.time() - hb.get("ts", 0) < 20:
        return hb
    return None


def can_rollback() -> str | None:
    """Oxirgi muvaffaqiyatli yangilanishdan oldingi commit (orqaga qaytish uchun)."""
    for h in reversed(history()):
        if h.get("result") == "success":
            return h.get("from") if h.get("action") == "update" else None
    return None


def request(action: str, by: str) -> None:
    if action not in ("update", "rollback"):
        raise UpdateError("Noma'lum amal")
    if not is_git_repo():
        raise UpdateError("Loyiha git clone orqali o'rnatilmagan — avtomatik yangilash ishlamaydi")
    if not supervisor_info():
        raise UpdateError("run.py ishlamayapti. Bot va panelni «python run.py» orqali ishga tushiring")
    if read_status().get("state") in ACTIVE_STATES:
        raise UpdateError("Yangilash allaqachon bajarilmoqda")
    if action == "rollback" and not can_rollback():
        raise UpdateError("Qaytish uchun oldingi versiya yo'q")
    _write_json(REQUEST_FILE, {"action": action, "by": by, "time": _now()})
    _write_json(STATUS_FILE, {"state": "queued", "action": action, "by": by, "started": _now(), "steps": []})


def take_request() -> dict | None:
    req = _read_json(REQUEST_FILE, None)
    if req is not None:
        REQUEST_FILE.unlink(missing_ok=True)
    return req


def list_backups() -> list[dict]:
    if not BACKUPS.exists():
        return []
    files = sorted([*BACKUPS.glob("*.zip"), *BACKUPS.glob("*.db")], key=lambda p: p.stat().st_mtime, reverse=True)
    return [{"name": p.name, "size": p.stat().st_size,
             "time": datetime.fromtimestamp(p.stat().st_mtime).strftime("%d.%m.%Y %H:%M")} for p in files]


# ---------------- Zaxira nusxa ----------------

def backup_db(tag: str) -> Path | None:
    """Barcha bazalarni bitta zip'ga zaxiralaydi (botlar ishlab turganda ham izchil nusxa)."""
    dbs = _all_databases()
    if not dbs:
        return None
    BACKUPS.mkdir(parents=True, exist_ok=True)
    dst = BACKUPS / f"kino-{datetime.now():%Y%m%d-%H%M%S}-{tag}.zip"
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for name, src in dbs.items():
            copy = Path(tmp) / name.replace("/", "_")
            with sqlite3.connect(src, timeout=30) as s, sqlite3.connect(copy) as d:
                s.backup(d)
            z.write(copy, name)
    old_files = sorted([*BACKUPS.glob("*.zip"), *BACKUPS.glob("*.db")], key=lambda p: p.stat().st_mtime, reverse=True)
    for old in old_files[KEEP_BACKUPS:]:
        old.unlink(missing_ok=True)
    return dst


# ---------------- Yangi versiyani sinash ----------------

def _export(commit: str, dest: Path) -> None:
    """Commitdagi kodni alohida papkaga chiqarish (ishlab turgan kodga tegmaydi)."""
    proc = subprocess.run(["git", "archive", "--format=tar", commit], cwd=ROOT, capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise UpdateError(proc.stderr.decode(errors="ignore").strip())
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, filter="data")
        else:
            tar.extractall(dest)


def _pip_install(req: Path) -> None:
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(req)],
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise UpdateError("Kutubxonalarni o'rnatib bo'lmadi:\n" + (r.stderr or r.stdout)[-1500:])


def _selftest(code_dir: Path, db_backup: Path | None) -> None:
    work = Path(tempfile.mkdtemp(prefix="kino-selftest-"))
    try:
        # migratsiyalar haqiqiy bazalarda emas, ularning nusxalarida sinaladi
        env = {**os.environ, "DB_PATH": str(work / "legacy.db"), "PANEL_DB": str(work / "panel.db"),
               "BOTS_DIR": str(work / "bots"), "MEDIA_DIR": str(work / "media"), "KINO_SELFTEST": "1"}
        if db_backup and db_backup.suffix == ".zip":
            with zipfile.ZipFile(db_backup) as z:
                z.extractall(work)
        elif db_backup:
            shutil.copy(db_backup, work / "legacy.db")
        if (ROOT / ".env").exists():
            shutil.copy(ROOT / ".env", code_dir / ".env")
        script = "selftest.py" if (code_dir / "selftest.py").exists() else None
        cmd = [sys.executable, script] if script else [sys.executable, "-m", "compileall", "-q", "."]
        r = subprocess.run(cmd, cwd=code_dir, env=env, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise UpdateError("Yangi versiya sinovdan o'tmadi:\n" + (r.stdout + r.stderr)[-2000:])
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------- Asosiy jarayon (run.py chaqiradi) ----------------

def perform(action: str, by: str, restart: Callable[[], tuple[bool, str]]) -> dict:
    """restart() — bot va panelni qayta ishga tushiradi, (ok, sabab) qaytaradi."""
    st = {"state": "running", "action": action, "by": by, "started": _now(), "steps": []}

    def step(msg: str) -> None:
        st["steps"].append({"t": _now(), "msg": msg})
        _write_json(STATUS_FILE, st)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{_now()}] {msg}\n")

    def finish(state: str, error: str = "") -> dict:
        st.update(state=state, finished=_now(), error=error)
        _write_json(STATUS_FILE, st)
        h = history()
        h.append({k: st.get(k) for k in ("action", "by", "started", "finished", "from", "to", "from_version",
                                         "to_version", "error")} | {"result": state})
        _write_json(HISTORY_FILE, h[-30:])
        return st

    old = None
    switched = False
    changed: list[str] = []
    try:
        step("Yangilash boshlandi" if action == "update" else "Oldingi versiyaga qaytish boshlandi")
        old = git("rev-parse", "HEAD")
        st["from"], st["from_version"] = old[:7], current_version().get("version")

        if git("status", "--porcelain", "--untracked-files=no"):
            raise UpdateError("Serverdagi kod fayllari qo'lda o'zgartirilgan. Xavfsizlik uchun yangilash to'xtatildi "
                              "(«git status» bilan tekshiring).")

        if action == "update":
            step("GitHub'dan yangi versiya yuklab olinmoqda")
            fetch()
            target = git("rev-parse", f"origin/{_branch()}")
            if target == old:
                step("Siz eng oxirgi versiyadasiz")
                return finish("up_to_date")
        else:
            target = can_rollback()
            if not target:
                raise UpdateError("Qaytish uchun oldingi versiya topilmadi")
            target = git("rev-parse", target)
        st["to"] = target[:7]
        try:
            st["to_version"] = git("show", f"{target}:VERSION").strip()
        except UpdateError:
            st["to_version"] = "?"

        changed = git("diff", "--name-only", old, target).splitlines()
        step(f"O'zgargan fayllar: {len(changed)} ta")

        step("Ma'lumotlar bazasidan zaxira nusxa olinmoqda")
        backup = backup_db(target[:7])
        if backup:
            st["backup"] = backup.name
            step(f"Zaxira saqlandi: backups/{backup.name}")

        with tempfile.TemporaryDirectory(prefix="kino-new-") as tmp:
            step("Yangi kod alohida papkada tayyorlanmoqda")
            _export(target, Path(tmp))
            if "requirements.txt" in changed:
                step("Yangi kutubxonalar o'rnatilmoqda")
                _pip_install(Path(tmp) / "requirements.txt")
            step("Yangi versiya bazaning nusxasida sinovdan o'tkazilmoqda")
            _selftest(Path(tmp), backup)
        step("Sinov muvaffaqiyatli ✅")

        step("Yangi kod o'rnatilmoqda")
        git("reset", "--hard", target)
        switched = True

        step("Bot va panel qayta ishga tushirilmoqda")
        ok, why = restart()
        if not ok:
            raise UpdateError(f"Yangi versiya ishga tushmadi: {why}")
        step("Bot va panel ishlayapti ✅")
        st["reexec"] = any(f in changed for f in ("run.py", "updater.py"))
        return finish("success")

    except Exception as e:
        msg = str(e) if isinstance(e, UpdateError) else f"Kutilmagan xato: {e}"
        if not isinstance(e, UpdateError):
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(traceback.format_exc())
        if switched and old:
            try:
                step("Xato! Eski versiyaga qaytarilmoqda")
                git("reset", "--hard", old)
                if "requirements.txt" in changed:
                    _pip_install(ROOT / "requirements.txt")
                ok, why = restart()
                step("Eski versiya tiklandi ✅" if ok else f"Eski versiya ham ishga tushmadi: {why}")
                return finish("rolled_back", msg)
            except Exception as e2:
                return finish("failed", f"{msg}\nQaytarishda ham xato: {e2}")
        step(f"To'xtatildi: {msg.splitlines()[0]}")
        return finish("failed", msg)
