# ReelDetox

Checks Instagram reels about 3 seconds ahead on your own PC and tones down flashing, rapid cuts, zooming and shaking, split-screen filler, high-pitched sound, screeching, sudden loudness, and clicks and ticks.

Two parts work together:

- **Engine** (Python, your PC): decodes and analyses each reel, using the Nvidia GPU for video decoding.
- **Extension** (Chrome): copies reel data as it downloads, then applies filters while the reel plays.

Nothing is uploaded. The engine only listens on `127.0.0.1` and refuses connections from websites.

## Install on Windows (RTX 4070)

You do **not** need the CUDA Toolkit, FFmpeg, Node.js or Visual Studio.

### 1. Nvidia driver

Install the latest Game Ready or Studio driver from <https://www.nvidia.com/drivers> or the NVIDIA app, then restart. To confirm, open PowerShell and run:

```powershell
nvidia-smi
```

You should see `NVIDIA GeForce RTX 4070` and a driver version.

### 2. Python 3.12

In PowerShell:

```powershell
winget install -e --id Python.Python.3.12
```

Close PowerShell, open it again, and check:

```powershell
py -3.12 --version
```

### 3. Unpack ReelDetox

Right-click `reeldetox.zip`, choose **Extract All**, and extract to `C:\`. You should end up with `C:\reeldetox\setup.bat`. Keep the folder there, because Chrome loads the extension from it.

### 4. Run setup

Double-click `setup.bat`. It creates a private Python environment, downloads about 85 MB of libraries, and finishes with a check. If Windows warns about an unknown publisher, choose **More info**, then **Run anyway**.

The check should show `[OK]` for the Nvidia driver, GPU video decoding and the test reel. Run `check.bat` any time to repeat it.

### 5. Start the engine

Double-click `start.bat` and leave the window open while you use Instagram. Windows Firewall should not ask anything; if it does, you can choose **Cancel**, since nothing outside this PC needs access.

### 6. Load the extension

1. Open `chrome://extensions` in Chrome.
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose `C:\reeldetox\extension`.
4. Pin ReelDetox from the puzzle-piece menu.

### 7. Try it

1. Open <https://www.instagram.com/reels/> (reload the tab if it was already open).
2. Click once anywhere on the page. Chrome only allows sound filtering after a click.
3. Click the ReelDetox icon. It should say **Engine running** and describe the current reel.

### Optional: gameplay model on the GPU

Without it, ReelDetox picks the busier half of a split screen as the filler. With it, a small image model judges which half looks like gameplay or filler footage, and ignores split screens where neither does.

Double-click `setup-gpu-model.bat` (a download of several GB), then restart `start.bat`. The model weights download on first start and are then kept locally.

### Optional: start with Windows

Press `Win+R`, enter `shell:startup`, and put a shortcut to `start.bat` in that folder.

## Settings

Each effect has three choices in the popup: **Allow** (leave it), **Soften** or **Block**.

| Effect | Soften | Block |
|---|---|---|
| Flashing lights | Smooths brightness | Also darkens and mutes colour |
| Rapid scene cuts | Crossfades, softer colour | Longer fades, near grey |
| Zooming and shaking | Shrinks to 80% | Shrinks to 55% or less |
| Split-screen filler | Blurs and dims it | Covers it |
| High-pitched sound | Turns down high frequencies | Cuts them |
| Screeching | Turns down harsh frequencies | Mutes the moment |
| Sudden loud sounds | Lowers the spike | Nearly mutes it |
| Clicks and ticks | Lowers each click to the sound around it | Removes it |
| Three or more at once | Warning label | Covers the reel until you choose |

**Sensitivity** chooses one of three sets of detection numbers. **Review and tune** in the popup lets you change everything else.

If the engine is off, only basic brightness smoothing runs.

## Mark problems and get suggestions

1. On a reel, click **Mark** (or press `Alt+M`).
2. Say what is wrong: it should have been filtered, should not have been, or the filter was too weak or too strong. Set the time span and save.
3. ReelDetox replays the reel with different settings and suggests the smallest change that fixes your moment. It also tells you whether any earlier mark would go wrong.
4. Choose **Apply**, or leave it for later on the review page.

Also save a few reels as **filtered just right**. Suggestions are checked against those too.

If no setting can fix it, choose **Copy brief for Claude**. Paste it into a chat, or open a coding assistant in `C:\reeldetox` and point it at the same file in `data\briefs`. The brief lists what you marked, what was measured, which files matter and how to prove the fix works.

### Control how changes happen

Open **Review and tune** from the popup.

| Tab | What you control |
|---|---|
| Filter strength | How Soften acts: crossfade length, picture size, blur, decibels, fade-in time, early start |
| Detection | The numbers that decide what counts as a problem, per sensitivity level |
| Change rules | Ask first, apply if nothing breaks, or only show. Also the largest allowed change, locked effects, history and undo |

Marks, copies of marked reels and your changed numbers are stored in `C:\reeldetox\data`. They stay on this PC. Deleting a mark also deletes its reel copy unless another mark uses it.

To check every mark at once, for example after a code change:

```powershell
cd C:\reeldetox\engine
..\venv\Scripts\python -m reeldetox.review
```

## Update from version 0.1

1. Close the `start.bat` window.
2. Extract the new zip to `C:\` and choose **Replace the files**. You do not need to run `setup.bat` again.
3. Click the reload arrow on ReelDetox in `chrome://extensions`.
4. Open `start.bat` and reload Instagram.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Engine not running" | Open `start.bat`, then reload Instagram |
| `setup.bat` cannot find Python | Repeat step 2 and open a new window |
| GPU decoding shows `[!!]` | Update the Nvidia driver. ReelDetox uses the CPU until then |
| "This reel could not be read" | Click **Copy reel report** and send it for a fix |
| Sound is not filtered | Click once on the page |
| Reels pause at the start or end | Turn off **Hold each reel** or **Pause at the end** |
| You changed or updated the files | Click the reload arrow on `chrome://extensions`, restart `start.bat`, reload Instagram |

**Copy reel report** contains timings, detected effects, settings and the page path. It has no video, account name or messages.

## Limits

- This is not a medical device. It reduces flashing but cannot guarantee that a reel is safe for someone with photosensitive epilepsy.
- Thresholds are starting guesses, apart from the flash limit on Low, which follows WCAG 2.3.1.
- The click filter looks for short, sharp sounds. Sharp drum hits in music can be caught too, and slow or soft clock ticks can be missed.
- Filters stop while the tab is in the background.
- Instagram can change its site in ways that break this.

## For developers

```
engine/reeldetox/   fmp4 (chunks) -> decoder -> detectors/* -> pipeline -> server
                    review (marks, suggestions, briefs), tuning (your changes, history)
extension/          hook (reads chunks) -> content -> background -> engine
                    effects (decisions) -> renderer (picture), sound (audio), click-filter
                    marker (mark panel), review (review page), popup
tests/              synthetic reels, engine tests, Chrome tests
```

```powershell
venv\Scripts\python -m pip install pytest playwright
venv\Scripts\python -m playwright install chromium
venv\Scripts\python -m pytest tests
node --test tests/look.test.js
venv\Scripts\python tests\e2e_chrome.py
venv\Scripts\python tests\e2e_sound.py
```

Close `start.bat` before the Chrome tests, because they start their own engine.
