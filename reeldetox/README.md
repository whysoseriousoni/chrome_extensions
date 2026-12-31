# ReelDetox

Checks Instagram reels about 3 seconds ahead on your own PC and tones down flashing, rapid cuts, zooming and shaking, split-screen filler, high-pitched sound, screeching and sudden loudness.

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
| Zooming and shaking | Shrinks to 80% | Shrinks to 55% |
| Split-screen filler | Blurs and dims it | Covers it |
| High-pitched sound | Turns down high frequencies | Cuts them |
| Screeching | Turns down harsh frequencies | Mutes the moment |
| Sudden loud sounds | Lowers the spike | Nearly mutes it |
| Three or more at once | Warning label | Covers the reel until you choose |

**Sensitivity** chooses one of three threshold sets in `engine\config.toml`. Edit the numbers there and restart the engine to fine-tune.

If the engine is off, only basic brightness smoothing runs.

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
- Filters stop while the tab is in the background.
- Instagram can change its site in ways that break this.

## For developers

```
engine/reeldetox/   fmp4 (chunks) -> decoder -> detectors/* -> pipeline -> server
extension/          hook (reads chunks) -> content -> background -> engine
                    effects (decisions) -> renderer (picture), sound (audio)
tests/              synthetic reels, engine tests, Chrome tests
```

```powershell
venv\Scripts\python -m pip install pytest playwright
venv\Scripts\python -m playwright install chromium
venv\Scripts\python -m pytest tests
venv\Scripts\python tests\e2e_chrome.py
venv\Scripts\python tests\e2e_sound.py
```

Close `start.bat` before the Chrome tests, because they start their own engine.
