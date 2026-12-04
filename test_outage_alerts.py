"""Tests for quiet outage alerts, email escalation, and the connection diagnostics.

Uses a fake `websockets` module and a stand-in notifier, so it needs no network.
"""
import asyncio
import socket
import sys
import threading
import types

fake = types.ModuleType("websockets")
fake.connect = lambda *a, **k: None
sys.modules["websockets"] = fake

import main  # noqa: E402
from notifier import Notifier  # noqa: E402

# ---------------------------------------------------------------- who hears what
contacts = {
    "chat": {"health_alerts": True, "channels": ["telegram", "email"], "email": "chat@x.com", "telegram_chat_id": "1"},
    "mail": {"health_alerts": True, "channels": ["email"], "email": "mail@x.com"},
    "push": {"health_alerts": True, "channels": ["ntfy", "email"], "email": "push@x.com", "ntfy_topic": "t"},
    "off": {"channels": ["email"], "email": "off@x.com"},
}
nt = Notifier({}, contacts)
got = []
nt._email = lambda c, s, b: got.append(("email", c["email"]))
nt._telegram = lambda c, s, b: got.append(("telegram", c["telegram_chat_id"]))
nt._ntfy = lambda c, s, b: got.append(("ntfy", c["ntfy_topic"]))


def who(mode, **kw):
    got.clear()
    nt.send_admin("x", "y", mode=mode, **kw)
    return sorted(got)


assert who("all") == sorted([("telegram", "1"), ("email", "chat@x.com"), ("email", "mail@x.com"),
                             ("ntfy", "t"), ("email", "push@x.com")])
assert who("quiet") == sorted([("telegram", "1"), ("email", "mail@x.com"), ("ntfy", "t")]), \
    "chat apps only, but an email-only person still hears"
assert who("email_extra") == sorted([("email", "chat@x.com"), ("email", "push@x.com")]), \
    "email follows only for people quiet mode skipped it for"
assert who("quiet", exclude=("ntfy",)) == sorted([("telegram", "1"), ("email", "mail@x.com")])
try:
    nt.send_admin("x", "y", mode="loud")
    raise SystemExit("bad mode accepted")
except ValueError:
    pass
print("modes OK")


# ---------------------------------------------------------------- monitor policy
class FakeHealth:
    def __init__(self):
        self.probs = {}

    def problems(self):
        return dict(self.probs)

    def snapshot(self, probs=None, vessels=0):
        return {}

    def write_status(self, path, snap):
        pass


class FakeNotifier:
    def __init__(self):
        self.calls = []

    def send_admin(self, subject, body, exclude=(), mode="all"):
        self.calls.append((subject.split(":")[0] + (": " + subject.split(": ", 1)[1] if ": " in subject else ""), mode))

    def probe_all(self):
        pass


class Watch:
    def count(self):
        return 0


async def scenario():
    cfg = {"health_interval_s": 0.05, "health_file": "/tmp/_h.json", "dry_run": True,
           "quiet_problems": ["disconnected", "silent"], "outage_email_minutes": 0.03}  # 1.8 s
    h, n = FakeHealth(), FakeNotifier()
    task = asyncio.create_task(main.monitor(cfg, h, n, Watch()))
    await asyncio.sleep(0.2)
    assert n.calls == [("Tracker started", "all")], n.calls
    n.calls.clear()

    # a short outage: chat apps only, nothing by email, recovery is quiet too
    h.probs = {"disconnected": ("AIS feed disconnected", "down")}
    await asyncio.sleep(0.4)
    h.probs = {}
    await asyncio.sleep(0.3)
    assert n.calls == [("PROBLEM: AIS feed disconnected", "quiet"), ("Recovered: AIS feed disconnected", "quiet")], n.calls
    n.calls.clear()

    # a long outage: email follows once, and the recovery then goes everywhere
    h.probs = {"disconnected": ("AIS feed disconnected", "down")}
    await asyncio.sleep(2.4)
    assert n.calls == [("PROBLEM: AIS feed disconnected", "quiet"),
                       ("PROBLEM (still going): AIS feed disconnected", "email_extra")], n.calls
    h.probs = {}
    await asyncio.sleep(0.3)
    assert n.calls[-1] == ("Recovered: AIS feed disconnected", "all"), n.calls
    n.calls.clear()

    # serious problems are not quieted
    h.probs = {"feed_error": ("AIS feed error", "bad key")}
    await asyncio.sleep(2.4)
    assert n.calls == [("PROBLEM: AIS feed error", "all")], n.calls
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


asyncio.run(scenario())
print("monitor policy OK")

# ---------------------------------------------------------------- diagnostics
closed = socket.socket()
closed.bind(("127.0.0.1", 0))
port_closed = closed.getsockname()[1]
closed.close()
assert "tcp failed" in main.diagnose("127.0.0.1", port_closed, timeout=1), main.diagnose("127.0.0.1", port_closed, 1)

plain = socket.socket()
plain.bind(("127.0.0.1", 0))
plain.listen(5)
held = []
threading.Thread(target=lambda: held.append(plain.accept()), daemon=True).start()
out = main.diagnose("localhost", plain.getsockname()[1], timeout=0.7)
assert "tcp ok" in out and "tls failed" in out, out
assert main.diagnose("no-such-host.invalid", 443, timeout=1).startswith("dns failed")
print("diagnose OK")
print("OUTAGE ALERTS OK")
