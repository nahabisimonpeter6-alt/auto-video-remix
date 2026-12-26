"""DJ moves and synthesized sounds. Audio is float stereo; none of these change its length."""
import shutil, subprocess as sp, tempfile
import numpy as np
from scipy.signal import butter, sosfilt
SR = 48000
MOVES = ["loop", "scratch", "echo", "riser"]

def _fade(x, n=240):
    n = min(n, len(x) // 2)
    r = np.linspace(0, 1, n)[:, None]
    x[:n] *= r; x[-n:] *= r[::-1]
    return x

def _add(x, s, at, gain=1.0):
    at = max(at, 0); m = min(len(s), len(x) - at)
    if m > 0: x[at:at + m] += s[:m] * gain

def loop_roll(x, beat):
    """Last 4 beats: 1, 1, 1/2, 1/2, then quarter and eighth loops of one captured beat."""
    start = len(x) - 4 * beat
    if start < 0: return x
    src, pos = x[start:start + beat].copy(), start
    for size, times in ((1, 2), (.5, 2), (.25, 2), (.125, 4)):
        for _ in range(times):
            n = min(int(beat * size), len(x) - pos)
            x[pos:pos + n] = _fade(src[:n].copy()); pos += n
    return x

def scratch(x, beat):
    """Baby and chirp scratches on the last 2 beats: the 'record' is pushed and pulled."""
    start = len(x) - 2 * beat
    if start < 0: return x
    src, out = x[start:start + beat].copy(), []
    for size, depth in ((.5, .45), (.5, .6), (.25, .3), (.25, .3), (.5, .7)):
        n = int(beat * size)
        t = np.linspace(0, 1, n)
        pos = (1 - np.cos(2 * np.pi * t)) / 2 * min(depth * beat, len(src) - 1)
        y = np.stack([np.interp(pos, np.arange(len(src)), src[:, c]) for c in (0, 1)], 1)
        out.append(_fade(y.astype(np.float32)) * 1.2)
    y = np.concatenate(out)[:len(x) - start]
    x[start:start + len(y)] = y
    return x

def echo_out(x, beat):
    """Outgoing track: rising high-pass plus 3/4-beat echoes."""
    hp = sosfilt(butter(2, 900, "highpass", fs=SR, output="sos"), x, axis=0)
    p = np.linspace(0, 1, len(x))[:, None]
    y = x * (1 - p) + hp * p
    wet, d = y.copy(), beat * 3 // 4
    for k in range(1, 5): _add(wet, y[:-d * k] if d * k < len(y) else y[:0], d * k, 0.5 ** k)
    return wet.astype(np.float32)

def _stereo(s):
    return _fade(np.repeat(s[:, None], 2, 1).astype(np.float32))

def riser(beat):
    n = 8 * beat; t = np.linspace(0, 1, n)
    noise = np.random.default_rng(1).standard_normal(n)
    noise = sosfilt(butter(2, 2500, "highpass", fs=SR, output="sos"), noise)
    tone = np.sin(2 * np.pi * np.cumsum(200 + 1400 * t ** 2) / SR)
    return _stereo((noise * 0.12 + tone * 0.1) * t ** 2)

def impact():
    t = np.arange(SR) / SR
    return _stereo(np.sin(2 * np.pi * np.cumsum(40 + 80 * np.exp(-t * 12)) / SR) * np.exp(-t * 4) * 0.6)

def airhorn():
    blasts = []
    for length in (.14, .14, .7):
        t = np.arange(int(SR * length)) / SR
        s = sum(((f * t) % 1) - .5 for f in (392, 494, 587)) * 0.22
        blasts += [_stereo(s), np.zeros((int(SR * .06), 2), np.float32)]
    return np.concatenate(blasts)

def siren():
    t = np.arange(int(SR * 1.6)) / SR
    return _stereo(np.sin(2 * np.pi * np.cumsum(900 + 400 * np.sin(2 * np.pi * 2.5 * t)) / SR) * 0.2)

def voice_tag(text, path=None):
    """Your own recording if given, else a computer voice (espeak-ng). Returns None if neither."""
    with tempfile.TemporaryDirectory() as d:
        if not path:
            if not shutil.which("espeak-ng"): return None
            path = f"{d}/tag.wav"
            sp.run(["espeak-ng", "-v", "en", "-p", "25", "-s", "135", "-w", path, text], check=True)
        raw = sp.run(["ffmpeg", "-v", "error", "-i", str(path), "-af", "aecho=0.8:0.7:90|180:0.35|0.2",
                      "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    y = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    return y * (0.7 / (np.abs(y).max() + 1e-9))

def say_over(x, voice, at):
    """Mix the voice in and duck the music under it."""
    m = min(len(voice), len(x) - at)
    if m <= 0: return
    duck = np.ones((m, 1), np.float32) * 0.4
    r = min(4800, m // 2)
    duck[:r] = np.linspace(1, .4, r)[:, None]; duck[-r:] = np.linspace(.4, 1, r)[:, None]
    x[at:at + m] *= duck
    x[at:at + m] += voice[:m]
