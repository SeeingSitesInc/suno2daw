"""Command line: ``song2daw run|analyze|ears|compare|instruments``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def finish_message(out: Path, report: dict) -> str:
    """What to open after `run`: the report above is JSON for scripts, this is for the person."""
    lines = [f"\nDone. Everything is in {out}:"]
    if report.get("session"):
        lines.append("  song.scraft          open it in WaveCraft or SoundCraft")
    if report.get("preview"):
        lines.append("  renders/preview.wav  listen to the rebuilt song")
    if report.get("daw_export"):
        lines.append("  daw-export/          MIDI and stems lined up at bar 1, for Ableton, Logic, FL Studio or any DAW")
    lines.append("  report.json          the details printed above")
    where = f'"{out}"' if " " in str(out) else out
    lines.append(f"To keep producing it with Claude Code: cd {where} && claude")
    return "\n".join(lines)


def _number(low: float, high: float):
    def parse(text: str) -> float:
        value = float(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"{text} is not between {low:g} and {high:g}")
        return value
    parse.__name__ = "number"  # argparse names it in "invalid number value"
    return parse


_bpm = _number(20, 400)
_strength = _number(0, 1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="song2daw", description=__doc__)
    ap.add_argument("--version", action="version", version=f"song2daw {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="song (or stems) -> MIDI -> SoundCraft session + Claude Code project")
    r.add_argument("song", nargs="?", type=Path, help="the mixed song (wav/mp3/flac); optional with --stems")
    r.add_argument("-o", "--out", type=Path, required=True, help="output project folder")
    r.add_argument("--stems", type=Path, help="folder of stems to use instead of separating the song")
    r.add_argument("--bpm", type=_bpm, help="tempo override (when detection picks half or double time)")
    r.add_argument("--steady", action="store_true",
                   help="keep one tempo throughout, even if the band speeds up and slows down")
    r.add_argument("--snap-key", action="store_true", help="move out-of-key notes to the nearest scale tone")
    r.add_argument("--quantize", type=_strength, default=1.0, metavar="0..1", help="quantize strength (default 1)")
    r.add_argument("--parts", help="comma list of parts to transcribe: drums,bass,piano,guitar,other,vocals")
    r.add_argument("--no-vocal-audio", action="store_true", help="mute the vocal stem too")
    r.add_argument("--soundcraft", help="path to soundcraft-cli (default: found on PATH)")
    r.add_argument("--no-render", action="store_true", help="write the steps without building the session")
    r.add_argument("--model", default="htdemucs_6s", help="Demucs model (default htdemucs_6s)")
    r.add_argument("--stem-gate", type=float, default=-30.0, metavar="DB",
                   help="skip stems quieter than this relative to the mix (default -30)")
    r.add_argument("--keep-bleed", action="store_true", help="don't remove notes that bleed between stems")
    r.add_argument("--no-level-match", action="store_true",
                   help="keep each part's default volume instead of matching its stem's loudness")
    r.add_argument("--instruments", choices=("auto", "library", "synth"), default="auto",
                   help="sampled instruments from the library (auto: when the DAW can load them) or synths")
    r.add_argument("--instrument", action="append", default=[], metavar="PART=ID",
                   help="instrument for a part, e.g. bass=swagbass (see `song2daw instruments list`)")

    a = sub.add_parser("analyze", help="tempo, downbeat and key of a song")
    a.add_argument("song", type=Path)
    a.add_argument("--drums", type=Path, help="drum stem, for a steadier beat grid")
    a.add_argument("--bpm", type=_bpm)
    a.add_argument("--steady", action="store_true", help="one tempo throughout, even if the beats wander")

    e = sub.add_parser("ears", help="loudness, tonal balance and width of a render (JSON)")
    e.add_argument("audio", type=Path)

    c = sub.add_parser("compare", help="compare a render with a reference: what to change")
    c.add_argument("render", type=Path)
    c.add_argument("reference", type=Path)
    c.add_argument("--json", action="store_true")

    i = sub.add_parser("inspect", help="session summary: tracks, clip ids, instruments, inserts (JSON)")
    i.add_argument("session", type=Path)
    i.add_argument("--full", action="store_true", help="SoundCraft's complete session JSON")

    n = sub.add_parser("notes", help="every note of one track's MIDI clips (JSON, 480 ticks per beat)")
    n.add_argument("session", type=Path)
    n.add_argument("track")

    ed = sub.add_parser("edit", help="run SoundCraft commands on a session and save it (backed up first)")
    ed.add_argument("session", type=Path)
    ed.add_argument("commands", nargs="+", metavar="'id={json}'",
                    help="e.g. 'mix.volume={\"tracks\":[\"Bass\"],\"db\":-4}'")
    ed.add_argument("--bounce", type=Path, help="render the result to this file")

    u = sub.add_parser("undo", help="restore the session as it was before the last edit")
    u.add_argument("session", type=Path)

    b = sub.add_parser("bundle", help="pack a session and its audio into one .scraftz (for SoundCraft in the browser)")
    b.add_argument("session", type=Path)
    b.add_argument("-o", "--out", type=Path, help="output file (default: next to the session, .scraftz)")

    ins = sub.add_parser("instruments", help="the sampled-instrument library: list, get, add, remove")
    isub = ins.add_subparsers(dest="icmd", required=True)
    il = isub.add_parser("list", help="every instrument in the catalog and what is installed")
    il.add_argument("--json", action="store_true")
    ig = isub.add_parser("get", help="download and render instruments into the library")
    ig.add_argument("ids", nargs="*", help="instrument ids (see list)")
    ig.add_argument("--defaults", action="store_true", help="the full version of each part's default")
    ig.add_argument("--part", help="every instrument that suits a part (drums, bass, piano, guitar, other, vocals)")
    ig.add_argument("--all", action="store_true", help="the whole catalog (several GB of downloads)")
    ia = isub.add_parser("add", help="render an SFZ instrument you already have into the library")
    ia.add_argument("sfz", type=Path)
    ia.add_argument("--id", help="name to use with --instrument (default: from the file name)")
    ir = isub.add_parser("remove", help="delete an instrument from the library")
    ir.add_argument("ids", nargs="+")
    isub.add_parser("path", help="where the library is")
    ist = isub.add_parser("starter", help="render the starter set into a folder (used by the installers)")
    ist.add_argument("dest", type=Path)

    sub.add_parser("commands", help="every SoundCraft command id with its parameters")
    sub.add_parser("doctor", help="check the installation")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "run":
            from .pipeline import Options, run
            opt = Options(
                out=args.out, mix=args.song, stems=args.stems, bpm=args.bpm, steady=args.steady, snap_to_key=args.snap_key,
                quantize_strength=args.quantize,
                parts={p.strip().lower() for p in args.parts.split(",") if p.strip()} if args.parts else None,
                keep_vocal_audio=not args.no_vocal_audio, soundcraft_cli=args.soundcraft,
                render=not args.no_render, demucs_model=args.model,
                stem_gate_db=args.stem_gate, remove_bleed=not args.keep_bleed,
                instruments=args.instruments, instrument_for=_pairs(args.instrument),
                match_levels=not args.no_level_match,
                log=lambda m: print(m, file=sys.stderr),
            )
            report = run(opt)
            print(json.dumps(report, indent=2))
            print(finish_message(args.out, report), file=sys.stderr)
        elif args.cmd == "analyze":
            from .analyze import analyze
            res = analyze(args.song, drums=args.drums, bpm=args.bpm, steady=args.steady)
            print(json.dumps(res.__dict__, indent=2))
        elif args.cmd == "ears":
            from .ears import analyse
            print(json.dumps(analyse(args.audio).as_dict(), indent=2))
        elif args.cmd == "compare":
            from .ears import compare
            res = compare(args.render, args.reference)
            if args.json:
                print(json.dumps(res, indent=2))
            else:
                print(f"render {res['render']['lufs']} LUFS vs reference {res['reference']['lufs']} LUFS")
                print("band balance vs reference (dB): " +
                      ", ".join(f"{k} {v:+.1f}" for k, v in res["band_diff_db"].items()))
                for n in res["notes"]:
                    print(f"- {n}")
        elif args.cmd == "inspect":
            from .session import inspect
            print(json.dumps(inspect(args.session, full=args.full), indent=2))
        elif args.cmd == "notes":
            from .session import notes
            print(json.dumps(notes(args.session, args.track), indent=2))
        elif args.cmd == "edit":
            from .session import edit
            print(json.dumps(edit(args.session, args.commands, bounce=args.bounce), indent=2))
        elif args.cmd == "undo":
            from .session import undo
            print(f"restored {args.session} from {undo(args.session).name}")
        elif args.cmd == "bundle":
            from .session import bundle
            print(json.dumps(bundle(args.session, args.out), indent=2))
        elif args.cmd == "instruments":
            return instruments_cmd(args)
        elif args.cmd == "commands":
            import subprocess
            from .session import find_cli
            subprocess.run([find_cli(), "commands"], check=True)
        elif args.cmd == "doctor":
            return doctor()
    except (RuntimeError, ValueError, OSError, KeyError) as err:
        # str() of a KeyError is the message in quotes.
        print(f"song2daw: {err.args[0] if isinstance(err, KeyError) and err.args else err}", file=sys.stderr)
        return 1
    return 0


def _pairs(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items:
        part, sep, id_ = it.partition("=")
        if not sep or not part or not id_:
            raise SystemExit(f"song2daw: --instrument wants PART=ID, got {it!r}")
        out[part.strip()] = id_.strip()
    return out


def instruments_cmd(args) -> int:
    from . import instruments as lib
    log = lambda m: print(m, file=sys.stderr)  # noqa: E731
    if args.icmd == "list":
        rows = lib.describe()
        if args.json:
            print(json.dumps(rows, indent=2))
            return 0
        for r in rows:
            mark = {"full": "[full]   ", "starter": "[starter]", "added": "[added]  "}.get(r["installed"], "         ")
            default = f"  default for {', '.join(r['default_for'])}" if r["default_for"] else ""
            print(f"{mark} {r['id']:<24} {r['name']:<34} {r['license']:<14} {','.join(r['parts'])}{default}")
            if r["path"]:
                print(f"           {r['path']}")
        print(f"\nlibrary: {lib.library_dir()}  (get more with `song2daw instruments get ID`)", file=sys.stderr)
    elif args.icmd == "get":
        ids = list(args.ids)
        if args.defaults:
            ids += list(lib.DEFAULTS.values())
        if args.part:
            ids += [e.id for e in lib.CATALOG if args.part in e.roles]
        if args.all:
            ids += [e.id for e in lib.CATALOG]
        ids = list(dict.fromkeys(ids))
        if not ids:
            raise ValueError("name instruments to get, or --defaults, --part PART or --all")
        failed = []
        for id_ in ids:
            try:
                lib.get(id_, log=log)
            except (RuntimeError, KeyError, OSError) as e:
                failed.append(id_)
                log(f"  failed: {e}")
        if failed:
            raise RuntimeError("could not get " + ", ".join(failed))
    elif args.icmd == "add":
        info = lib.add(args.sfz, args.id, log=log)
        print(json.dumps(info, indent=2))
    elif args.icmd == "remove":
        for id_ in args.ids:
            print(("removed " if lib.remove(id_) else "not in the library: ") + id_)
    elif args.icmd == "path":
        print(lib.library_dir())
    elif args.icmd == "starter":
        lib.build_starter(args.dest, log=log)
    return 0


def doctor() -> int:
    """Report what is installed, so a person or an agent can see what is missing."""
    import importlib.util
    import platform
    import subprocess
    ok = True

    def line(good: bool, what: str, fix: str = "") -> None:
        nonlocal ok
        ok &= good
        print(f"[{'ok' if good else 'MISSING'}] {what}" + ("" if good or not fix else f"  ->  {fix}"))

    print(f"song2daw {__version__}, Python {platform.python_version()} on {platform.system()} {platform.machine()}")
    line(sys.version_info[:2] in ((3, 10), (3, 11)), "Python 3.10 or 3.11", "Basic Pitch needs 3.10/3.11")
    line(importlib.util.find_spec("basic_pitch") is not None, "Basic Pitch (pitched transcription)",
         "pip install 'song2daw[transcribe]'")
    line(importlib.util.find_spec("demucs") is not None, "Demucs (stem separation)",
         "pip install 'song2daw[separate]', or always pass --stems")
    from .session import find_cli
    try:
        cli = find_cli()
        ver = subprocess.run([cli, "--version"], capture_output=True, text=True).stdout.strip()
        line(True, f"SoundCraft CLI: {cli} ({ver})")
    except RuntimeError as e:
        line(False, "SoundCraft CLI", str(e))
    from . import instruments as lib
    have = lib.installed()
    defaults = [i for i in lib.DEFAULTS.values() if i in have]
    full = len(defaults) == len(lib.DEFAULTS)
    print(f"[{'ok' if full else 'note'}] sampled instruments: {len(defaults)} of {len(lib.DEFAULTS)} part defaults "
          f"installed, {len(have)} in all" + ("" if full else
          "  ->  song2daw instruments get --defaults (until then those parts use synths)"))
    import os
    models = lib.env("MODELS")
    if models:
        # Hugging Face stores weights as hash-named blobs: count real files over 10 MB.
        weights = [f for f in Path(models).rglob("*")
                   if f.is_file() and not f.is_symlink() and f.stat().st_size > 10_000_000]
        line(bool(weights), f"Demucs weights bundled in {models} ({len(weights)} files)",
             "they download on first use (Hugging Face or dl.fbaipublicfiles.com)")
    print("ready" if ok else "not ready: fix the MISSING lines above")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
