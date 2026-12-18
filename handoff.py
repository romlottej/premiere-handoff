#!/usr/bin/env python3
"""Hand a cut over to an editor in Premiere Pro.

    python3 handoff.py make cut.json cut.xml          write a Premiere project file (FCP7 XML) from a list of clips
    python3 handoff.py check cut.xml                  find what would make Premiere refuse it or lose media
    python3 handoff.py pack cut.xml FOLDER            copy the project and all its media into one folder for another computer
                       [--add FILE_OR_FOLDER ...]     put these in as well, for example a preview or an After Effects project
                       [--notes TEXT]                 a message at the end of the README in the package

Needs ffprobe (part of FFmpeg). The format of cut.json is in the README.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

LINK = Path(__file__).resolve().parent / "link"


class Problem(Exception):
    """Something the user has to fix."""


# ---------------------------------------------------------------- media and XML helpers

@lru_cache(maxsize=None)
def probe(path: str) -> dict:
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
                           capture_output=True, text=True, check=True)
    except FileNotFoundError:
        raise Problem("ffprobe not found, install FFmpeg")
    except subprocess.CalledProcessError as e:
        raise Problem(f"cannot read {path}: {e.stderr.strip()[-200:]}")
    info = json.loads(p.stdout)
    picture = next((s for s in info["streams"] if s["codec_type"] == "video"
                    and not s.get("disposition", {}).get("attached_pic")), None)
    sound = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if not picture and not sound or "duration" not in info["format"]:
        raise Problem(f"{path} is neither video nor sound (still images are not supported)")
    media = {"seconds": float(info["format"]["duration"]), "video": None, "audio": None}
    if picture:
        w, h = int(picture["width"]), int(picture["height"])
        turn = next((abs(int(d["rotation"])) for d in picture.get("side_data_list", []) if "rotation" in d), 0)
        if turn % 180 == 90:                    # phones store upright video lying on its side
            w, h = h, w
        media["video"] = {"w": w, "h": h, "fps": Fraction(picture["r_frame_rate"]),
                          "alpha": bool(re.match(r"(yuva|rgba|bgra|argb|abgr|gbrap|ya)", picture.get("pix_fmt", "")))}
    if sound:
        media["audio"] = {"rate": int(sound["sample_rate"]), "channels": int(sound["channels"])}
    return media


def to_url(path) -> str:
    return "file://localhost" + urllib.parse.quote(Path(path).absolute().as_posix(), safe="/")


def to_path(url: str) -> str:
    return urllib.parse.unquote(re.sub(r"^file://(localhost)?", "", url))


def add(parent, tag, text=None, **attributes):
    """add(x, "a/b", "text") makes <a><b>text</b></a> inside x and returns b."""
    for name in tag.split("/"):
        parent = ET.SubElement(parent, name)
    parent.attrib.update(attributes)
    if text is not None:
        parent.text = str(text)
    return parent


def add_rate(parent, fps: Fraction) -> None:
    """29.97 is written as 30 with ntsc TRUE."""
    rate = add(parent, "rate")
    add(rate, "timebase", round(fps))
    add(rate, "ntsc", "FALSE" if fps.denominator == 1 else "TRUE")


def add_timecode(parent, fps: Fraction) -> None:
    drop = fps.denominator != 1 and round(fps) in (30, 60)
    tc = add(parent, "timecode")
    add_rate(tc, fps)
    add(tc, "string", "00:00:00;00" if drop else "00:00:00:00")
    add(tc, "frame", 0)
    add(tc, "displayformat", "DF" if drop else "NDF")


def add_effect(clip, name, effect_id):
    effect = add(clip, "filter/effect")
    for tag, text in (("name", name), ("effectid", effect_id), ("effectcategory", "motion"),
                      ("effecttype", "motion"), ("mediatype", "video")):
        add(effect, tag, text)
    return effect


def add_parameter(effect, name, value, low=None, high=None, title=None):
    p = add(effect, "parameter", authoringApp="PremierePro")
    add(p, "parameterid", name)
    add(p, "name", title or name)
    if low is not None:
        add(p, "valuemin", low)
        add(p, "valuemax", high)
    add(p, "value", value)
    return p


# ---------------------------------------------------------------- make

class Builder:
    def __init__(self, cut: dict, base: Path):
        self.base, self.files, self.count = base, {}, 0
        self.name = str(cut.get("name", "Sequence"))
        self.fps = Fraction(str(cut.get("fps", "25")))
        if self.fps.denominator not in (1, 1001):
            near = Fraction(round(self.fps) * 1000, 1001)
            if abs(self.fps - near) > Fraction(1, 100):
                raise Problem(f"fps {cut['fps']}: use 24, 25, 30, 50, 60, or 23.976, 29.97, 59.94")
            self.fps = near
        self.w, self.h = int(cut["width"]), int(cut["height"])
        self.cut = cut

    def frames(self, seconds) -> int:
        return round(Fraction(str(seconds)) * self.fps)

    def add_file(self, clip, path: str) -> None:
        """The full description the first time, after that only a reference."""
        if path in self.files:
            add(clip, "file", id=self.files[path])
            return
        media = probe(path)
        self.files[path] = f"file-{len(self.files) + 1}"
        f = add(clip, "file", id=self.files[path])
        fps = media["video"]["fps"] if media["video"] else self.fps
        add(f, "name", Path(path).name)
        add(f, "pathurl", to_url(path))
        add_rate(f, fps)
        add(f, "duration", round(media["seconds"] * fps))
        add_timecode(f, fps)
        inside = add(f, "media")
        if media["video"]:
            s = add(inside, "video/samplecharacteristics")
            add_rate(s, fps)
            self.add_picture(s, media["video"]["w"], media["video"]["h"])
        if media["audio"]:
            a = add(inside, "audio")
            s = add(a, "samplecharacteristics")
            add(s, "depth", 16)
            add(s, "samplerate", media["audio"]["rate"])
            add(a, "channelcount", media["audio"]["channels"])

    @staticmethod
    def add_picture(parent, w, h) -> None:
        for tag, text in (("width", w), ("height", h), ("anamorphic", "FALSE"), ("pixelaspectratio", "square"),
                          ("fielddominance", "none")):
            add(parent, tag, text)

    def add_clip(self, track, kind, item, span, fade_in, fade_out) -> None:
        path = str((self.base / item["file"]).absolute())
        if not os.path.isfile(path):
            raise Problem(f"no such file: {path}")
        media, speed, length = probe(path), Fraction(str(item.get("speed", 1))), span[1] - span[0]
        if not media[kind]:
            raise Problem(f"{item['file']} has no {kind}")
        if speed <= 0:
            raise Problem(f"{item['file']}: speed must be above 0")
        # Final Cut counts in and out on the clip as it is AFTER the speed change. Premiere expects the same.
        total = round(media["seconds"] * float(self.fps) / float(speed))
        first = self.frames(Fraction(str(item.get("from", 0))) / speed) - fade_in
        if first < 0 and fade_in:
            raise Problem(f"{item['file']}: the dissolve needs {-first} more frames before \"from\"")
        if first + length == total + 1 and first:
            first -= 1                          # rounding
        if first < 0 or first + length > total:
            raise Problem(f"{item['file']} is too short: the cut needs frame {first} to {first + length}, it has {total}")
        self.count += 1
        c = add(track, "clipitem", id=f"clipitem-{self.count}")
        for tag, text in (("masterclipid", f"masterclip-{self.count}"), ("name", Path(path).name), ("enabled", "TRUE"), ("duration", total)):
            add(c, tag, text)
        add_rate(c, self.fps)
        for tag, text in (("start", -1 if fade_in else span[0]), ("end", -1 if fade_out else span[1]), ("in", first), ("out", first + length)):
            add(c, tag, text)
        if kind == "audio":
            source = add(c, "sourcetrack")
            add(source, "mediatype", "audio")
            add(source, "trackindex", 1)
        else:
            for tag, text in (("alphatype", "straight" if media["video"]["alpha"] else "none"), ("pixelaspectratio", "square"), ("anamorphic", "FALSE")):
                add(c, tag, text)
        self.add_file(c, path)
        if speed != 1:
            e = add_effect(c, "Time Remap", "timeremap")
            add_parameter(e, "variablespeed", 0, 0, 1)
            add_parameter(e, "speed", f"{float(speed) * 100:.2f}", -100000, 100000)
            add_parameter(e, "reverse", "FALSE")
            add_parameter(e, "frameblending", "FALSE")
        if kind == "video":
            zoom = item.get("zoom", 1)
            start, end = zoom if isinstance(zoom, list) else (zoom, zoom)
            fill = max(self.w / media["video"]["w"], self.h / media["video"]["h"]) * 100
            p = add_parameter(add_effect(c, "Basic Motion", "basic"), "scale", f"{fill * start:.2f}", 0, 1000, "Scale")
            if start != end:
                for frame, value in ((first, start), (first + length - 1, end)):
                    k = add(p, "keyframe")
                    add(k, "when", frame)
                    add(k, "value", f"{fill * value:.2f}")
        if item.get("note"):
            add(c, "comments/mastercomment1", item["note"])

    def add_track(self, parent, kind, items) -> int:
        track, at, spans = add(parent, "track"), 0, []
        for item in items:
            start = self.frames(item["at"]) if "at" in item else at
            at = start + self.frames(item["length"])
            if at <= start:
                raise Problem(f"{item['file']}: length must be above 0")
            spans.append((start, at, self.frames(item.get("dissolve", 0))))
        for i, (item, (start, end, fade)) in enumerate(zip(items, spans)):
            following = spans[i + 1][2] if i + 1 < len(spans) else 0
            if fade and (i == 0 or spans[i - 1][1] != start or kind == "audio"):
                raise Problem(f"{item['file']}: a dissolve needs a video clip right before it")
            before, after = fade // 2, following - following // 2       # the dissolve sits on the cut
            if fade:
                t = add(track, "transitionitem")
                add_rate(t, self.fps)
                for tag, text in (("start", start - before), ("end", start + fade - before), ("alignment", "center"), ("cutPointTicks", 0)):
                    add(t, tag, text)
                e = add(t, "effect")
                for tag, text in (("name", "Cross Dissolve"), ("effectid", "Cross Dissolve"), ("effectcategory", "Dissolve"), ("effecttype", "transition"),
                                  ("mediatype", "video"), ("wipecode", 0), ("wipeaccuracy", 100), ("startratio", 0), ("endratio", 1), ("reverse", "FALSE")):
                    add(e, tag, text)
            self.add_clip(track, kind, item, (start - before, end + after), before, after)
        add(track, "enabled", "TRUE")
        add(track, "locked", "FALSE")
        if kind == "audio":
            add(track, "outputchannelindex", 1)
        return max((s[1] for s in spans), default=0)

    def build(self) -> str:
        root = ET.Element("xmeml", version="4")
        seq = add(root, "sequence", id="sequence-1")
        add(seq, "uuid", uuid.uuid5(uuid.NAMESPACE_URL, self.name))
        duration = add(seq, "duration")
        add_rate(seq, self.fps)
        add(seq, "name", self.name)
        for m in self.cut.get("markers", []):
            marker = add(seq, "marker")
            for tag, text in (("name", m.get("name", "")), ("comment", m.get("comment", "")), ("in", self.frames(m["at"])), ("out", -1)):
                add(marker, tag, text)
        media = add(seq, "media")
        video = add(media, "video")
        s = add(video, "format/samplecharacteristics")
        add_rate(s, self.fps)
        self.add_picture(s, self.w, self.h)
        add(s, "colordepth", 24)
        ends = [self.add_track(video, "video", t) for t in self.cut["video"]]
        audio = add(media, "audio")
        add(audio, "numOutputChannels", 2)
        s = add(audio, "format/samplecharacteristics")
        add(s, "depth", 16)
        add(s, "samplerate", 48000)
        group = add(audio, "outputs/group")
        for tag, text in (("index", 1), ("numchannels", 2), ("downmix", 0), ("channel/index", 1), ("channel/index", 2)):
            add(group, tag, text)
        ends += [self.add_track(audio, "audio", t) for t in self.cut.get("audio", [])]
        add_timecode(seq, self.fps)
        duration.text = str(max(ends))
        return write(root)


def write(root) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="unicode") + "\n"


def make(source: Path, target: Path) -> None:
    try:
        cut = json.loads(source.read_text(encoding="utf-8"))
        text = Builder(cut, source.absolute().parent).build()
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, ZeroDivisionError) as e:
        raise Problem(f"{source}: {'missing ' + str(e) if isinstance(e, KeyError) else e}")
    problems = check(text)
    if problems:
        raise Problem("\n".join(problems))
    target.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- check

def number(element, tag, default=None):
    try:
        return int(element.findtext(tag))
    except (TypeError, ValueError):
        return default


def check_track(track, kind, duration, defined) -> list:
    out = []
    items = [x for x in track if x.tag in ("clipitem", "transitionitem")]
    previous_end = 0
    for i, c in enumerate(items):
        before, after = items[i - 1] if i else None, items[i + 1] if i + 1 < len(items) else None
        if c.tag == "transitionitem":
            if c.find("rate") is None or c.find("effect") is None:
                out.append("transition: rate or effect is missing")
            continue
        label = f"{c.get('id', 'clip')} ({c.findtext('name', 'no name')})"
        if c.find("sequence") is not None:
            continue                            # a nested sequence has no file of its own
        missing = [t for t in ("name", "duration", "rate", "start", "end", "in", "out", "file") if c.find(t) is None]
        if missing:
            out.append(f"{label}: {', '.join(missing)} missing")
            continue
        start, end, first, last, total = (number(c, t) for t in ("start", "end", "in", "out", "duration"))
        if None in (start, end, first, last, total):
            out.append(f"{label}: a time is not a whole number")
            continue
        fades = []
        for value, neighbour, tag in ((start, before, "start"), (end, after, "end")):
            if value == -1 and (neighbour is None or neighbour.tag != "transitionitem"):
                out.append(f"{label}: {tag} is -1 but there is no transition next to it")
                break
            fades.append(number(neighbour, tag, 0) if value == -1 else value)
        if len(fades) < 2:
            continue
        overlap = start != -1 and fades[0] < previous_end
        previous_end, (start, end) = fades[1], fades
        if overlap:
            out.append(f"{label}: overlaps the clip before it")
        if last - first != end - start:
            out.append(f"{label}: takes {last - first} frames from the file but fills {end - start} on the timeline")
        if not 0 <= first < last <= total:
            out.append(f"{label}: in {first} and out {last} do not fit into its {total} frames")
        if end > duration:
            out.append(f"{label}: ends after the sequence")
        if kind == "audio" and c.find("sourcetrack") is None:
            out.append(f"{label}: sourcetrack is missing, so Premiere does not know which channel to use")
        f = c.find("file")
        if f.get("id") in defined and not len(f):
            continue
        defined.add(f.get("id"))
        missing = [t for t in ("name", "pathurl", "rate", "duration", "media") if f.find(t) is None]
        if missing:
            out.append(f"{label}: its file has no {', '.join(missing)}")
            continue
        url = f.findtext("pathurl")
        if re.search(r"[^\x21-\x7e]", url):
            out.append(f"{label}: spaces or accents in the path must be percent-encoded: {url}")
        elif not re.match(r"file:", url):
            out.append(f"{label}: the path is not a file:// address: {url}")
        elif not os.path.isfile(to_path(url)):
            out.append(f"{label}: the media is not here: {to_path(url)}")
    return out


def check(text: str) -> list:
    """Everything that is wrong, as sentences."""
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        return [f"not valid XML: {e}"]
    sequences = [s for s in root.iter("sequence") if s.find("media") is not None]
    if root.tag != "xmeml" or not sequences:
        return ["not a Final Cut Pro 7 XML with a sequence in it"]
    out, defined = [], set()
    for seq in sequences:
        duration = number(seq, "duration")
        if duration is None:
            out.append(f"sequence {seq.findtext('name')}: duration is missing")
            continue
        own = {(r.findtext("timebase"), r.findtext("ntsc")) for r in seq.findall("rate")}
        for kind in ("video", "audio"):
            for track in seq.findall(f"media/{kind}/track"):
                rates = {(r.findtext("timebase"), r.findtext("ntsc")) for r in track.findall("clipitem/rate")}
                if rates - own:
                    out.append(f"{kind} track: clips have another frame rate than the sequence. "
                               "Only the file itself may keep its own rate")
                out += check_track(track, kind, duration, defined)
    return out


# ---------------------------------------------------------------- pack

def folder_for(path: str) -> str:
    video = probe(path)["video"]
    return "Audio" if not video else "Graphics" if video["alpha"] else "Footage"


def checksum(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pack(source: Path, target: Path, extras=(), notes="") -> int:
    """Returns the number of files in the package."""
    text, name = source.read_text(encoding="utf-8"), source.stem
    if not re.fullmatch(r"[\w .-]+", name):
        raise Problem(f"use only letters, numbers, spaces, dots and dashes in the name of {source.name}")
    if target.exists():
        raise Problem(f"{target} exists already")
    problems = check(text) + [f"not found: {e}" for e in extras if not e.exists()]
    if problems:
        raise Problem("\n".join(problems))
    root = ET.fromstring(text.encode("utf-8"))
    places, taken = {}, {"readme.txt", "manifest.sha256", "_link", "footage", "graphics", "audio", f"{name}.xml".lower(),
                         f"{name}_local.xml".lower(), "check_and_link.bat", "check_and_link.command"}
    for e in extras:
        if e.resolve().name.lower() in taken:
            raise Problem(f"the package has its own {e.name}, rename yours")
        taken.add(e.resolve().name.lower())
    target.mkdir(parents=True)
    for element in root.iter("pathurl"):
        path = to_path(element.text)
        if path not in places:
            folder, p, n = folder_for(path), Path(path), 2
            place = f"{folder}/{p.name}"
            while place.lower() in taken:       # two cameras, the same file name
                place, n = f"{folder}/{p.stem}_{n}{p.suffix}", n + 1
            taken.add(place.lower())
            (target / folder).mkdir(exist_ok=True)
            shutil.copy2(path, target / place)
            places[path] = place
        element.text = to_url(target / places[path])
    (target / f"{name}.xml").write_text(write(root), encoding="utf-8")
    for e in extras:
        (shutil.copytree if e.is_dir() else shutil.copy2)(e, target / e.resolve().name)

    (target / "_link").mkdir()
    for script in LINK.iterdir():
        place = target / ("_link" if script.suffix == ".ps1" else "") / script.name
        content = script.read_bytes().decode().replace("__NAME__", name).replace("__OLDROOT__", to_url(target) + "/")
        place.write_bytes(content.encode("utf-8-sig" if script.suffix == ".ps1" else "utf-8"))    # older PowerShell needs the mark
        if script.suffix == ".command":
            place.chmod(0o755)
    readme = [f"{name}: Premiere Pro package", "",
              "1. Copy this whole folder to your computer, anywhere.",
              "2. Windows: double-click CHECK_AND_LINK.bat. Mac: double-click check_and_link.command.",
              "   It checks that every file arrived in one piece, then writes the project with the paths of your computer.",
              f"3. Premiere: File > Import > {name}_LOCAL.xml", "",
              "If you move the folder later, do step 2 again.",
              f"If the script does not start: import {name}.xml, and when Premiere asks for the media, show it one file here.", "", "Files:"]
    readme += [f"  {place}" + (f"  (was {Path(path).name})" if Path(path).name != Path(place).name else "") for path, place in places.items()]
    readme += [f"  {e.resolve().name}" for e in extras] + (["", notes] if notes else [])
    (target / "README.txt").write_bytes(("\r\n".join(readme) + "\r\n").encode())
    files = sorted(p for p in target.rglob("*") if p.is_file())
    manifest = "".join(f"{checksum(p)}  {p.relative_to(target).as_posix()}\n" for p in files)
    (target / "MANIFEST.sha256").write_bytes(manifest.encode())
    return len(files)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("make"); p.add_argument("cut", type=Path); p.add_argument("xml", type=Path)
    p = sub.add_parser("check"); p.add_argument("xml", type=Path)
    p = sub.add_parser("pack"); p.add_argument("xml", type=Path); p.add_argument("folder", type=Path)
    p.add_argument("--add", nargs="+", type=Path, default=[]); p.add_argument("--notes", default="")
    a = ap.parse_args()
    try:
        if a.command == "make":
            make(a.cut, a.xml)
            print(f"{a.xml} is ready to import")
        elif a.command == "check":
            problems = check(a.xml.read_text(encoding="utf-8"))
            if problems:
                raise Problem("\n".join(problems))
            print("no problems found")
        else:
            print(f"{pack(a.xml, a.folder, a.add, a.notes)} files in {a.folder}")
    except (Problem, OSError, UnicodeDecodeError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
