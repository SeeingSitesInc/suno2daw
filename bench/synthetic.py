"""Synthetic benchmark: known MIDI -> rendered stems (SoundCraft) -> song2daw -> score against the truth.

    python bench/synthetic.py --soundcraft /path/to/soundcraft-cli --work /tmp/bench

Writes a 16-bar arrangement (drums, bass, keys, synth arp, lead "vocal" line) at 104 BPM, renders every
part to its own stem with SoundCraft's built-in instruments, starting OFFSET seconds in (so the first
downbeat is not at 0), runs the full song2daw pipeline on those stems and prints note-level precision,
recall and F1 for each part. A note counts as found when its pitch matches and its onset is within
TOL beats (an eighth of a beat by default) on the session grid.

This is an easy case (clean synthesized stems, no separation bleed). It measures the transcription and
cleanup stages, and catches regressions in tempo, downbeat and grid alignment.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if not __import__("os").environ.get("SONG2DAW_USE_INSTALLED"):  # benchmark an installed copy instead
    sys.path.insert(0, str(ROOT / "src"))

from song2daw.notes import DRUM_CHANNEL, PPQ, BeatNote, write_midi  # noqa: E402

BPM = 104.0
OFFSET = 0.73  # seconds of silence before the first downbeat
BARS = 16
PROG = [(57, "min"), (53, "maj"), (48, "maj"), (55, "maj")]  # Am F C G
TOL = 0.125


def chord(root: int, kind: str) -> list[int]:
    return [root, root + (3 if kind == "min" else 4), root + 7]


def song() -> dict[str, list[BeatNote]]:
    parts: dict[str, list[BeatNote]] = {k: [] for k in ("Drums", "Bass", "Keys", "Synth", "Vocal")}
    lead_phrase = [(0, 1.5, 0), (1.5, 0.5, 2), (2, 1, 4), (3, 1, 2), (4, 2, 0), (6, 1, -1), (7, 1, -3)]
    for b in range(BARS):
        o = b * 4.0
        root, kind = PROG[b % 4]
        tones = chord(root, kind)
        d = parts["Drums"]
        for beat in (0, 2):
            d.append(BeatNote(o + beat, o + beat + 0.25, 36, 112))
        if b % 2 == 1:
            d.append(BeatNote(o + 2.5, o + 2.75, 36, 96))
        for beat in (1, 3):
            d.append(BeatNote(o + beat, o + beat + 0.25, 38, 110))
        for e in range(8):
            pitch = 46 if (e == 7 and b % 4 == 3) else 42
            d.append(BeatNote(o + e / 2, o + e / 2 + 0.25, pitch, 80 if e % 2 == 0 else 64))
        bass_rhythm = [(0, 0.75), (1, 0.5), (1.5, 0.5), (2, 0.75), (3, 0.5), (3.5, 0.5)]
        for i, (s, l) in enumerate(bass_rhythm):
            p = root - 24 + (12 if i == 4 else 0)
            parts["Bass"].append(BeatNote(o + s, o + s + l, p, 104))
        for s in (0, 1.5, 2.5):
            for p in tones:
                parts["Keys"].append(BeatNote(o + s, o + s + (1.25 if s == 0 else 0.75), p, 88))
        for i in range(8):
            p = tones[i % 3] + 12
            parts["Synth"].append(BeatNote(o + i / 2, o + i / 2 + 0.45, p, 76))
        if b % 2 == 0 and b < BARS - 1:
            for s, l, step in lead_phrase:
                scale = [57, 59, 60, 62, 64, 65, 67, 69, 71, 72]  # A minor from A3
                idx = 4 + step + (b // 2) % 2
                parts["Vocal"].append(BeatNote(o + s, o + s + l * 0.9, scale[max(0, min(9, idx))] + 12, 100))
    return parts


INSTRUMENTS = {
    "Drums": ("drum_synth", {}),
    "Bass": ("subtractive_synth", {"cutoff": 900.0, "amp_sustain": 80.0, "amp_release": 40.0}),
    "Keys": ("subtractive_synth", {"cutoff": 3500.0, "amp_decay": 700.0, "amp_sustain": 50.0, "amp_release": 150.0}),
    "Synth": ("subtractive_synth", {"cutoff": 5000.0, "amp_decay": 300.0, "amp_sustain": 40.0, "amp_release": 100.0}),
    "Vocal": ("subtractive_synth", {"cutoff": 2500.0, "osc_mix": 0.0, "amp_attack": 15.0, "amp_release": 80.0}),
}


def render_stems(cli: str, work: Path, parts: dict[str, list[BeatNote]]) -> Path:
    truth = work / "truth"
    stems = work / "stems"
    stems.mkdir(parents=True, exist_ok=True)
    lines = [f'event.tempo {{"bpm":{BPM}}}']
    for name, notes in parts.items():
        ch = DRUM_CHANNEL if name == "Drums" else 0
        mid = write_midi(truth / f"{name}.mid", notes, BPM, name=name, channel=ch)
        plugin, params = INSTRUMENTS[name]
        lines.append(f"file.import_midi {json.dumps({'path': str(mid), 'at': {'seconds': OFFSET}})}")
        lines.append(f"mix.instrument {json.dumps({'track': name, 'plugin': plugin, 'params': params})}")
    end = OFFSET + (BARS * 4 + 2) * 60 / BPM
    lines.append("file.bounce_stems " + json.dumps({"dir": str(stems), "end": {"seconds": end}}))
    script = work / "render.steps"
    script.write_text("\n".join(lines) + "\n")
    proc = subprocess.run([cli, "script", str(script)], capture_output=True, text=True,
                          env={**__import__("os").environ, "SOUNDCRAFT_NO_PREFS": "1"})
    if proc.returncode:
        raise SystemExit(proc.stdout + proc.stderr)
    return stems


def f1(ref: list[BeatNote], est: list[BeatNote], shift: float) -> dict:
    used, hit = set(), 0
    for r in ref:
        for i, e in enumerate(est):
            if i not in used and e.pitch == r.pitch and abs(e.start - (r.start + shift)) <= TOL:
                used.add(i)
                hit += 1
                break
    p = hit / len(est) if est else 0.0
    rc = hit / len(ref) if ref else 0.0
    return {"ref": len(ref), "est": len(est), "precision": round(p, 3), "recall": round(rc, 3),
            "f1": round(2 * p * rc / (p + rc), 3) if p + rc else 0.0}


def read_beats(path: Path) -> list[BeatNote]:
    import mido
    mid = mido.MidiFile(path)
    out, on = [], {}
    for tr in mid.tracks:
        t = 0
        for m in tr:
            t += m.time
            if m.type == "note_on" and m.velocity:
                on[m.note] = (t, m.velocity)
            elif m.type in ("note_off", "note_on") and m.note in on:
                s, v = on.pop(m.note)
                out.append(BeatNote(s / mid.ticks_per_beat, t / mid.ticks_per_beat, m.note, v))
    return sorted(out, key=lambda n: (n.start, n.pitch))


# Where Demucs (htdemucs_6s) should put each part of the benchmark song, for --from-mix scoring.
EXPECTED_ROLE = {"Drums": "drums", "Bass": "bass", "Keys": "piano", "Synth": "other", "Vocal": "vocals"}


def mix_stems(stems: Path, dest: Path) -> Path:
    import numpy as np
    import soundfile as sf
    data, sr = [], None
    for f in sorted(stems.glob("*.wav")):
        x, sr = sf.read(str(f), always_2d=True)
        data.append(x)
    n = max(len(x) for x in data)
    mix = np.sum([np.pad(x, ((0, n - len(x)), (0, 0))) for x in data], axis=0)
    sf.write(str(dest), mix / max(1.0, float(np.abs(mix).max()) / 0.9), sr)
    return dest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--soundcraft", required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--from-mix", action="store_true",
                    help="mix the rendered stems into one file and run the full pipeline on it, Demucs included")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    parts = song()
    stems = render_stems(args.soundcraft, args.work, parts)

    from song2daw.pipeline import Options, run
    out = args.work / "project"
    log = lambda m: print(m, file=sys.stderr)  # noqa: E731
    if args.from_mix:
        mix = mix_stems(stems, args.work / "mix.wav")
        report = run(Options(out=out, mix=mix, soundcraft_cli=args.soundcraft, log=log))
    else:
        report = run(Options(out=out, stems=stems, soundcraft_cli=args.soundcraft, log=log))
    a = report["analysis"]
    results = {"mode": "from-mix" if args.from_mix else "stems",
               "tempo": {"truth": BPM, "detected": a["bpm"]},
               "first_downbeat": {"truth": OFFSET, "detected": a["first_downbeat"]},
               "key": a["key"], "parts": {}}
    shift = 4.0  # song2daw's one-bar lead-in
    by_role = {p["part"]: p for p in report["parts"] if p["midi"]}
    for name, truth in parts.items():
        if args.from_mix:
            p = by_role.get(EXPECTED_ROLE[name])
        else:
            p = next((q for q in report["parts"] if q["midi"] and Path(q["stem"]).stem.split(" - ")[-1] == name), None)
        if p is None:
            results["parts"][name] = {"missing": True}
            continue
        midi = Path(p["midi"])
        results["parts"][name] = {
            "track": p["track"],
            "raw": f1(truth, read_beats(out / "midi" / "raw" / midi.name), shift),
            "clean": f1(truth, read_beats(midi), shift),
        }
        if args.from_mix:
            # Demucs may route a synth part to another stem: also report the best-scoring track.
            best = max(by_role.values(), key=lambda q: f1(truth, read_beats(Path(q["midi"])), shift)["f1"])
            results["parts"][name]["best_track"] = {
                "track": best["track"], **f1(truth, read_beats(Path(best["midi"])), shift)}
    # Song level, pitched parts pooled: was every played note captured by some track (recall), and how
    # many transcribed notes are real notes of the song (precision)? Independent of which stem got what.
    truth_all = [n for k, v in parts.items() if k != "Drums" for n in v]
    est_all = [n for q in report["parts"] if q["midi"] and q["part"].split(":")[0] != "drums"
               for n in read_beats(Path(q["midi"]))]
    hit_t = sum(any(e.pitch == t.pitch and abs(e.start - (t.start + shift)) <= TOL for e in est_all) for t in truth_all)
    hit_e = sum(any(e.pitch == t.pitch and abs(e.start - (t.start + shift)) <= TOL for t in truth_all) for e in est_all)
    sp, sr_ = hit_e / max(1, len(est_all)), hit_t / max(1, len(truth_all))
    results["song_pitched"] = {"precision": round(sp, 3), "recall": round(sr_, 3),
                               "f1": round(2 * sp * sr_ / (sp + sr_), 3) if sp + sr_ else 0.0,
                               "ref": len(truth_all), "est": len(est_all)}
    results["skipped_stems"] = report.get("skipped_stems", {})
    if args.json:
        print(json.dumps(results, indent=2))
        return
    print(f"[{results['mode']}] tempo {a['bpm']} (truth {BPM}); first downbeat {a['first_downbeat']}s "
          f"(truth {OFFSET}); key {a['key']}")
    print(f"{'part':8} {'track':14} {'raw F1':>7} {'clean F1':>9} {'clean P':>8} {'clean R':>8}  notes ref/est")
    for name, r in results["parts"].items():
        if r.get("missing"):
            print(f"{name:8} (no transcribed track)")
            continue
        c = r["clean"]
        line = (f"{name:8} {r['track']:14} {r['raw']['f1']:7.2f} {c['f1']:9.2f} {c['precision']:8.2f} "
                f"{c['recall']:8.2f}  {c['ref']}/{c['est']}")
        if "best_track" in r and r["best_track"]["track"] != r["track"]:
            line += f"   (best: {r['best_track']['track']} F1 {r['best_track']['f1']:.2f})"
        print(line)
    sp = results["song_pitched"]
    print(f"song (pitched parts pooled): F1 {sp['f1']:.2f}  precision {sp['precision']:.2f}  "
          f"recall {sp['recall']:.2f}  notes {sp['ref']}/{sp['est']}")
    if results["skipped_stems"]:
        print("skipped stems (dB vs mix): " + ", ".join(f"{k} {v}" for k, v in results["skipped_stems"].items()))


if __name__ == "__main__":
    main()
