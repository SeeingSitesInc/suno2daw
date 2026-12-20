"""Make raw transcriptions playable: put them on the song's grid and remove the typical transcription
errors.

Steps, in order (``clean_part``):
1. retime: seconds -> beats on the session grid (bar 1 = the song's first downbeat, after a lead-in)
2. drop notes outside the part's range and very quiet ones (bleed from other stems)
3. remove overtones: a quieter note an octave / octave+fifth / two octaves above a held note
4. merge fragments: one sustained note that the transcriber split into several
5. quantize starts (and ends) to the part's grid
6. monophonic parts keep one note at a time (lowest for bass, highest for a lead)
7. optional key snap: out-of-key notes move to the nearest scale tone
8. drop notes that became shorter than the part's minimum; merge exact duplicates
"""

from __future__ import annotations

from .analyze import NOTE_NAMES, Analysis
from .notes import BeatNote, Note
from .roles import Role

_MAJOR_STEPS = (0, 2, 4, 5, 7, 9, 11)
_MINOR_STEPS = (0, 2, 3, 5, 7, 8, 10)


def retime(notes: list[Note], analysis: Analysis, lead_in_beats: float) -> list[BeatNote]:
    spb = analysis.seconds_per_beat
    out = []
    for n in notes:
        s = (n.start - analysis.first_downbeat) / spb + lead_in_beats
        e = (n.end - analysis.first_downbeat) / spb + lead_in_beats
        if e <= 0:
            continue
        out.append(BeatNote(max(0.0, s), e, n.pitch, n.velocity))
    return out


def filter_range(notes: list[BeatNote], lo: int, hi: int, min_velocity: int = 0) -> list[BeatNote]:
    return [n for n in notes if lo <= n.pitch <= hi and n.velocity >= min_velocity]


def _overlap(a: BeatNote, b: BeatNote) -> float:
    return max(0.0, min(a.end, b.end) - max(a.start, b.start))


def remove_overtones(notes: list[BeatNote], ratio: float = 0.85) -> list[BeatNote]:
    """Drop a note sitting 12, 19 or 24 semitones above a louder note it mostly overlaps (``ratio``: how
    much quieter it must be; ``float("inf")`` drops it whatever its level, right for a bass line)."""
    drop = set()
    for i, hi in enumerate(notes):
        for lo in notes:
            if lo is hi or hi.pitch - lo.pitch not in (12, 19, 24):
                continue
            if hi.velocity <= lo.velocity * ratio and _overlap(hi, lo) >= 0.6 * hi.duration:
                drop.add(i)
                break
    return [n for i, n in enumerate(notes) if i not in drop]


def merge_fragments(notes: list[BeatNote], max_gap: float = 0.08, quieter: float = 0.7) -> list[BeatNote]:
    """Join consecutive notes of one pitch separated by a gap shorter than ``max_gap`` beats when the
    second is much quieter (below ``quieter`` x the first): a transcriber's split of one sustained note.
    A second note about as loud as the first is a real repeat (a re-struck chord) and stays."""
    by_pitch: dict[int, list[BeatNote]] = {}
    for n in sorted(notes, key=lambda n: n.start):
        by_pitch.setdefault(n.pitch, []).append(n)
    out = []
    for seq in by_pitch.values():
        cur = seq[0]
        for n in seq[1:]:
            if n.start - cur.end <= max_gap and n.velocity < cur.velocity * quieter:
                cur = cur.with_(end=max(cur.end, n.end))
            else:
                out.append(cur)
                cur = n
        out.append(cur)
    return sorted(out, key=lambda n: (n.start, n.pitch))


def quantize(notes: list[BeatNote], grid: float, strength: float = 1.0, ends: bool = True,
             fixed_length: float | None = None) -> list[BeatNote]:
    out = []
    for n in notes:
        qs = round(n.start / grid) * grid
        s = n.start + (qs - n.start) * strength
        if fixed_length is not None:
            e = s + fixed_length
        elif ends:
            qe = max(qs + grid, round(n.end / grid) * grid)
            e = n.end + (qe - n.end) * strength
            e = max(e, s + grid * 0.5)
        else:
            e = s + n.duration
        out.append(n.with_(start=max(0.0, s), end=e))
    return out


def monophonic(notes: list[BeatNote], keep_lowest: bool) -> list[BeatNote]:
    """One note at a time: among notes starting together keep the lowest (or highest); a note is cut
    where the next one starts."""
    groups: dict[float, list[BeatNote]] = {}
    for n in notes:
        groups.setdefault(round(n.start, 4), []).append(n)
    chosen = []
    for start in sorted(groups):
        g = groups[start]
        chosen.append(min(g, key=lambda n: n.pitch) if keep_lowest else max(g, key=lambda n: n.pitch))
    out = []
    for i, n in enumerate(chosen):
        nxt = chosen[i + 1].start if i + 1 < len(chosen) else None
        if nxt is not None and n.end > nxt:
            n = n.with_(end=nxt)
        if n.end > n.start:
            out.append(n)
    return out


def scale_pitch_classes(key: str) -> set[int]:
    tonic_name, mode = key.split()
    tonic = NOTE_NAMES.index(tonic_name)
    steps = _MAJOR_STEPS if mode == "major" else _MINOR_STEPS
    return {(tonic + s) % 12 for s in steps}


def key_snap(notes: list[BeatNote], key: str) -> list[BeatNote]:
    pcs = scale_pitch_classes(key)
    out = []
    for n in notes:
        if n.pitch % 12 in pcs:
            out.append(n)
            continue
        # Nearest scale tone; ties go down (a raised note is the likelier mistranscription).
        p = n.pitch - 1 if (n.pitch - 1) % 12 in pcs else n.pitch + 1
        out.append(n.with_(pitch=p))
    return out


def dedupe(notes: list[BeatNote]) -> list[BeatNote]:
    best: dict[tuple[float, int], BeatNote] = {}
    for n in notes:
        k = (round(n.start, 4), n.pitch)
        if k not in best or n.velocity > best[k].velocity or n.duration > best[k].duration:
            best[k] = n
    return sorted(best.values(), key=lambda n: (n.start, n.pitch))


def clean_part(notes: list[Note], role: Role, analysis: Analysis, lead_in_beats: float, *,
               snap_to_key: bool = False, strength: float = 1.0, min_velocity: int = 35) -> list[BeatNote]:
    bn = retime(notes, analysis, lead_in_beats)
    lo, hi = role.pitch_range
    if role.transcriber == "drums":
        bn = quantize(bn, role.grid, strength, fixed_length=role.grid / 2)
        return dedupe(bn)
    bn = filter_range(bn, lo, hi, min_velocity)
    bn = remove_overtones(bn, float("inf") if role.keep_lowest else 0.85)
    bn = merge_fragments(bn)
    bn = quantize(bn, role.grid, strength)
    if role.monophonic:
        bn = monophonic(bn, role.keep_lowest)
    if snap_to_key:
        bn = key_snap(bn, analysis.key)
    bn = [n for n in bn if n.duration >= role.min_beats - 1e-9]
    return dedupe(bn)
