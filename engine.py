#!/usr/bin/env python3
"""AutoDJ engine: scan -> analyse -> order -> beatmatch -> render (resumable)."""
import argparse, hashlib, json, os, subprocess as sp, sys, time, wave
from pathlib import Path
import numpy as np
import librosa
from scipy.signal import butter, sosfiltfilt
import fx as dj_fx

SR = 48000
EXT = {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".mp4", ".mkv", ".mov", ".webm", ".avi"}

def run(cmd, **kw):
    r = sp.run(cmd, capture_output=True, **kw)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace")[-800:])
    return r.stdout

def say(pct, msg, t0):
    eta = (time.time() - t0) * (100 - pct) / pct if pct > 25 else -1
    print(f"PROGRESS|{pct:.0f}|{eta:.0f}|{msg}", flush=True)

def decode(path, start=0.0, dur=None, rate=1.0):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.4f}"]
    if dur: cmd += ["-t", f"{dur:.4f}"]
    cmd += ["-i", str(path), "-vn", "-af", f"atempo={rate:.6f}", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"]
    return np.frombuffer(run(cmd), np.float32).reshape(-1, 2).copy()

def probe(path):
    out = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))
    video = any(s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic") for s in out["streams"])
    audio = any(s["codec_type"] == "audio" for s in out["streams"])
    tags = {k.lower(): v for k, v in out["format"].get("tags", {}).items()}
    title = " - ".join(x for x in (tags.get("artist"), tags.get("title")) if x) or path.stem
    return video, audio, title

def analyse(path, cache):
    st = path.stat()
    key = hashlib.sha1(f"{path.resolve()}{st.st_size}{st.st_mtime}".encode()).hexdigest()
    f = cache / f"{key}.json"
    if f.exists(): return json.loads(f.read_text())
    video, audio, title = probe(path)
    if not audio: raise RuntimeError("no audio stream")
    y = decode(path).mean(axis=1)
    mono = librosa.resample(y, orig_sr=SR, target_sr=22050)
    _, beats = librosa.beat.beat_track(y=mono, sr=22050, units="time", trim=False)
    if len(beats) < 40: raise RuntimeError("too short or no steady beat")
    # least-squares beat grid (assumes a constant tempo)
    period, first = np.polyfit(np.arange(len(beats)), beats, 1)
    first %= period
    info = dict(path=str(path.resolve()), title=title, video=video, bpm=60 / period, first=float(first),
                dur=len(y) / SR, rms=float(np.sqrt(np.mean(y ** 2)) + 1e-9),
                digest=hashlib.sha1(y.tobytes()).hexdigest())
    f.write_text(json.dumps(info))
    return info

def plan(tracks, fps, bars):
    ref = float(np.median([t["bpm"] for t in tracks]))
    for t in tracks:
        r = min((ref / (t["bpm"] * m) for m in (0.5, 1, 2)), key=lambda x: abs(np.log(x)))
        t["matched"] = bool(abs(r - 1) <= 0.08)
        t["rate"] = float(r) if t["matched"] else 1.0
    tracks.sort(key=lambda t: (not t["matched"], t["bpm"] * t["rate"], t["rms"]))  # energy builds
    beat = 60 / ref * fps  # frames per beat
    for t in tracks:
        own = beat if t["matched"] else 60 / t["bpm"] * fps
        t["frames"] = round(int((t["dur"] - t["first"]) / t["rate"] * fps / own) * own)
    trans = []
    for a, b in zip(tracks, tracks[1:]):
        room = min(a["frames"], b["frames"]) // 3
        if a["matched"] and b["matched"]:
            n = bars * 4
            while n > 4 and n * beat > room: n //= 2
            trans.append(min(round(n * beat), room))
        else:
            trans.append(min(2 * fps, room))  # tempos too far apart: quick blend
    return ref, trans

def audio_part(t, start, n, fps):
    """n output frames of track t, beginning at output frame `start`."""
    want = n * SR // fps
    x = decode(t["path"], t["first"] + start / fps * t["rate"], n / fps * t["rate"] + 0.5, t["rate"])[:want]
    x = np.pad(x, ((0, want - len(x)), (0, 0)))
    return x * min(0.14 / t["rms"], 4.0)

def mix(a, b):
    """Equal-power blend of the highs; bass swaps over at the midpoint."""
    sos = butter(4, 200, "lowpass", fs=SR, output="sos")
    la, lb = sosfiltfilt(sos, a, axis=0), sosfiltfilt(sos, b, axis=0)
    p = np.linspace(0, 1, len(a))[:, None]
    s = np.clip((p - 0.45) * 10, 0, 1)
    return (a - la) * np.cos(p * np.pi / 2) + (b - lb) * np.sin(p * np.pi / 2) + la * (1 - s) + lb * s

def vchain(i, t, n, o):
    w, h, fps = o.width, o.height, o.fps
    pre = "" if t["video"] else f"[{i}:a]showwaves=s={w}x{h}:mode=cline:colors=0x007BFF:r={fps},"
    src = pre if pre else f"[{i}:v:0]"
    return (f"{src}setpts=(PTS-STARTPTS)/{t['rate']:.6f},scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},tpad=stop_mode=clone:stop_duration={n/fps+1:.3f},"
            f"trim=end_frame={n},setpts=PTS-STARTPTS,settb=1/{fps},format=yuv420p[v{i}]")

def video_part(out, parts, n, o, effect, label, work):
    if out.exists(): return  # resume
    cmd, chains = ["ffmpeg", "-v", "error", "-y"], []
    for i, (t, start) in enumerate(parts):
        cmd += ["-ss", f"{t['first'] + start / o.fps * t['rate']:.4f}", "-t", f"{n / o.fps * t['rate'] + 1:.4f}", "-i", t["path"]]
        chains.append(vchain(i, t, n, o))
    last = "[v0]"
    if len(parts) == 2:
        chains.append(f"[v0][v1]xfade=transition={effect}:duration={n/o.fps:.4f}:offset=0[x]")
        last = "[x]"
    text = work / (out.stem + ".txt")
    text.write_text((f"{o.dj}  |  " if o.dj else "") + label)
    chains.append(f"{last}drawtext=textfile={text.name}:expansion=none:fontcolor=white:fontsize={o.height//24}:"
                  f"box=1:boxcolor=black@0.6:boxborderw=10:x=30:y=h-th-30,tpad=stop_mode=clone:stop_duration=1[out]")
    tmp = out.with_suffix(".part.mp4")
    cmd += ["-filter_complex", ";".join(chains), "-map", "[out]", "-frames:v", str(n), "-an",
            "-c:v", "libx264", "-preset", o.preset, "-crf", "21", str(tmp)]
    run(cmd, cwd=work)
    tmp.rename(out)

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folder"); ap.add_argument("-o", "--output", default="automix.mp4")
    ap.add_argument("--height", type=int, default=720, choices=[480, 720, 1080, 2160])
    ap.add_argument("--fps", type=int, default=30, choices=[30, 60])
    ap.add_argument("--bars", type=int, default=8)
    ap.add_argument("--preset", default="veryfast")
    ap.add_argument("--dj", default="DJ Uncle Cee")
    ap.add_argument("--tag", default="D J Uncle Cee, the joker in the hood!", help="words for the computer voice tag")
    ap.add_argument("--drop", help="your recorded voice tag (replaces the computer voice)")
    o = ap.parse_args(argv)
    o.width = o.height * 16 // 9
    o.width += o.width % 2
    t0 = time.time()
    out = Path(o.output).resolve()
    work = out.parent / f".{out.stem}_work"
    work.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in Path(o.folder).rglob("*") if p.suffix.lower() in EXT and p.resolve() != out
                   and not any(x.startswith(".") for x in p.relative_to(o.folder).parts))
    tracks, seen = [], set()
    for k, p in enumerate(files):
        say(1 + 24 * k / len(files), f"Analysing {p.name}", t0)
        try:
            t = analyse(p, work)
        except Exception as e:
            print(f"SKIPPED {p.name}: {str(e).strip()[-200:]}", flush=True); continue
        if t["digest"] in seen: print(f"SKIPPED duplicate {p.name}", flush=True); continue
        seen.add(t["digest"]); tracks.append(t)
    if not tracks: sys.exit("No usable tracks found.")
    ref, trans = plan(tracks, o.fps, o.bars)
    print(f"Mix tempo {ref:.1f} BPM: " + " -> ".join(f"{t['title']} ({t['bpm']:.0f})" for t in tracks), flush=True)
    voice = dj_fx.voice_tag(o.tag, o.drop)
    if voice is None: print("NOTE no voice tag: install espeak-ng or choose a recording", flush=True)
    horns = [dj_fx.airhorn(), dj_fx.impact(), dj_fx.siren(), dj_fx.impact()]
    effects = ["fade", "smoothleft", "hblur", "fadewhite", "zoomin", "circleopen", "pixelize", "radial",
               "squeezeh", "wiperight", "dissolve", "diagtl"]
    segs = []  # (parts, frames, effect, label)
    for i, t in enumerate(tracks):
        head = trans[i - 1] if i else 0
        tail = trans[i] if i < len(trans) else 0
        segs.append(([(t, head)], t["frames"] - head - tail, None, t["title"]))
        if tail:
            nxt = tracks[i + 1]
            segs.append(([(t, t["frames"] - tail), (nxt, 0)], tail, effects[i % len(effects)], nxt["title"]))
    pcm, videos = work / "audio.wav", []
    with wave.open(str(pcm), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        for k, (parts, n, fx, label) in enumerate(segs):
            say(25 + 70 * k / len(segs), f"Rendering part {k+1}/{len(segs)}: {label}", t0)
            audio = [audio_part(t, s, n, o.fps) for t, s in parts]
            j = k // 2  # parts alternate: body of track j, then transition j
            beat = round(SR * 60 / ref)
            move = dj_fx.MOVES[j % len(dj_fx.MOVES)]
            if fx is None:
                x = audio[0]
                if j < len(trans):  # this body leads into a transition
                    own = round(SR * 60 / (tracks[j]["bpm"] * tracks[j]["rate"]))
                    if move == "loop": x = dj_fx.loop_roll(x, own)
                    if move == "scratch": x = dj_fx.scratch(x, own)
                    if move == "riser":
                        r = dj_fx.riser(own)[-len(x):]; x[-len(r):] += r
                if voice is not None and j % 3 == 0: dj_fx.say_over(x, voice, min(SR, len(x) // 4))
            else:
                if move == "echo": audio[0] = dj_fx.echo_out(audio[0], beat)
                x = mix(*audio)
                h = horns[j % len(horns)][:len(x)]; x[:len(h)] += h * 0.7  # hit on the first beat of the blend
            peak = np.abs(x)
            x = np.where(peak > 0.9, np.sign(x) * (0.9 + 0.1 * np.tanh((peak - 0.9) * 10)), x)  # soft limiter
            w.writeframes((x * 32767).astype("<i2").tobytes())
            sig = json.dumps([[(t["digest"], s, t["rate"]) for t, s in parts], n, fx, label, o.height, o.fps, o.preset, o.dj])
            v = work / (hashlib.sha1(sig.encode()).hexdigest() + ".mp4")
            video_part(v, parts, n, o, fx, label, work)
            videos.append(v)
    say(96, "Joining and exporting", t0)
    (work / "list.txt").write_text("".join(f"file '{v.name}'\n" for v in videos))
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(work / "list.txt"), "-i", str(pcm),
         "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(out)])
    say(100, f"Done: {out}", t0)

if __name__ == "__main__":
    main()
