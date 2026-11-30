"""Voice (Edge neural voice, offline Piper fallback) + music bed (your tracks or a synth beat) + SFX."""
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


def _edge(text, out):
    import edge_tts
    async def go():
        voice = LANG["voice"] if P["voice"] == "auto" else P["voice"]
        await edge_tts.Communicate(text, voice, rate=P["voice_rate"]).save(out)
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


def speak(text):
    with tempfile.TemporaryDirectory() as td:
        try:
            out = os.path.join(td, "v.mp3"); _edge(text, out)
            used = "edge"
        except Exception as e:
            log.warning("Edge voice failed (%s) -> Piper fallback", e)
            out = os.path.join(td, "v.wav"); _piper_tts(text, out)
            used = "piper"
        return _trim(_decode(out)), used


def _music(n, total):
    """Your royalty-free tracks from agent/video/music/. No tracks -> no music (no robotic synth beat)."""
    tracks = glob.glob(os.path.join(HERE, "music", "*.mp3")) + glob.glob(os.path.join(HERE, "music", "*.wav"))
    if not tracks:
        log.warning("No music tracks in agent/video/music/ -> voice only")
        return np.zeros(n)
    m = _decode(random.choice(tracks))
    start = random.randint(0, max(0, len(m) - n)) if len(m) > n * 1.5 else 0   # don't always start at 0:00
    m = np.tile(m[start:], int(np.ceil(n / max(1, len(m) - start))) + 1)[:n]
    fade = int(0.8 * SR); m[:fade] *= np.linspace(0, 1, fade)
    return m / (np.abs(m).max() + 1e-9) * 0.5


def build(scenes, out_wav, pads=None):
    """Adds start/vo_end/end to each scene, writes the mixed track. Returns (total_seconds, voice_engine)."""
    t, parts, engines = 0.35, [], set()
    for i, s in enumerate(scenes):
        a, used = speak(s["vo"]); engines.add(used)
        d = len(a) / SR
        pad = 0.9 if i == len(scenes) - 1 else 0.3
        s["start"], s["vo_end"], s["end"] = round(t, 3), round(t + d, 3), round(t + d + pad, 3)
        parts.append((t, a)); t += d + pad
    total = t + 0.3
    n = int(total * SR)
    vo = np.zeros(n)
    for st, a in parts:
        i = int(st * SR); vo[i:i + len(a)] += a[: n - i]
    vo = vo / (np.abs(vo).max() + 1e-9) * 0.9
    mus = _music(n, total)
    mus[-int(1.5 * SR):] *= np.linspace(1, 0, int(1.5 * SR))
    sfx = np.zeros(n)
    for sc in scenes[1:]:  # soft "swish" on scene changes: low, filtered, quiet
        L = int(0.35 * SR); i = int(sc["start"] * SR) - L // 2
        if 0 <= i and i + L < n:
            x = np.convolve(np.random.randn(L), np.ones(60) / 60, "same")
            sfx[i:i + L] += 0.25 * x * np.sin(np.linspace(0, np.pi, L)) ** 3
    duck = 1 - 0.6 * np.clip(np.convolve(np.abs(vo), np.ones(4410) / 4410, "same") * 12, 0, 1)
    mix = vo + mus * duck * 0.35 + sfx
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.95
    import wave
    with wave.open(out_wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((mix * 32767).astype(np.int16).tobytes())
    return round(total, 3), "+".join(sorted(engines))
