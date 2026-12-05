"""Bot va admin panelni birga ishga tushiruvchi va kuzatuvchi (supervisor).

Ishga tushirish:  python run.py

- bot.py va admin panelni alohida jarayon sifatida ishga tushiradi;
- biri yiqilsa — avtomatik qayta ko'taradi;
- admin paneldan «Yangilash» bosilganda yangilashni xavfsiz bajaradi (updater.py).
"""
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import updater  # noqa: E402
from config import PANEL_HOST, PANEL_PORT  # noqa: E402

log = logging.getLogger("supervisor")
STOP_TIMEOUT = 25        # graceful to'xtash uchun kutish (soniya)
HEALTH_TIMEOUT = 40      # qayta ishga tushgandan keyin tekshirish vaqti


def _has_gunicorn() -> bool:
    if os.name == "nt":
        return False
    try:
        import gunicorn  # noqa: F401
        return True
    except ImportError:
        return False


def panel_cmd() -> list[str]:
    if _has_gunicorn():
        return [sys.executable, "-m", "gunicorn", "-w", os.getenv("PANEL_WORKERS", "2"),
                "-b", f"{PANEL_HOST}:{PANEL_PORT}", "--graceful-timeout", "20", "--timeout", "120",
                "--chdir", str(ROOT / "admin"), "app:app"]
    return [sys.executable, str(ROOT / "admin" / "app.py")]


class Child:
    def __init__(self, name: str, cmd_fn):
        self.name, self.cmd_fn = name, cmd_fn
        self.proc: subprocess.Popen | None = None
        self.started = 0.0
        self.fails = 0
        self.dead_since: float | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(self.cmd_fn(), cwd=ROOT, env={**os.environ, "KINO_SUPERVISED": "1"})
        self.started = time.time()
        self.dead_since = None
        log.info("%s ishga tushdi (pid %s)", self.name, self.proc.pid)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self) -> None:
        if not self.alive():
            return
        log.info("%s to'xtatilmoqda...", self.name)
        self.proc.terminate()  # SIGTERM: bot va gunicorn ishini tugatib chiqadi
        try:
            self.proc.wait(STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            log.warning("%s javob bermadi — majburan to'xtatildi", self.name)
            self.proc.kill()
            self.proc.wait()


class Supervisor:
    def __init__(self):
        self.bot = Child("bot", lambda: [sys.executable, str(ROOT / "bot.py")])
        self.panel = Child("panel", panel_cmd)
        self.children = [self.bot, self.panel]
        self.running = True
        self.started = time.time()

    # --- holat ---
    def heartbeat(self) -> None:
        updater._write_json(updater.HEARTBEAT_FILE, {
            "pid": os.getpid(), "ts": time.time(), "started": self.started,
            "bot": self.bot.alive(), "panel": self.panel.alive(),
        })

    def panel_ok(self) -> bool:
        host = "127.0.0.1" if PANEL_HOST in ("0.0.0.0", "", "::") else PANEL_HOST
        try:
            with urllib.request.urlopen(f"http://{host}:{PANEL_PORT}/login", timeout=5) as r:
                return r.status == 200
        except Exception:
            return False

    # --- qayta ishga tushirish (yangilash paytida) ---
    def restart_all(self) -> tuple[bool, str]:
        for c in self.children:
            c.stop()
        for c in self.children:
            c.start()
            c.fails = 0
        deadline = time.time() + HEALTH_TIMEOUT
        panel_up = False
        while time.time() < deadline:
            for c in self.children:
                if not c.alive():
                    return False, f"{c.name} ishga tushishi bilan yopildi (kod {c.proc.returncode})"
            panel_up = panel_up or self.panel_ok()
            if panel_up and time.time() - self.bot.started > 10:
                return True, ""
            time.sleep(1)
        return False, "panel javob bermadi" if not panel_up else "vaqt tugadi"

    def handle_update(self, req: dict) -> None:
        log.info("Yangilash so'rovi: %s (%s)", req.get("action"), req.get("by"))
        result = updater.perform(req.get("action", "update"), req.get("by", "?"), self.restart_all)
        log.info("Yangilash natijasi: %s %s", result["state"], result.get("error", ""))
        if result.get("reexec"):
            # run.py yoki updater.py ham yangilangan — supervisor o'zini yangi kod bilan qayta ishga tushiradi
            log.info("Supervisor yangi kod bilan qayta ishga tushmoqda")
            for c in self.children:
                c.stop()
            os.execv(sys.executable, [sys.executable, str(ROOT / "run.py")])

    def _heartbeat_loop(self) -> None:
        while self.running:
            try:
                self.heartbeat()
            except Exception:
                log.exception("heartbeat")
            time.sleep(3)

    # --- asosiy sikl ---
    def shutdown(self, *_):
        self.running = False

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self.shutdown)
        signal.signal(signal.SIGINT, self.shutdown)
        st = updater.read_status()
        if st.get("state") in updater.ACTIVE_STATES:  # oldingi jarayon uzilib qolgan bo'lsa
            st.update(state="failed", error="Yangilash jarayoni uzilib qoldi (server qayta ishga tushgan)")
            updater._write_json(updater.STATUS_FILE, st)
        for c in self.children:
            c.start()
        threading.Thread(target=self._heartbeat_loop, daemon=True).start()
        while self.running:
            req = updater.take_request()
            if req:
                self.handle_update(req)
                continue
            for c in self.children:
                if c.alive():
                    if c.fails and time.time() - c.started > 300:
                        c.fails = 0  # 5 daqiqa barqaror ishladi
                    continue
                if c.dead_since is None:
                    c.dead_since = time.time()
                    c.fails += 1
                    log.warning("%s to'xtab qoldi (kod %s)", c.name, c.proc.returncode if c.proc else "?")
                if time.time() - c.dead_since >= min(5 * c.fails, 60):  # tobora uzayadigan kutish
                    c.start()
            time.sleep(1)
        log.info("To'xtatilmoqda...")
        for c in self.children:
            c.stop()
        updater.HEARTBEAT_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    Supervisor().run()
