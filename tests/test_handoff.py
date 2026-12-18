import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

import handoff as h


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("média & more")

    def ffmpeg(name, *args):
        (d / name).parent.mkdir(exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", *args, str(d / name)], check=True)
    ffmpeg("őr shot.mp4", "-f", "lavfi", "-i", "testsrc=s=640x360:r=50:d=4", "-f", "lavfi", "-i", "sine=d=4", "-pix_fmt", "yuv420p")
    ffmpeg("b/őr shot.mp4", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30000/1001:d=4", "-pix_fmt", "yuv420p")
    ffmpeg("title.mov", "-f", "lavfi", "-i", "color=red@0.5:s=1080x1920:r=25:d=2,format=yuva444p10le", "-c:v", "prores_ks", "-profile:v", "4444")
    ffmpeg("music.wav", "-f", "lavfi", "-i", "sine=d=10")
    return d


def cut(**changes):
    return {"name": "Test <1>", "fps": 25, "width": 1080, "height": 1920, "video": [
        [{"file": "őr shot.mp4", "from": 1, "length": 2, "speed": 1.2, "zoom": [1, 1.1], "note": "a & b"},
         {"file": "b/őr shot.mp4", "from": 0.5, "length": 1.6, "dissolve": 0.4},
         {"file": "őr shot.mp4", "from": 0, "length": 1}],
        [{"file": "title.mov", "at": 1, "length": 2}]],
        "audio": [[{"file": "music.wav", "from": 3, "length": 4.5}]],
        "markers": [{"at": 1, "name": "here"}], **changes}


def make(media, data, name="cut"):
    (media / f"{name}.json").write_text(json.dumps(data))
    h.make(media / f"{name}.json", media / f"{name}.xml")
    return (media / f"{name}.xml").read_text()


@pytest.mark.parametrize("fps,base,ntsc", [(25, "25", "FALSE"), ("29.97", "30", "TRUE"), ("24000/1001", "24", "TRUE"), (23.976, "24", "TRUE"), (60, "60", "FALSE")])
def test_make_passes_the_check(media, fps, base, ntsc):
    text = make(media, cut(fps=fps))
    assert h.check(text) == []
    rate = ET.fromstring(text.encode()).find("sequence/rate")
    assert (rate.findtext("timebase"), rate.findtext("ntsc")) == (base, ntsc)


def test_contents(media):
    seq = ET.fromstring(make(media, cut()).encode()).find("sequence")
    assert seq.findtext("duration") == "115"
    clips = seq.findall("media/video/track")[0].findall("clipitem")
    assert [(c.findtext("start"), c.findtext("end")) for c in clips] == [("0", "-1"), ("-1", "90"), ("90", "115")]
    assert clips[2].find("file").get("id") == clips[0].find("file").get("id") and not len(clips[2].find("file"))
    assert clips[0].findtext("in") == "21"                                  # 1 s at 120 % = frame 20.8
    scale = clips[0].findall("filter")[1].find("effect/parameter")
    assert scale.findtext("value") == "533.33" and len(scale.findall("keyframe")) == 2


def test_sideways_phone_video(media):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", media / "b/őr shot.mp4", "-c", "copy", media / "phone.mp4"], check=True)
    video = h.probe(str(media / "phone.mp4"))["video"]
    assert (video["w"], video["h"]) == (360, 640)


@pytest.mark.parametrize("change,message", [
    ({"video": [[{"file": "nope.mp4", "length": 1}]]}, "no such file"),
    ({"video": [[{"file": "őr shot.mp4", "from": 3, "length": 2}]]}, "too short"),
    ({"video": [[{"file": "music.wav", "length": 1}]]}, "has no video"),
    ({"video": [[{"file": "title.mov", "length": 1, "dissolve": 1}]]}, "clip right before"),
    ({"video": [[{"file": "title.mov", "length": 1}, {"file": "title.mov", "length": 1, "dissolve": 0.4}]]}, "more frames before"),
    ({"video": [[{"file": "title.mov", "length": 1}, {"file": "title.mov", "length": 1, "at": 0.5}]]}, "overlaps"),
    ({"video": [[{"file": "title.mov"}]]}, "missing 'length'"),
    ({"video": [[{"file": "title.mov", "length": 1, "speed": 0}]]}, "zero|speed"),
    ({"fps": 27.5}, "fps"),
])
def test_mistakes_in_the_cut(media, change, message):
    with pytest.raises(h.Problem, match=message):
        make(media, cut(**change), "bad")
    assert not (media / "bad.xml").exists()


@pytest.mark.parametrize("old,new,message", [
    ("<out>76</out>", "<out>75</out>", "fills"),
    ("<sourcetrack>", "<x>", "not valid XML"),
    ("%20", " ", "percent-encoded"),
    ("music.wav</pathurl>", "gone.wav</pathurl>", "not here"),
    ("xmeml", "fcpxml", "not a Final Cut Pro 7"),
])
def test_check_finds(media, old, new, message):
    text = make(media, cut())
    assert old in text
    assert message in " ".join(h.check(text.replace(old, new)))


def test_check_finds_mixed_rates(media):
    text = make(media, cut())
    i = text.index("<clipitem")
    broken = text[:i] + text[i:].replace("<timebase>25</timebase>", "<timebase>30</timebase>", 1)
    assert "another frame rate" in " ".join(h.check(broken))


def test_package_still_works_after_moving(media, tmp_path):
    make(media, cut(), "My cut")
    h.pack(media / "My cut.xml", tmp_path / "pkg", [media / "b"], "call me")
    assert {p.name for p in (tmp_path / "pkg" / "Footage").iterdir()} == {"őr shot.mp4", "őr shot_2.mp4"}
    assert (tmp_path / "pkg" / "Graphics" / "title.mov").exists() and (tmp_path / "pkg" / "Audio" / "music.wav").exists()
    new = tmp_path / "új hely & co"
    shutil.move(tmp_path / "pkg", new)
    run = subprocess.run(["bash", new / "check_and_link.command"], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    text = (new / "My cut_LOCAL.xml").read_text()
    assert h.check(text) == []
    assert all(h.to_path(u).startswith(str(new)) for u in re.findall("<pathurl>(.*?)</pathurl>", text))
    (new / "Audio" / "music.wav").write_bytes(b"x")
    (new / "Graphics" / "title.mov").unlink()
    run = subprocess.run(["bash", new / "check_and_link.command"], capture_output=True, text=True)
    assert run.returncode == 1 and "damaged  Audio/music.wav" in run.stdout and "missing  Graphics/title.mov" in run.stdout


def test_pack_refuses_an_existing_folder(media, tmp_path):
    make(media, cut())
    with pytest.raises(h.Problem, match="exists already"):
        h.pack(media / "cut.xml", tmp_path)
