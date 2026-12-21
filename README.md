# J.A.R.V.I.S. — Black JARVIS 1.0

> A voice-first AI assistant for Windows, powered by the **Gemini Live API**.
> Talk to it (or type), and it talks back in real time while actually *doing*
> things on your PC — opening apps, controlling the browser, managing files,
> writing code, looking at your screen, and running multi-step tasks in the
> background.

Built around a dark, frameless operator-console UI with a sound-reacting orb,
a live transcript, and a long-term memory that learns facts about you over time.

## Watch it

[![J.A.R.V.I.S launch film](brag-output-2026-12-21-095556/brag.jpg)](brag-output-2026-12-21-095556/brag.mp4)

*20-second launch film — click the poster to play.*

---

## Table of Contents

- [Watch It](#watch-it)

- [Features](#features)
- [How It Works](#how-it-works)
- [Requirements](#requirements)
- [Quick Start](#quick-start)
- [First Run & API Key](#first-run--api-key)
- [Usage](#usage)
- [Tools Reference](#tools-reference)
- [Memory](#memory)
- [Project Structure](#project-structure)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)
- [Privacy & Safety](#privacy--safety)
- [Development](#development)

---

## Features

**Real-time voice conversation**
- Streams your microphone to Gemini Live (`gemini-2.5-flash-native-audio`) and
  plays the reply back as audio — no push-to-talk, no wake word needed
- Voice: **Charon**, in the same language you spoke
- Automatic reconnection if the live session drops
- You can also type commands in the command bar; they're forwarded into the
  same live session

**Operator-console UI** (`ui.py`, PySide6)
- Frameless graphite window with a single cyan accent; drag to move, size grip
  to resize, double-click the title bar to maximise
- Central orb that reacts to *your* mic level and to JARVIS speaking
  (radial bars, pulsing core, expanding rings)
- Status strip (initialising / listening / speaking / online), session clock,
  live mic meter, and a scrolling transcript (last 250 messages)

**17 tools the model can call** — see the [Tools Reference](#tools-reference).
Everything runs locally on your machine; Gemini only decides *which* tool to
call and speaks the result.

**Long-term memory** (`memory/`)
- Periodically extracts personal facts (name, city, job, hobbies, …) from what
  you say — in any language — and stores them in `memory/long_term.json`
- Memory is injected into the system prompt, so JARVIS remembers you across
  restarts

**Background agent** (`agent/`)
- Complex, multi-step goals ("research X and save it to a file") are queued
  with priorities, planned, executed step-by-step, and reported back by voice
  while you keep talking

**Vision**
- Ask "what's on my screen?" or "look at the camera" — JARVIS screenshots your
  display or grabs a webcam frame, analyses it with Gemini, and answers

---

## How It Works

```
                         ┌─────────────────────────────────────────────┐
  Mic (16 kHz PCM) ─────►│                                             │
                         │   main.py — JarvisLive                      │
  Typed command ────────►│   Gemini Live session (native audio)        │
                         │   model: gemini-2.5-flash-native-audio      │
  Audio reply (24 kHz) ◄─│   voice: Charon · always-on tool calling    │
                         └───────┬──────────────────┬──────────────────┘
                                 │ tool calls       │ voice updates
                    ┌────────────▼──────────┐       │
                    │ actions/ (17 tools)   │       ▼
                    │ browser, files, code, │   ui.py — PySide6 orb,
                    │ screen, YouTube, …    │   transcript, command bar
                    └────────────┬──────────┘
                                 │ complex goals
                    ┌────────────▼──────────┐
                    │ agent/ task queue →   │
                    │ planner → executor    │
                    └───────────────────────┘

  Memory: every few turns a cheap 2-stage check (gemini-2.5-flash-lite)
  extracts personal facts → memory/long_term.json → system prompt.
```

- **Session config** (`main.py`): system prompt from `core/prompt.txt` +
  current date/time + your memory; audio modality with input/output
  transcriptions (which feed the UI transcript); session resumption enabled;
  17 function declarations advertised to the model.
- **Concurrency**: mic capture, playback, receiving, and sending run as
  asyncio tasks; tool execution happens in a thread executor so the audio
  stream never stalls; the window runs on the Qt thread.
- **Screen vision** runs on its own thread/session so the main voice loop
  stays silent while the vision module speaks the answer.

---

## Requirements

| Requirement | Notes |
|---|---|
| **Windows 10/11** | The app is Windows-first (Task Scheduler reminders, `pycaw` volume, `win10toast`, `run.bat`). A few actions have partial macOS/Linux fallbacks, but this is the supported platform. |
| **Python 3.12** | **Required.** `main.py` refuses to start on 3.13+ because PyAudio ships no wheels for 3.13+ and the stdlib `audioop` module was removed. `setup.py`/`run.bat` locate a 3.12 interpreter for you (on Windows: the `py` launcher, i.e. `py -3.12` must work). |
| **Gemini API key** | From Google AI Studio. Entered once in the app's setup card (see below). |
| **Microphone + speakers/headphones** | For the live voice loop. Headphones recommended to avoid feedback. |
| **Internet connection** | Gemini Live sessions, web search, weather, YouTube, flights. |
| **Webcam** *(optional)* | Only for "look at the camera" vision requests. Camera index auto-detects on first use. |

---

## Quick Start

### Option A — one command (recommended)

```bat
run.bat
```

On first run, `run.bat` finds Python 3.12, creates `.venv`, installs
`requirements.txt`, and installs the Playwright Chromium browser. Subsequent
runs just launch the app.

### Option B — manual setup

```powershell
# 1. Create the Python 3.12 venv and install everything (incl. Playwright Chromium)
py -3.12 setup.py

# 2. Launch
run.bat
# …or directly:
.venv\Scripts\python.exe -u main.py
```

> ⚠️ Don't use your system `python` directly — if it's 3.13+, JARVIS exits
> immediately with an explanation. Always launch via `run.bat` or the `.venv`
> interpreter.

---

## First Run & API Key

1. Launch JARVIS. If no key is saved, an **"Initialisation required"** card
   appears asking for your Gemini API key.
2. Paste the key and click **Initialise systems** (or press Enter). The key is
   saved to `config/api_keys.json` and JARVIS boots and goes online.

To configure manually instead, create `config/api_keys.json`:

```json
{
    "gemini_api_key": "YOUR_KEY_HERE"
}
```

**Optional:** `screen_processor` stores a `"camera_index"` in the same file the
first time it auto-detects your webcam — leave it alone unless the wrong camera
is selected.

`config/api_keys.json` is git-ignored. **Never commit it.** See
[Privacy & Safety](#privacy--safety).

---

## Usage

Just talk — JARVIS is listening as soon as the status dot turns green
(**Online** / **Listening**). Or type in the command bar at the bottom and press
Enter / **Send**.

### Example requests

| You say | What happens |
|---|---|
| "Open Spotify" | `open_app` launches it |
| "What's the weather in Istanbul?" | Real-time weather report, spoken back |
| "Play lo-fi beats on YouTube" | Opens YouTube and plays a matching video |
| "Summarise this video" | Fetches the transcript, summarises it (optionally saves to Notepad) |
| "What's on my screen right now?" | Screenshots + vision analysis of your display |
| "Turn the volume to 40" / "Lock the PC" / "Take a screenshot" | System control via `computer_settings` |
| "Find the 10 largest files on my C drive" | `cmd_control` runs the command and reports results |
| "Organise my desktop by file type" | Files sorted into folders |
| "Remind me tomorrow at 9am to call the dentist" | Scheduled via Windows Task Scheduler |
| "Write a Python script that renames all PDFs in Downloads" | `code_helper` writes **and runs** it |
| "Build me a todo app with Flask" | `dev_agent` scaffolds a multi-file project, installs deps, runs it, fixes errors |
| "Research the best laptops under $1000 and save a comparison to a file" | `agent_task`: queued background agent plans and executes across tools |
| "Find flights from Istanbul to London next Friday" | `flight_finder` searches Google Flights |
| "Search for the cheapest wireless earbuds" | Browser automation + web search |
| "Message Ahmet on WhatsApp: running 10 minutes late" | Sends via WhatsApp |
| "My name is Deniz, I live in Ankara and I love jazz" | Saved to long-term memory |

JARVIS **replies in the language you spoke** (tool parameters are always
extracted in English).

### UI controls & shortcuts

| Control | Action |
|---|---|
| Type in the command bar + Enter | Send a text command into the live session |
| **Mic meter** button / `Ctrl+L` | Toggle the standalone local voice listener (SpeechRecognition-based, separate from the Gemini Live mic) |
| `Ctrl++` / `Ctrl+-` | Raise/lower that listener's sensitivity |
| **Clear** button / `Ctrl+K` | Clear the transcript |
| Drag title bar / bottom-right grip | Move / resize the frameless window |
| Double-click title bar | Maximise / restore |
| `–` / `□` / `✕` | Minimise / maximise / close |

---

## Tools Reference

All 17 tools are declared in `TOOL_DECLARATIONS` in `main.py` and dispatched in
`JarvisLive._execute_tool()` to a module in `actions/`.

| Tool | Module | Capabilities |
|---|---|---|
| `open_app` | `actions/open_app.py` | Launch any installed app / website |
| `web_search` | `actions/web_search.py` | Web search (Gemini search-grounded, DuckDuckGo fallback); side-by-side comparisons (price / specs / reviews) |
| `weather_report` | `actions/weather_report.py` | Current weather for a city |
| `send_message` | `actions/send_message.py` | Send WhatsApp / Instagram messages by visual UI automation |
| `reminder` | `actions/reminder.py` | Timed reminders via Windows Task Scheduler |
| `youtube_video` | `actions/youtube_video.py` | Play videos; summarise via transcript; video info; trending by region |
| `screen_process` | `actions/screen_processor.py` | Screenshot or webcam capture → Gemini vision answer |
| `computer_settings` | `actions/computer_settings.py` | Volume, brightness, dark mode, Wi-Fi, windows, screenshots, lock/restart/shutdown, scroll/zoom/tabs, repeated actions (e.g. "refresh 10 times") |
| `browser_control` | `actions/browser_control.py` | Playwright-driven browsing: navigate, search, click, type, fill forms, scrolling, `smart_click`/`smart_type` by element description |
| `file_controller` | `actions/file_controller.py` | List/create/read/write/move/copy/rename/delete files, find by name/extension, largest files, disk usage, organise desktop |
| `cmd_control` | `actions/cmd_control.py` | Natural-language → CMD command (with a safety filter), run visibly or silently |
| `desktop_control` | `actions/desktop.py` | Wallpaper (local/URL), desktop organise/clean/list/stats, arbitrary desktop tasks |
| `code_helper` | `actions/code_helper.py` | Write, edit, explain, run, and auto-build/debug single-file code |
| `dev_agent` | `actions/dev_agent.py` | Build complete multi-file projects: plan → write → install deps → open VS Code → run → fix errors |
| `agent_task` | `agent/` | Queue a complex multi-step goal (planner + executor) to run in the background with voice progress updates |
| `computer_control` | `actions/computer_control.py` | Direct GUI control: type, click/double/right-click, hotkeys, scroll, mouse move, screenshots, screen element finding, form filling (random or real user data) |
| `flight_finder` | `actions/flight_finder.py` | Search Google Flights by route/dates/passengers/cabin; optionally save results to Notepad |

**Routing rule of thumb** (also encoded in `core/prompt.txt`): simple one-shot
commands go straight to a single tool (e.g. `computer_settings`); only goals
needing 3+ steps across different tools go to `agent_task`.

---

## Memory

- **Storage:** `memory/long_term.json` (git-ignored), structured into
  `identity`, `preferences`, `relationships`, and `notes`, each entry capped
  at 300 characters.
- **Learning:** every 5th conversation turn, a lightweight two-stage check
  (`gemini-2.5-flash-lite`) asks "does this contain personal facts?" and only
  then extracts them — keeping API calls low. Works in any language.
- **Recall:** memory is formatted and prepended to the system prompt when a
  live session is built, so new facts take effect from the next
  connection/reconnect.
- **Reset:** delete `memory/long_term.json` (or edit it by hand) to forget
  everything.

---

## Project Structure

```
.
├── main.py            # Entry point: Gemini Live session, audio loops,
│                      # tool declarations & dispatch, memory updater
├── ui.py              # PySide6 operator console: orb, transcript, command bar
├── setup.py           # One-time setup: finds Python 3.12, builds .venv,
│                      # installs requirements + Playwright Chromium
├── run.bat            # Windows launcher (auto-creates .venv on first run)
├── requirements.txt   # Python dependencies (see below)
├── core/
│   └── prompt.txt     # JARVIS system prompt (personality & tool-routing rules)
├── config/
│   └── api_keys.json  # Gemini API key (+ camera_index) — git-ignored, local only
├── memory/
│   ├── memory_manager.py  # load/save/update long-term memory, prompt formatting
│   ├── config_manager.py  # read/write config/api_keys.json helpers
│   └── long_term.json     # Learned facts about you — git-ignored
├── agent/             # Background multi-step agent
│   ├── task_queue.py  # Priority queue (low/normal/high), worker thread
│   ├── planner.py     # Splits a goal into steps
│   ├── executor.py    # Runs steps against the action tools
│   └── error_handler.py
└── actions/           # One module per tool (see Tools Reference)
    ├── open_app.py  browser_control.py  computer_control.py
    ├── computer_settings.py  desktop.py  file_controller.py
    ├── cmd_control.py  code_helper.py  dev_agent.py
    ├── screen_processor.py  youtube_video.py  flight_finder.py
    ├── web_search.py  weather_report.py  reminder.py  send_message.py
    └── __init__.py
```

---

## Configuration

| File / constant | What it controls |
|---|---|
| `config/api_keys.json` | `gemini_api_key` (required); `camera_index` (optional, auto-set) |
| `core/prompt.txt` | JARVIS personality, brevity rules, language behaviour, tool-routing rules. Edit freely — JARVIS reloads it each time a session connects. |
| `main.py` → `LIVE_MODEL` | Live model, default `models/gemini-2.5-flash-native-audio-preview-12-2025` |
| `main.py` → `SpeechConfig` | Voice (`Charon`) |
| `main.py` → audio constants | `SEND_SAMPLE_RATE` 16000, `RECEIVE_SAMPLE_RATE` 24000, `CHUNK_SIZE` 1024, mono `paInt16` |
| `memory/memory_manager.py` | `MAX_VALUE_LENGTH` (300) per memory entry |
| `agent/task_queue.py` | Priorities (`LOW`/`NORMAL`/`HIGH`), concurrency (1 task at a time) |

### Dependencies

See `requirements.txt`. Highlights: `google-genai` (Live API) and
`google-generativeai` (memory/extraction), `PySide6-Essentials` (UI),
`pyaudio` (audio), `playwright` (browser control), `pyautogui` / `opencv-python`
/ `mss` (screen & GUI automation), `pycaw`/`comtypes` (Windows audio),
`ddgs` + `beautifulsoup4` (search/scraping), `youtube-transcript-api`,
`pillow`, `requests`, `psutil`, `send2trash` (safe deletes), `pyttsx3` +
`SpeechRecognition` (local speech fallback in the UI).

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ERROR: JARVIS requires Python 3.12…` | You launched with a 3.13+ interpreter. Use `run.bat` (or `.venv\Scripts\python.exe`), and make sure `py -3.12 --version` works. |
| `No .venv found` loop / setup failures | Run `py -3.12 setup.py` manually and read the error. Python 3.12 must be installed (python.org); `setup.py` refuses to use any other version. |
| Setup card keeps appearing | The key wasn't saved — check that `config/api_keys.json` exists and contains a valid `"gemini_api_key"`. Re-enter it in the card. |
| JARVIS connects then immediately reconnects | Invalid/exhausted API key, no internet, or API quota (`429`). Check the console for the printed error; the app retries every 3s automatically. |
| No microphone / silent orb | Check Windows mic permissions for Python, set the correct default input device, and unmute. The mic meter in the status strip should move when you talk. |
| Browser actions fail ("chromium not found") | Re-run setup: `.venv\Scripts\python.exe -m playwright install chromium` |
| "Look at the camera" fails | Allow camera access for Python/Desktop apps in Windows settings; check `camera_index` in `config/api_keys.json` (delete it to re-auto-detect). |
| JARVIS doesn't remember something | Memory updates are checked every 5 turns and applied at the next session (re)connect. Check `memory/long_term.json`. Delete it to reset. |
| Wrong behaviour / bad tool routing | Tune `core/prompt.txt` — especially the TOOL SELECTION rules — then reconnect. |

---

## Privacy & Safety

JARVIS is a powerful tool: it can type, click, open apps, delete files, run
shell commands, and shut down/restart your PC on request. Keep these in mind:

- **Audio, screen, and camera images are sent to Google's Gemini API** when you
  use voice/vision features. Don't use it in front of sensitive content unless
  you're comfortable with that.
- **Your API key is stored in plaintext** in `config/api_keys.json`, and your
  memory in plaintext in `memory/long_term.json`. Both are git-ignored — never
  commit, share, or paste them. If you fork this project, keep it that way.
- **Review before destructive actions.** `file_controller` deletes go to the
  Recycle Bin (`send2trash`), but shell commands, sends, and form submissions
  happen for real. JARVIS is instructed to act without nagging questions —
  check what it's doing, especially `cmd_control`, `dev_agent`, and messaging.
- This is a personal/educational project, not a hardened product. Use at your
  own risk.

---

## Development

### Running from source

```powershell
py -3.12 setup.py          # once
run.bat                    # or: .venv\Scripts\python.exe -u main.py
```

### Adding a new tool

1. Create `actions/my_tool.py` with a function shaped like the existing actions,
   e.g. `def my_tool(parameters: dict, player) -> str:` returning a short
   result string (the model speaks it back).
2. Add a declaration dict (`name`, `description`, `parameters`) to
   `TOOL_DECLARATIONS` in `main.py` — write the description as instructions to
   the model about when to use it.
3. Add a dispatch branch in `JarvisLive._execute_tool()` following the existing
   pattern (run blocking work via `loop.run_in_executor(...)` so audio never
   stalls).
4. If the tool needs an API key, read it from `config/api_keys.json` via the
   `_get_api_key()` pattern used in other modules.
5. Optionally mention it in `core/prompt.txt` if routing between tools needs
   guidance.

### Notes for contributors

- Keep tool execution off the asyncio loop and off the Qt thread.
- The UI is thread-safe through `JarvisUI.write_log()` (queued Qt signal) —
  never touch widgets from worker threads.
- The live-session config is rebuilt on every (re)connect, so prompt/memory
  edits apply without restarting the app.
- There is no test suite; verify changes by running the app and trying the
  affected voice command. `setup.py` requires Python 3.12 throughout.

---

*J.A.R.V.I.S. — Just A Rather Very Intelligent System. "At your service."*
