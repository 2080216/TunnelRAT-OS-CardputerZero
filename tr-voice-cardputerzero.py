#!/usr/bin/env python3
"""
Tunnel R.A.T. - voice passphrase unlock  (CardputerZero).

Offline speaker+phrase match: records your spoken passphrase, turns it into
MFCC features, and compares with DTW (dynamic time warping). No cloud, no big
model - just numpy. It checks that the RIGHT PHRASE is said in ROUGHLY your
voice; pair it with the PIN as a convenience factor, not a bank vault.

  tr-voice enroll [secs]   record the passphrase 3x, build templates + threshold
  tr-voice verify [secs]   record once, print d=NN and PASS/FAIL
  tr-voice thresh [value]  show or set the pass threshold
  tr-voice status          enrolled? threshold? where stored?
  tr-voice clear           forget the enrolled voice

Store: /opt/tunnel-rat/voice/voice.json  (falls back to ~/.config/tr-voice/)
"""
import os, sys, json, time, wave, subprocess, struct, math

VOICE_DIR = "/opt/tunnel-rat/voice"
FALLBACK_DIR = os.path.expanduser("~/.config/tr-voice")
REC_SECS = 3.0
SR = 16000
N_ENROLL = 3
MIN_FRAMES = 25           # ~0.3s of voiced audio; below this a take is rejected
LEAD = 0.7                # let pw-record actually open the stream before "SPEAK NOW"
BEEP_WAV = "/tmp/tr_voice_beep.wav"


def _store_dir():
    for d in (VOICE_DIR, FALLBACK_DIR):
        try:
            os.makedirs(d, exist_ok=True)
            t = os.path.join(d, ".w")
            open(t, "w").close(); os.remove(t)
            return d
        except Exception:
            continue
    return FALLBACK_DIR


STORE = os.path.join(_store_dir(), "voice.json")


def _have(tool):
    return subprocess.run(["bash", "-lc", "command -v %s" % tool],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def _user_prefix():
    import pwd
    user = os.environ.get("SUDO_USER") or os.environ.get("USER") or "pi"
    try:
        uid = pwd.getpwnam(user).pw_uid
    except Exception:
        uid = int(os.environ.get("SUDO_UID") or 1000)
    if os.geteuid() == uid:
        rt = os.environ.get("XDG_RUNTIME_DIR") or ("/run/user/%d" % uid)
        os.environ.setdefault("XDG_RUNTIME_DIR", rt)
        return []
    rt = "/run/user/%d" % uid
    return ["sudo", "-u", user, "env", "XDG_RUNTIME_DIR=%s" % rt,
            "PULSE_RUNTIME_PATH=%s/pulse" % rt]


def _record(path, secs):
    """Open the recorder, wait LEAD for the stream to actually come up, THEN
    tell the user to speak - so pw-record's cold start doesn't eat the first
    words (that was the 5-frame bug)."""
    pre = _user_prefix()
    total = secs + LEAD
    if _have("pw-record"):
        cmd = pre + ["timeout", "%g" % total, "pw-record",
                     "--rate", str(SR), "--channels", "1", path]
    else:
        cmd = pre + ["timeout", "%g" % total, "arecord", "-q", "-f", "S16_LE",
                     "-r", str(SR), "-c", "1", "-d", str(int(math.ceil(total))),
                     "-D", "default", path]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(LEAD)
    print("  >>> SPEAK NOW (%.1fs) <<<" % secs); sys.stdout.flush()
    time.sleep(secs + 0.3)
    try:
        p.wait(timeout=2)
    except Exception:
        try:
            p.terminate()
        except Exception:
            pass


def _read_wav(path):
    """Robust PCM read: finds the data chunk and reads to EOF, so a
    timeout-killed recorder with an unfinalized header still works."""
    import numpy as np
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:4] != b"RIFF":
        return np.zeros(0, dtype=np.float32)
    sr = SR
    i = 12
    data = b""
    while i + 8 <= len(raw):
        cid = raw[i:i + 4]
        size = struct.unpack("<I", raw[i + 4:i + 8])[0]
        body = raw[i + 8:i + 8 + size]
        if cid == b"fmt " and len(body) >= 16:
            sr = struct.unpack("<I", body[4:8])[0]
        elif cid == b"data":
            data = raw[i + 8:]            # to EOF, ignore (maybe wrong) size
            break
        i += 8 + size + (size & 1)
    if not data:
        return np.zeros(0, dtype=np.float32), sr
    n = len(data) // 2
    pcm = np.frombuffer(data[:n * 2], dtype="<i2").astype(np.float32) / 32768.0
    return pcm, sr


def _trim(sig, sr):
    """Drop leading/trailing near-silence by a moving-RMS gate."""
    import numpy as np
    if len(sig) < sr // 10:
        return sig
    w = int(0.02 * sr)
    e = np.convolve(sig ** 2, np.ones(w) / w, mode="same")
    floor = np.percentile(e, 20)          # steady room-noise level
    peak = float(e.max())
    thr = floor + 0.20 * (peak - floor)   # gate just above the noise floor
    if thr <= 0:
        thr = peak * 0.1
    idx = np.where(e > thr)[0]
    if len(idx) < 2:
        return sig
    trimmed = sig[max(0, idx[0] - w): idx[-1] + w]
    if len(trimmed) < int(0.25 * sr):     # trimmed away too much -> keep the take
        return sig
    return trimmed


def _mfcc(sig, sr, nmfcc=13, nfilt=26, win=0.025, hop=0.010, nfft=512, preemph=0.97):
    import numpy as np
    if len(sig) < int(win * sr):
        return np.zeros((0, nmfcc), dtype=np.float32)
    sig = np.append(sig[0], sig[1:] - preemph * sig[:-1])
    flen, fstep = int(win * sr), int(hop * sr)
    nfr = 1 + (len(sig) - flen) // fstep
    idx = (np.tile(np.arange(flen), (nfr, 1))
           + np.tile(np.arange(0, nfr * fstep, fstep), (flen, 1)).T).astype(int)
    frames = sig[idx] * np.hamming(flen)
    mag = np.abs(np.fft.rfft(frames, nfft))
    powr = (mag ** 2) / nfft
    highmel = 2595 * np.log10(1 + (sr / 2) / 700)
    mel = np.linspace(0, highmel, nfilt + 2)
    hz = 700 * (10 ** (mel / 2595) - 1)
    binp = np.floor((nfft + 1) * hz / sr).astype(int)
    fb = np.zeros((nfilt, nfft // 2 + 1))
    for m in range(1, nfilt + 1):
        l, c, r = binp[m - 1], binp[m], binp[m + 1]
        for k in range(l, c):
            fb[m - 1, k] = (k - l) / max(1, c - l)
        for k in range(c, r):
            fb[m - 1, k] = (r - k) / max(1, r - c)
    feat = np.dot(powr, fb.T)
    feat = np.where(feat == 0, np.finfo(float).eps, feat)
    logfb = np.log(feat)
    M = logfb.shape[1]
    dct = np.cos(np.pi * np.outer(np.arange(M), (2 * np.arange(nmfcc) + 1)) / (2 * M))
    mf = np.dot(logfb, dct)
    mf -= mf.mean(axis=0, keepdims=True)        # cepstral mean normalization
    dl = np.gradient(mf, axis=0) if len(mf) > 1 else np.zeros_like(mf)
    return np.hstack([mf, dl]).astype(np.float32)   # static + delta (dynamics)


def _dtw(a, b):
    import numpy as np
    na, nb = len(a), len(b)
    if na == 0 or nb == 0:
        return 1e9
    prev = np.full(nb + 1, np.inf)
    prev[0] = 0.0
    for i in range(1, na + 1):
        d = np.sqrt(((b - a[i - 1]) ** 2).sum(axis=1))
        cur = np.full(nb + 1, np.inf)
        for j in range(1, nb + 1):
            cur[j] = d[j - 1] + min(prev[j], cur[j - 1], prev[j - 1])
        prev = cur
    return float(prev[nb] / (na + nb))


def _features(secs):
    import numpy as np
    tmp = "/tmp/tr_voice_rec.wav"
    _record(tmp, secs)
    sig, sr = _read_wav(tmp)
    try:
        os.remove(tmp)
    except Exception:
        pass
    sig = _trim(sig, sr)
    return _mfcc(sig, sr)


def _load():
    try:
        return json.load(open(STORE))
    except Exception:
        return None


def _save(obj):
    with open(STORE, "w") as fh:
        json.dump(obj, fh)
    try:
        import pwd
        u = os.environ.get("SUDO_USER") or "pi"
        pw = pwd.getpwnam(u)
        if os.geteuid() == 0:
            os.chown(STORE, pw.pw_uid, pw.pw_gid)
    except Exception:
        pass


def _make_beep():
    try:
        w = wave.open(BEEP_WAV, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        fr = [int(9000 * math.sin(2 * math.pi * 1000 * i / 16000)) for i in range(1600)]
        w.writeframes(b"".join(struct.pack("<h", s) for s in fr)); w.close()
    except Exception:
        pass


def enroll(secs):
    import numpy as np
    print("Enrolling your passphrase. Say the SAME phrase %d times." % N_ENROLL)
    print("Pick something short - 'open sesame rat', 'let me in', etc.\n")
    good = []
    attempts = 0
    while len(good) < N_ENROLL and attempts < N_ENROLL + 4:
        input("  [%d/%d] press Enter, get ready... " % (len(good) + 1, N_ENROLL))
        attempts += 1
        f = _features(secs)
        if len(f) >= MIN_FRAMES:
            good.append(f.tolist())
            print("  captured (%d frames)" % len(f))
        else:
            print("  -> only %d frames (too short/quiet). Speak right after SPEAK NOW; retrying."
                  % len(f))
    if len(good) < 2:
        print("\nNot enough clean samples - try again somewhere quieter."); return 1
    # threshold from pairwise self-distances
    arrs = [np.array(f, dtype=np.float32) for f in good]
    dists = [_dtw(arrs[i], arrs[j]) for i in range(len(arrs)) for j in range(i + 1, len(arrs))]
    smean = sum(dists) / len(dists)
    smax = max(dists)
    thr = round(smax * 1.15 + 1.0, 3)       # tight: just above worst self-distance
    _save({"templates": good, "threshold": thr, "secs": secs,
           "self_mean": round(smean, 3), "self_max": round(smax, 3)})
    print("\nEnrolled %d samples. self-distance mean=%.2f max=%.2f -> threshold=%.2f"
          % (len(good), smean, smax, thr))
    print("Test it:  tr-voice verify")
    return 0


def verify(secs, quiet=False):
    import numpy as np
    d = _load()
    if not d or not d.get("templates"):
        if not quiet:
            print("no voice enrolled - run: tr-voice enroll")
        return 2
    secs = d.get("secs", secs)
    f = _features(secs)
    if len(f) < 5:
        if not quiet:
            print("d=--  FAIL (too short / silent)")
        return 1
    arrs = [np.array(t, dtype=np.float32) for t in d["templates"]]
    best = min(_dtw(a, f) for a in arrs)
    thr = d.get("threshold", 50.0)
    ok = best <= thr
    if not quiet:
        print("d=%.2f  thresh=%.2f  -> %s" % (best, thr, "PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    arg = sys.argv[2] if len(sys.argv) > 2 else None
    try:
        import numpy  # noqa
    except Exception:
        sys.exit("need python3-numpy")
    if cmd == "enroll":
        return enroll(float(arg) if arg else REC_SECS)
    if cmd == "verify":
        return verify(float(arg) if arg else REC_SECS)
    if cmd == "thresh":
        d = _load() or {}
        if not d:
            print("not enrolled"); return 1
        if arg:
            d["threshold"] = float(arg); _save(d); print("threshold set to %.2f" % d["threshold"])
        else:
            print("threshold = %.2f (self max %.2f)" % (d.get("threshold", 0), d.get("self_max", 0)))
        return 0
    if cmd == "status":
        d = _load()
        if not d:
            print("voice: NOT enrolled   (store: %s)" % STORE); return 0
        print("voice: enrolled %d samples, threshold %.2f, %.1fs phrase"
              % (len(d.get("templates", [])), d.get("threshold", 0), d.get("secs", REC_SECS)))
        print("store: %s" % STORE)
        return 0
    if cmd == "clear":
        try:
            os.remove(STORE); print("voice enrollment cleared")
        except Exception:
            print("nothing to clear")
        return 0
    print("usage: enroll [secs] | verify [secs] | thresh [v] | status | clear")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as e:
        sys.stderr.write("voice: %r\n" % e)
        sys.exit(1)
