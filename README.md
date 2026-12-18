# premiere-handoff

For anyone who builds a rough cut with a script or an AI and wants to give it to an editor as a real Premiere Pro project, with every cut, title and sound still editable.

It does three things:

| | |
|---|---|
| `make` | writes a project file from a simple list of clips |
| `check` | finds what would make Premiere refuse the file or lose media |
| `pack` | puts the project and all its media into one folder that works on any computer |

You can use them separately. `check` and `pack` also work on Final Cut Pro 7 XML files from other programs.

You need Python 3.11 or newer and FFmpeg. Nothing else to install.

## Try it

    example/make_media.sh
    python3 handoff.py make example/cut.json example/example.xml
    python3 handoff.py check example/example.xml
    python3 handoff.py pack example/example.xml example/package

Then in Premiere: File > Import > the XML.

## The list of clips

    {
      "name": "Example", "fps": 25, "width": 1080, "height": 1920,
      "video": [
        [
          {"file": "camera.mp4", "from": 0, "length": 2, "zoom": [1, 1.1], "note": "slow push in"},
          {"file": "camera.mp4", "from": 3, "length": 2, "dissolve": 0.4, "speed": 1.2}
        ],
        [
          {"file": "title.mov", "at": 1, "length": 2}
        ]
      ],
      "audio": [
        [{"file": "music.wav", "from": 1.5, "length": 4}]
      ],
      "markers": [{"at": 2, "name": "beat"}]
    }

Every inner list is one track, the lowest first. All times are seconds, and paths are relative to the JSON file.

| | |
|---|---|
| `from` | where to start in the file |
| `length` | how long it is on the timeline |
| `at` | where it sits on the timeline. Without it, right after the clip before |
| `speed` | 1.2 is 120 % |
| `zoom` | 1 fills the frame. Two numbers make a slow zoom with keyframes |
| `dissolve` | cross dissolve with the clip before, in seconds. Both clips need spare footage for it |
| `note` | shows up as a comment on the clip |

Use 29.97, 23.976 or 59.94 for `fps` if that is what your camera records.

**Titles and graphics:** this format cannot carry live text. Render them as ProRes 4444 with transparency and put them on a track above.

**Camera sound:** to use it, put the video file into an audio track as well.

## The package

Media is sorted into `Footage`, `Graphics` and `Audio`. The editor copies the folder anywhere and double-clicks one file (`CHECK_AND_LINK.bat` on Windows, `check_and_link.command` on a Mac). It checks that nothing was lost or damaged on the way and writes a project with the right paths, so Premiere does not ask where the files are.

Files are copied, never moved, so a package needs as much space as your footage.

## What `check` looks for

These are the things that went wrong in real projects before this tool existed: mixed frame rates, spaces and accents in paths, missing durations, clips that take more frames than they fill, overlaps, audio without a source track, media that is not there.

It cannot promise that Premiere accepts a file. It knows the mistakes it was taught.

## Not supported

Still images, speed ramps, effects, color grades, and more than one sound channel layout. Tracks are stereo.

## Tested

The project format has been used for real hand-offs to Premiere Pro on Windows. This version was rewritten from that tool for publishing: its files pass all checks here, but **this version has not been opened in Premiere yet**. The Mac script ran on Linux only. If something does not import, please open an issue.

Tests: `pip install pytest`, then `pytest`.

Idea and testing: Bence Gregus. The code was written with Claude Code. MIT licence.
