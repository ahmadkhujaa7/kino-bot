"""Admin panel va barcha botlarni birga ishga tushiruvchi va kuzatuvchi (supervisor).

Ishga tushirish:  python run.py

- admin panelni va paneldagi har bir faol botni alohida jarayon sifatida ishga tushiradi;
- panelda bot qo'shilsa, o'chirilsa yoki tokeni o'zgarsa — bir necha soniyada o'zi moslashadi;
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

import registry  # noqa: E402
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
    """Panel + har bir faol bot uchun alohida jarayon. Bot qo'shilsa/o'chirilsa — avtomatik."""

    def __init__(self):
        self.panel = Child("panel", panel_cmd)
        self.bots: dict[int, Child] = {}
        self.prints: dict[int, tuple] = {}
        self.running = True
        self.started = time.time()
        self.lock = threading.Lock()

    @property
    def children(self) -> list[Child]:
        return [self.panel, *self.bots.values()]

    # --- botlar ro'yxati bilan moslashtirish ---
    def desired_bots(self) -> dict[int, tuple]:
        try:
            return {b["id"]: registry.fingerprint(b) for b in registry.list_bots(active_only=True) if b["token"]}
        except Exception:
            log.exception("Botlar ro'yxatini o'qib bo'lmadi")
            return dict(self.prints)

    def sync_bots(self) -> None:
        desired = self.desired_bots()
        for bid in list(self.bots):
            if bid not in desired or desired[bid] != self.prints.get(bid):
                log.info("bot #%s %s", bid, "o'chirildi" if bid not in desired else "sozlamasi o'zgardi — qayta ishga tushadi")
                self.bots.pop(bid).stop()
                self.prints.pop(bid, None)
        for bid, fp in desired.items():
            if bid not in self.bots:
                c = Child(f"bot #{bid}", lambda b=bid: [sys.executable, str(ROOT / "bot.py"), "--bot", str(b)])
                self.bots[bid], self.prints[bid] = c, fp
                c.start()

    # --- holat ---
    def heartbeat(self) -> None:
        with self.lock:
            bots = {str(bid): {"alive": c.alive(), "since": c.started, "fails": c.fails} for bid, c in self.bots.items()}
            bots_ok = all(c.alive() for c in self.bots.values())
        updater._write_json(updater.HEARTBEAT_FILE, {
            "pid": os.getpid(), "ts": time.time(), "started": self.started,
            "bot": bots_ok, "panel": self.panel.alive(), "bots": bots,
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
        with self.lock:
            # yangilashdan oldin barqaror ishlagan botlar — faqat ular tekshiriladi
            # (tokeni noto'g'ri bot yangilashni «buzilgan» deb ko'rsatmasin)
            stable = {bid for bid, c in self.bots.items() if c.alive() and time.time() - c.started > 30}
            for c in self.children:
                c.stop()
            self.bots.clear()
            self.prints.clear()
            self.panel.start()
            self.panel.fails = 0
            self.sync_bots()
        deadline = time.time() + HEALTH_TIMEOUT
        panel_up = False
        while time.time() < deadline:
            if not self.panel.alive():
                return False, f"panel ishga tushishi bilan yopildi (kod {self.panel.proc.returncode})"
            for bid in stable:
                c = self.bots.get(bid)
                if c and not c.alive():
                    return False, f"bot #{bid} ishga tushishi bilan yopildi (kod {c.proc.returncode})"
            panel_up = panel_up or self.panel_ok()
            if panel_up and time.time() - self.panel.started > 10:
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

    def watch(self, c: Child) -> None:
        if c.alive():
            if c.fails and time.time() - c.started > 300:
                c.fails = 0  # 5 daqiqa barqaror ishladi
            return
        if c.dead_since is None:
            c.dead_since = time.time()
            c.fails += 1
            log.warning("%s to'xtab qoldi (kod %s)", c.name, c.proc.returncode if c.proc else "?")
        if time.time() - c.dead_since >= min(5 * c.fails, 60):  # tobora uzayadigan kutish
            c.start()

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self.shutdown)
        signal.signal(signal.SIGINT, self.shutdown)
        registry.init()  # 2.x dan ko'chish (kino bot va adminlar) shu yerda bir marta bajariladi
        st = updater.read_status()
        if st.get("state") in updater.ACTIVE_STATES:  # oldingi jarayon uzilib qolgan bo'lsa
            st.update(state="failed", error="Yangilash jarayoni uzilib qoldi (server qayta ishga tushgan)")
            updater._write_json(updater.STATUS_FILE, st)
        self.panel.start()
        with self.lock:
            self.sync_bots()
        threading.Thread(target=self._heartbeat_loop, daemon=True).start()
        last_sync = time.time()
        while self.running:
            req = updater.take_request()
            if req:
                self.handle_update(req)
                continue
            with self.lock:
                if time.time() - last_sync > 3:
                    self.sync_bots()
                    last_sync = time.time()
                for c in self.children:
                    self.watch(c)
            time.sleep(1)
        log.info("To'xtatilmoqda...")
        for c in self.children:
            c.stop()
        updater.HEARTBEAT_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    Supervisor().run()
