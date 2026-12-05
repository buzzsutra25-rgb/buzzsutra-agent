"""Voice (Edge neural voice, offline Piper fallback) + a steady music bed from your tracks. No sound effects."""
import asyncio, glob, os, random, subprocess, tarfile, tempfile, urllib.request
import numpy as np
from ..common import CFG, LANG, log, ROOT

SR = 44100
HERE = os.path.dirname(__file__)
P = CFG["production"]


def _decode(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64)


def _trim(a):
    idx = np.where(np.abs(a) > 0.01)[0]
    return a[max(idx[0] - 400, 0): idx[-1] + 1600] if len(idx) else a


def _edge(text, out, voice=None):
    import edge_tts
    async def go():
        v = voice or (LANG["voice"] if P["voice"] == "auto" else P["voice"])
        await edge_tts.Communicate(text, v, rate=P["voice_rate"]).save(out)
    asyncio.run(go())


_piper = {}


def _piper_voice():
    if "v" not in _piper:
        from piper import PiperVoice
        name = LANG["fallback_voice"] if P["fallback_voice"] == "auto" else P["fallback_voice"]
        d = os.path.join(ROOT, ".cache", f"vits-piper-{name}-medium")
        if not os.path.isdir(d):
            os.makedirs(os.path.dirname(d), exist_ok=True)
            url = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-{name}-medium.tar.bz2"
            tmp = d + ".tar.bz2"
            urllib.request.urlretrieve(url, tmp)
            with tarfile.open(tmp) as t:
                t.extractall(os.path.dirname(d))
            os.remove(tmp)
        _piper["v"] = PiperVoice.load(os.path.join(d, f"{name}-medium.onnx"))
    return _piper["v"]


def _piper_tts(text, out):
    import wave
    from piper import SynthesisConfig
    with wave.open(out, "wb") as w:
        _piper_voice().synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=0.88))


def speak(text, voice=None):
    with tempfile.TemporaryDirectory() as td:
        try:
            out = os.path.join(td, "v.mp3"); _edge(text, out, voice)
            used = "edge"
        except Exception as e:
            log.warning("Edge voice failed (%s) -> Piper fallback", e)
            out = os.path.join(td, "v.wav"); _piper_tts(text, out)
            used = "piper"
        return _trim(_decode(out)), used


def _rms(a):
    return float(np.sqrt(np.mean(a ** 2))) if len(a) else 0.0


def _music(n):
    """One continuous bed from your tracks in agent/video/music/. Longer track -> one unbroken section;
    shorter -> looped with a 2s crossfade so there is no jump. No tracks -> voice only."""
    tracks = glob.glob(os.path.join(HERE, "music", "*.mp3")) + glob.glob(os.path.join(HERE, "music", "*.wav"))
    if not tracks:
        log.warning("No music tracks in agent/video/music/ -> voice only")
        return np.zeros(n)
    m = _decode(random.choice(tracks))
    if len(m) > n + 4 * SR:
        start = random.randint(int(2 * SR), len(m) - n - SR)  # skip the track's own intro
        out = m[start:start + n].copy()
    else:
        xf = int(2 * SR); out = m.copy()
        while len(out) < n:
            ramp = np.linspace(0, 1, xf)
            out = np.concatenate([out[:-xf], out[-xf:] * (1 - ramp) + m[:xf] * ramp, m[xf:]])
        out = out[:n]
    return out / (_rms(out) + 1e-9)


def build(scenes, out_wav, pads=None, lead=0.0):
    """Adds start/vo_end/end to each scene, writes the mixed track. Returns (total_seconds, voice_engine).
    lead = seconds of cover frame before the first word."""
    t, parts, engines = 0.15 + lead, [], set()
    for i, s in enumerate(scenes):
        a, used = speak(s["vo"]); engines.add(used)
        d = len(a) / SR
        pad = 0.9 if i == len(scenes) - 1 else P.get("scene_gap", 0.08)
        s["start"], s["vo_end"], s["end"] = round(t, 3), round(t + d, 3), round(t + d + pad, 3)
        parts.append((t, a)); t += d + pad
    total = t + 0.3
    n = int(total * SR)
    vo = np.zeros(n)
    for st, a in parts:
        i = int(st * SR); vo[i:i + len(a)] += a[: n - i]
    vo = vo / (np.abs(vo).max() + 1e-9) * 0.9
    # steady bed: one fixed level under the voice for the whole video (no pumping), fade in/out only
    mus = _music(n) * _rms(vo[np.abs(vo) > 0.02]) * P.get("music_level", 0.2)
    fi, fo = int(0.6 * SR), int(1.5 * SR)
    mus[:fi] *= np.linspace(0, 1, fi); mus[-fo:] *= np.linspace(1, 0, fo)
    mix = vo + mus
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.95
    import wave
    with wave.open(out_wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((mix * 32767).astype(np.int16).tobytes())
    return round(total, 3), "+".join(sorted(engines))
