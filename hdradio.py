#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""HD Radio player.   Start: python3 hdradio.py    Page: http://localhost:8095    Stop: Ctrl+C

Uses nrsc5 (built by install.sh) and an RTL-SDR dongle. Sound comes out of this computer's speaker.
Songs and artwork stay in memory. Only your station buttons are saved (stations.json).
"""
import sys
sys.dont_write_bytecode = True
import collections, ctypes, json, os, queue, re, shutil, signal, subprocess, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8095
PLACES = [os.environ.get("NRSC5_DIR"), os.path.join(HERE, "nrsc5"), os.path.expanduser("~/sdr/nrsc5"), os.path.expanduser("~/nrsc5")]
ROOT = next((p for p in PLACES if p and os.path.exists(os.path.join(p, "build", "src", "libnrsc5.so"))), PLACES[1])
TEST = os.environ.get("HD_TEST")
STATIONS = [[88.5, "WAMU"], [90.1, "C-SPAN Radio"], [90.9, "Classical WETA"], [96.3, "WHUR"], [97.1, "WASH"], [99.5, "Hot 99.5"], [101.1, "DC101"], [103.5, "WTOP"]]
lib = os.path.join(ROOT, "build", "src", "libnrsc5.so")
if not os.path.exists(lib):
    sys.exit(f"nrsc5 isn't built yet: I expected {lib}\nRun this first: bash install.sh.")
ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
sys.path.insert(0, os.path.join(ROOT, "support"))
import nrsc5
from nrsc5 import EventType as E

lock = threading.RLock()
want = {"freq": 96.3, "gain": None, "on": True}
st = {}
sound = queue.Queue(maxsize=60)
retune, done = threading.Event(), threading.Event()


def fresh():
    st.update(state="tuning", error="", name="", slogan="", message="", programs={}, songs={}, mer=None, ber=None, since=time.time(), heard=0)
    st.setdefault("program", 0)
    st.setdefault("muted", False)
    st["lots"] = collections.OrderedDict()
    st["history"] = collections.deque(maxlen=12)


fresh()


def program(n):
    return st["programs"].setdefault(n, {"name": "", "type": "", "public": True})


def picture(b):
    return "image/jpeg" if b[:3] == b"\xff\xd8\xff" else "image/png" if b[:8] == b"\x89PNG\r\n\x1a\n" else None


def pretty(t):
    return "" if t.name == "UNDEFINED" else t.name.replace("_", " ").capitalize().replace("And blues", "and blues")


def event(kind, evt, tag):
    if tag != st["since"]:
        return                                  # left over from the last station
    if kind == E.AUDIO:
        if evt.program == st["program"]:
            st["heard"] = time.time()
            if not st["muted"]:
                try:
                    sound.put_nowait(bytes(evt.data))
                except queue.Full:
                    pass
        return
    with lock:
        if kind == E.LOST_DEVICE:
            st.update(state="error", error="The radio stopped. Unplug the dongle, wait 5 seconds, plug it back in, then pick a station.")
        elif kind == E.SYNC:
            st["state"] = "locked"
        elif kind == E.LOST_SYNC:
            st["state"] = "searching"
        elif kind == E.MER:
            st["mer"] = [round(evt.lower, 1), round(evt.upper, 1)]
        elif kind == E.BER:
            st["ber"] = evt.cber
        elif kind == E.STATION_NAME:
            st["name"] = (evt.name or "").strip()
        elif kind == E.STATION_SLOGAN:
            st["slogan"] = (evt.slogan or "").strip()
        elif kind == E.STATION_MESSAGE:
            st["message"] = (evt.message or "").strip()
        elif kind == E.AUDIO_SERVICE:
            program(evt.program).update(type=pretty(evt.type), public=evt.access.name == "PUBLIC")
        elif kind == E.SIG:
            for s in evt:
                if s.type.name == "AUDIO":
                    program(s.number - 1)["name"] = (s.name or "").strip()
        elif kind == E.ID3:
            song = {"title": (evt.title or "").strip(), "artist": (evt.artist or "").strip(), "album": (evt.album or "").strip(), "lot": None}
            if evt.xhdr and evt.xhdr.param == 0 and evt.xhdr.lot is not None:
                song["lot"] = evt.xhdr.lot
            old = st["songs"].get(evt.program, {})
            if (song["title"], song["artist"]) != (old.get("title"), old.get("artist")) and song["title"]:
                st["history"].appendleft([time.strftime("%-I:%M %p"), evt.program, song["title"], song["artist"]])
            st["songs"][evt.program] = song
        elif kind == E.LOT and len(evt.data) < 2_000_000:
            data = bytes(evt.data)
            t = picture(data)
            if t:
                logo = evt.component.data.mime.name == "STATION_LOGO"
                st["lots"][(evt.service.number - 1, "logo" if logo else evt.lot)] = (t, data)
                while len(st["lots"]) > 40:
                    st["lots"].popitem(last=False)


def art():
    p, song = st["program"], st["songs"].get(st["program"], {})
    for k in ((p, song.get("lot")), (p, "logo")):
        if k in st["lots"]:
            return k
    return None


def speaker():
    """Hands sound to whichever player this computer has."""
    cmd = next((c for c in (["pacat", "--raw", "--rate=44100", "--channels=2", "--format=s16le", "--latency-msec=400"],
                            ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", "44100", "-c", "2", "--buffer-time=500000"]) if shutil.which(c[0])), None)
    if not cmd:
        st["error"] = "No sound player found. Run: sudo apt install -y pulseaudio-utils"
        while not done.is_set():
            sound.get()
    p = None
    while not done.is_set():
        try:
            b = sound.get(timeout=1)
        except queue.Empty:
            continue
        if p is None or p.poll() is not None:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            p.stdin.write(b)
            p.stdin.flush()
        except OSError:
            p = None
            time.sleep(1)
    if p:
        p.kill()


def tuner():
    while not done.is_set():
        retune.clear()
        with lock:
            fresh()
            tag, f, gain, on = st["since"], want["freq"], want["gain"], want["on"]
            if not on:
                st["state"] = "off"
        if not on:
            retune.wait()
            continue
        while not sound.empty():
            sound.get_nowait()
        r = None
        try:
            r = nrsc5.NRSC5(lambda k, e: event(k, e, tag))
            if TEST:
                r.open_pipe()
            else:
                r.open(0)
                r.set_frequency(f * 1e6)
                r.set_auto_gain(gain is None)
                if gain is not None:
                    r.set_gain(gain)
            r.start()
            if TEST:
                with open(TEST, "rb") as fh:
                    while not retune.is_set() and not done.is_set():
                        b = fh.read(297_000)
                        if not b:
                            fh.seek(0)
                            continue
                        r.pipe_samples_cu8(b)
                        time.sleep(.1)
            else:
                retune.wait()
        except nrsc5.NRSC5Error:
            with lock:
                st.update(state="error", error="I can't open the radio. Close SDR++ and anything else using the dongle, then pick a station.")
            retune.wait()
        finally:
            if r is not None and r.radio:
                try:
                    r.stop()
                    r.close()
                except nrsc5.NRSC5Error:
                    pass


def load():
    try:
        with open(os.path.join(HERE, "stations.json")) as f:
            return [[round(float(a), 1), str(b)[:30]] for a, b in json.load(f)]
    except (OSError, ValueError, TypeError):
        return [list(s) for s in STATIONS]


def snapshot():
    with lock:
        k, now = art(), time.time()
        return {"freq": want["freq"], "on": want["on"], "gain": want["gain"], "state": st["state"], "error": st["error"], "name": st["name"], "slogan": st["slogan"],
                "message": st["message"], "program": st["program"], "programs": {str(n): p for n, p in sorted(st["programs"].items()) if p["public"]},
                "song": st["songs"].get(st["program"], {}), "songs": {str(n): s for n, s in st["songs"].items()}, "mer": st["mer"], "ber": st["ber"], "muted": st["muted"],
                "playing": now - st["heard"] < 2, "secs": round(now - st["since"]), "art": f"{st['since']}-{k[0]}-{k[1]}-{len(st['lots'][k][1])}" if k else "",
                "history": list(st["history"]), "stations": load()}


class Web(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json"):
        self.send_response(200)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")):
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def ok(self):
        return self.headers.get("Host", "").split(":")[0] in ("localhost", "127.0.0.1")

    def do_GET(self):
        path = self.path.partition("?")[0]
        if not self.ok():
            return self.send_error(403)
        if path == "/":
            with open(os.path.join(HERE, "hdradio.html"), "rb") as f:
                self.reply(f.read(), "text/html; charset=utf-8")
        elif path == "/data":
            self.reply(json.dumps(snapshot()).encode())
        elif path == "/art":
            with lock:
                k = art()
                t, b = st["lots"][k] if k else (None, None)
            self.reply(b, t) if b else self.send_error(404)
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.ok() or self.headers.get("X-HD") != "1":
            return self.send_error(403)
        try:
            q = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 4096)))
            with lock:
                if q["do"] == "tune":
                    f = round(float(q["freq"]), 1)
                    if not 87.5 <= f <= 108:
                        raise ValueError
                    want.update(freq=f, on=True)
                    st["program"] = 0
                    retune.set()
                elif q["do"] == "program":
                    st["program"] = max(0, min(7, int(q["n"])))
                    while not sound.empty():
                        sound.get_nowait()
                elif q["do"] == "power":
                    want["on"] = bool(q["on"])
                    retune.set()
                elif q["do"] == "mute":
                    st["muted"] = bool(q["on"])
                elif q["do"] == "gain":
                    want["gain"] = None if q["gain"] is None else max(0.0, min(49.6, float(q["gain"])))
                    retune.set()
                elif q["do"] == "save":
                    s = [x for x in load() if x[0] != want["freq"]]
                    if q["on"]:
                        s = sorted(s + [[want["freq"], str(q.get("name") or st["name"] or want["freq"])[:30]]])
                    with open(os.path.join(HERE, "stations.json"), "w") as f:
                        json.dump(s, f)
                else:
                    raise ValueError
        except (ValueError, KeyError, TypeError, queue.Empty):
            return self.send_error(400)
        self.reply(b"{}")

    def log_message(self, *a):
        pass


def main():
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Web)
    except OSError:
        sys.exit(f"Port {PORT} is busy. Is the HD Radio player already running?")
    srv.daemon_threads = True
    t = threading.Thread(target=tuner, daemon=True)
    t.start()
    threading.Thread(target=speaker, daemon=True).start()
    print(f"HD Radio: http://localhost:{PORT}\nPress Ctrl+C to stop.", flush=True)
    if "--no-browser" not in sys.argv:
        threading.Timer(1, webbrowser.open, [f"http://localhost:{PORT}"]).start()

    def bye(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, bye)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        done.set()
        retune.set()
        t.join(5)
        time.sleep(1.1)
        print("\nStopped.")


if __name__ == "__main__":
    main()
