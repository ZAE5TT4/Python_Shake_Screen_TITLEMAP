# music_visualizer.py

`music_visualizer.py` is a Python script that can:

1. render a music-reactive video from a single image;
2. analyze an audio track;
3. generate Doom TITLEMAP camera shake as a ZScript file;
4. optionally export directly into a Doom mod directory and update related mod files.

---

## Overview

The script has two main purposes:

### 1. Video preview generation
It creates an `.mp4` file where a single image reacts to the music by shaking and optionally zooming.

### 2. Doom ZScript generation
It analyzes the audio and converts the motion into precomputed camera offsets for a Doom `StaticEventHandler`, intended for a TITLEMAP or another target map.

It can also automatically integrate the generated ZScript into a mod folder.

---

## Main outputs

Depending on the arguments you use, the script can generate:

- a preview video (`.mp4`);
- a ZScript file (`.zs`);
- updated `zscript.txt`;
- updated `mapinfo.txt`;
- an audio analysis cache file (`.beats.json`).

---

## Requirements

### Python
Recommended version:

- Python 3.10 or newer

### Python packages

Required:

```bash
pip install pillow
```

Optional but recommended for better audio spectrum analysis:

```bash
pip install numpy
```

### External tools

#### ffmpeg (required)
The script requires `ffmpeg` for:

- decoding audio;
- rendering video;
- muxing audio into the final `.mp4`.

Check that `ffmpeg` is available in `PATH`:

```bash
ffmpeg -version
```

#### ffplay (optional)
Used only for automatic preview playback after rendering.

Check:

```bash
ffplay -version
```

---

## Default file detection

If you do not provide explicit paths, the script tries to locate default files in the current working directory.

### Default image candidates
The first existing file from this list is used:

- `TM_BACK.png`
- `background.png`
- `image.png`

### Default audio candidates
The first existing file from this list is used:

- `TitleMapPB.ogg`
- `music.ogg`
- `music.mp3`
- `music.wav`

### Default video output
If `--output` is not specified, the default video output file is:

- `music_visualizer_output.mp4`

---

## Important behavior

### ZScript is not created automatically
A `.zs` file is generated **only** when at least one of these arguments is used:

- `--export-zscript-file`
- `--export-mod-dir`

If you run the script without one of those arguments, it may render a video, but it will **not** generate ZScript.

### Image file is still required in the current implementation
Even when you use `--skip-video`, the script still checks that the image file exists.  
So for now, keep a valid image file available even for ZScript-only export.

---

## How the script works

### Video rendering pipeline

1. The script loads the audio file.
2. It analyzes the signal intensity frame by frame.
3. It calculates shake motion based on transient peaks and sustained energy.
4. It loads the image and fits it into the target resolution.
5. It generates every frame with:
   - horizontal offset;
   - vertical offset;
   - optional zoom.
6. It streams raw frames into `ffmpeg`.
7. `ffmpeg` encodes the final `.mp4` and adds the original audio.

### Doom ZScript export pipeline

1. The script decodes the audio with `ffmpeg`.
2. It optionally analyzes bass, mid, and high frequency bands.
3. It builds a motion profile from the audio.
4. It converts the motion into camera offsets at Doom tic rate.
5. It generates a ZScript class derived from `StaticEventHandler`.
6. That class applies camera offsets on every tick for the target map.

---

## Where input files come from

### Image source
The image is taken from:

```bash
--image
```

Example:

```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg
```

If `--image` is not specified, the script searches for:

- `TM_BACK.png`
- `background.png`
- `image.png`

### Audio source
The audio is taken from:

```bash
--audio
```

Example:

```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg
```

If `--audio` is not specified, the script searches for:

- `TitleMapPB.ogg`
- `music.ogg`
- `music.mp3`
- `music.wav`

---

## Where output files are created

### Video output
The `.mp4` file is written to:

```bash
--output
```

Example:

```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4
```

If `--output` is not provided, it defaults to:

```text
music_visualizer_output.mp4
```

### ZScript output
There are two export modes.

#### Mode 1: export to an explicit file
Use:

```bash
--export-zscript-file <path>
```

Example:

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file C:\Work\titlemap_music_shake.zs
```

This creates:

```text
C:\Work\titlemap_music_shake.zs
```

#### Mode 2: export directly into a mod directory
Use:

```bash
--export-mod-dir <mod_folder>
```

Example:

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod
```

This creates:

```text
C:\MyMod\zscript\titlemap_music_shake.zs
```

and also updates:

```text
C:\MyMod\zscript.txt
C:\MyMod\mapinfo.txt
```

---

## How camera shake strength is controlled

This is one of the most important parts of the script.

### For video preview
The visual shake strength is controlled by:

```bash
--shake-strength
```

Default value:

```text
16.0
```

Example:

```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --shake-strength 24
```

Higher values mean stronger image movement in the preview video.

---

### For Doom ZScript export
The exported Doom camera motion is influenced by **two arguments**:

#### 1. `--shake-strength`
This affects the base motion intensity extracted from the audio.

Example:

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --shake-strength 20
```

#### 2. `--doom-offset-scale`
This scales the generated shake offsets specifically for Doom camera movement.

Default value:

```text
2.50
```

Example:

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --doom-offset-scale 3.5
```

### Practical difference between the two

- `--shake-strength` changes the overall amount of motion generated from the audio.
- `--doom-offset-scale` changes how large that motion becomes inside Doom camera offsets.

### Recommended tuning approach

Start with defaults:

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod
```

Then adjust one step at a time:

#### Stronger Doom shake
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --shake-strength 20 --doom-offset-scale 3.0
```

#### Even stronger Doom shake
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --shake-strength 24 --doom-offset-scale 4.0
```

#### Softer Doom shake
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --shake-strength 10 --doom-offset-scale 1.8
```

---

## Command-line arguments

## Basic inputs

### `--image`
Path to the source image.

Example:

```bash
--image TM_BACK.png
```

### `--audio`
Path to the source audio file.

Example:

```bash
--audio TitleMapPB.ogg
```

### `--output`
Path to the output video file.

Example:

```bash
--output preview.mp4
```

---

## Video settings

### `--fps`
Video frames per second.

Default:

```text
60
```

Example:

```bash
--fps 60
```

### `--width`
Video width.

Default:

```text
1280
```

Example:

```bash
--width 1920
```

### `--height`
Video height.

Default:

```text
720
```

Example:

```bash
--height 1080
```

### `--shake-strength`
Maximum shake strength in pixels for preview rendering and also part of the Doom motion generation process.

Default:

```text
16.0
```

Example:

```bash
--shake-strength 18
```

### `--max-zoom`
Maximum image zoom on hits.

Default:

```text
0.0
```

Example:

```bash
--max-zoom 0.08
```

### `--max-seconds`
Limit preview length in seconds.

Example:

```bash
--max-seconds 15
```

### `--play`
Automatically play the generated video after rendering.

Enabled by default.

### `--no-play`
Disable automatic playback.

Example:

```bash
--no-play
```

### `--skip-video`
Do not render any video.  
Use this when you only want ZScript export.

Example:

```bash
--skip-video
```

---

## ZScript and Doom export settings

### `--export-zscript-file`
Export generated ZScript to an explicit file path.

Example:

```bash
--export-zscript-file C:\Work\titlemap_music_shake.zs
```

### `--export-mod-dir`
Export directly into a Doom mod directory.

Example:

```bash
--export-mod-dir C:\MyMod
```

### `--titlemap-name`
Name of the target map where the handler should be active.

Default:

```text
TITLEMAP
```

Example:

```bash
--titlemap-name TITLEMAP
```

or:

```bash
--titlemap-name MAP01
```

### `--doom-tic-rate`
Target tic rate for Doom export.

Default:

```text
35
```

Example:

```bash
--doom-tic-rate 35
```

### `--doom-offset-scale`
Scale factor converting computed shake into Doom camera offsets.

Default:

```text
2.50
```

Example:

```bash
--doom-offset-scale 3.0
```

### `--zscript-class-name`
Name of the generated ZScript class.

Default:

```text
PBTitleMapShakeHandler
```

Example:

```bash
--zscript-class-name CustomTitleShakeHandler
```

---

## Full usage patterns

## 1. Render only video preview

Use this when you only want an `.mp4` preview and do not need ZScript.

### Minimal version using default file names
```bash
python music_visualizer.py
```

### Explicit image and audio
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg
```

### Explicit video output
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4
```

### Higher resolution preview
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --width 1920 --height 1080
```

### Preview with stronger shake
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --shake-strength 24
```

### Preview with shake and zoom
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --shake-strength 20 --max-zoom 0.06
```

### Preview without autoplay
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --no-play
```

### Short preview for testing
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --max-seconds 10 --no-play
```

---

## 2. Export only a ZScript file

Use this when you want only the `.zs` file and no video rendering.

### Export to current folder
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs
```

### Export to a custom absolute path
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file C:\Work\titlemap_music_shake.zs
```

### Export with stronger shake
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --shake-strength 22
```

### Export with stronger Doom offset scale
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --doom-offset-scale 3.5
```

### Export with both stronger shake and larger Doom offsets
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --shake-strength 22 --doom-offset-scale 3.5
```

### Export for a different target map
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --titlemap-name MAP01
```

### Export with a custom handler class name
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --zscript-class-name MyTitleShakeHandler
```

### Export with custom map name and class name
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --titlemap-name TITLEMAP --zscript-class-name MyTitleShakeHandler
```

---

## 3. Export directly into a Doom mod folder

Use this when you want the script to create the `.zs` file and update mod integration files automatically.

### Basic mod export
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod
```

### Mod export with stronger shake
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --shake-strength 20
```

### Mod export with larger Doom offsets
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --doom-offset-scale 3.0
```

### Mod export with both stronger shake and larger offsets
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --shake-strength 20 --doom-offset-scale 3.0
```

### Mod export for another map name
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --titlemap-name MAP01
```

### Mod export with custom handler class
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --zscript-class-name CustomTitleShakeHandler
```

### Full custom mod export example
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --titlemap-name TITLEMAP --zscript-class-name CustomTitleShakeHandler --shake-strength 22 --doom-offset-scale 3.5
```

---

## 4. Generate both video preview and ZScript

Use this when you want preview video and Doom export in the same run.

### Video + explicit `.zs` output
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --export-zscript-file titlemap_music_shake.zs
```

### Video + mod export
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --export-mod-dir C:\MyMod
```

### Video + mod export + stronger shake
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --export-mod-dir C:\MyMod --shake-strength 20 --doom-offset-scale 3.0
```

### Full example with nearly all major options
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --fps 60 --width 1280 --height 720 --shake-strength 20 --max-zoom 0.05 --export-mod-dir C:\MyMod --titlemap-name TITLEMAP --doom-tic-rate 35 --doom-offset-scale 3.0 --zscript-class-name PBTitleMapShakeHandler --no-play
```

---

## What happens in the mod directory export

When `--export-mod-dir` is used, the script performs the following actions.

### 1. Creates the ZScript folder if needed
It ensures this folder exists:

```text
<mod_dir>\zscript
```

### 2. Creates the generated ZScript file
It writes:

```text
<mod_dir>\zscript\titlemap_music_shake.zs
```

### 3. Updates `zscript.txt`
It ensures:

```txt
version "4.10"
#include "zscript/titlemap_music_shake.zs"
```

are present.

### 4. Updates `mapinfo.txt`
It ensures the target map contains a `music` entry:

```txt
music = "music/<audio_file_name>"
```

Example:

```txt
music = "music/TitleMapPB.ogg"
```

It also ensures `GameInfo` contains the generated event handler:

```txt
AddEventHandlers = "PBTitleMapShakeHandler"
```

or your custom class name if you changed it with `--zscript-class-name`.

---

## Important note about music path in MAPINFO

When exporting into a mod folder, the script writes the music reference as:

```txt
music = "music/<audio_file_name>"
```

Example:

```txt
music = "music/TitleMapPB.ogg"
```

This is **not** the full Windows file system path.  
It is the logical mod resource path expected by Doom.

That means you must make sure your audio file is actually available inside the mod in the correct location or packaging layout.

---

## Generated cache file

To avoid re-analyzing the same audio repeatedly, the script may create a cache file next to the audio file:

```text
<audio_file>.beats.json
```

Example:

```text
TitleMapPB.ogg.beats.json
```

The cache is reused only if all of these still match:

- audio file size;
- audio modification time;
- cache version;
- FPS;
- sample rate.

---

## Example workflow

## Workflow A: preview first, then export to mod

### Step 1: generate a short preview
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --max-seconds 10 --no-play
```

### Step 2: adjust shake strength if needed
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --max-seconds 10 --shake-strength 22 --max-zoom 0.05 --no-play
```

### Step 3: export to the mod directory
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --shake-strength 22 --doom-offset-scale 3.0
```

---

## Workflow B: direct Doom export only

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod
```

Then inspect:

```text
C:\MyMod\zscript\titlemap_music_shake.zs
C:\MyMod\zscript.txt
C:\MyMod\mapinfo.txt
```

---

## Workflow C: explicit ZScript file export only

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file C:\Work\titlemap_music_shake.zs
```

---

## Common errors

### `Image file was not found. Use --image.`
Cause:

- `--image` was not provided;
- no default image file was found.

Fix:

```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg
```

### `Audio file was not found. Use --audio.`
Cause:

- `--audio` was not provided;
- no default audio file was found.

Fix:

```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg
```

### `ffmpeg was not found in PATH.`
Cause:

- `ffmpeg` is not installed;
- or not added to `PATH`.

Fix:

Install `ffmpeg` and verify:

```bash
ffmpeg -version
```

### `Nothing to do. Remove --skip-video or add an export target.`
Cause:

You used:

```bash
--skip-video
```

but did not provide:

- `--export-zscript-file`
- or `--export-mod-dir`

So the script had no actual output task to perform.

### `Could not decode audio with ffmpeg`
Cause:

- invalid or damaged audio file;
- unsupported format;
- incorrect path.

### `Audio decode returned no PCM data.`
Cause:

- ffmpeg opened the file but failed to extract usable PCM audio.

### `No frames were produced for rendering.`
Cause:

- the audio analysis step did not produce valid intensity frames.

---

## Quick command reference

### Render only video
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4
```

### Render video with stronger shake
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --shake-strength 22
```

### Render video with shake and zoom
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --shake-strength 20 --max-zoom 0.05
```

### Export only `.zs`
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs
```

### Export `.zs` with stronger Doom shake
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs --shake-strength 22 --doom-offset-scale 3.5
```

### Export directly into mod folder
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod
```

### Export into mod folder with stronger Doom shake
```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --shake-strength 22 --doom-offset-scale 3.5
```

### Generate both video and mod export
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --export-mod-dir C:\MyMod
```

### Full example
```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4 --fps 60 --width 1280 --height 720 --shake-strength 20 --max-zoom 0.05 --export-mod-dir C:\MyMod --titlemap-name TITLEMAP --doom-tic-rate 35 --doom-offset-scale 3.0 --zscript-class-name PBTitleMapShakeHandler --no-play
```

---

## Summary

### Want only a video?
Use:

```bash
python music_visualizer.py --image TM_BACK.png --audio TitleMapPB.ogg --output preview.mp4
```

### Want only a Doom ZScript file?
Use:

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-zscript-file titlemap_music_shake.zs
```

### Want direct Doom mod integration?
Use:

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod
```

### Want stronger exported Doom camera shake?
Increase one or both of these:

```bash
--shake-strength
--doom-offset-scale
```

Example:

```bash
python music_visualizer.py --skip-video --image TM_BACK.png --audio TitleMapPB.ogg --export-mod-dir C:\MyMod --shake-strength 22 --doom-offset-scale 3.5
```

---
