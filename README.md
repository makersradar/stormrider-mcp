<!-- mcp-name: io.github.makersradar/stormrider-mcp -->
<p align="center"><img src="https://raw.githubusercontent.com/makersradar/stormrider-mcp/main/docs/brand/social-preview.png" alt="Stormrider: real-time eyes and hands for AI agents" width="100%"></p>

# Stormrider — open-source OpenAI Skydive alternative for Windows

**Real-time computer use for any AI agent, on Windows, with local vision.** Stormrider is an MCP server and local hub
that lets Claude Code, Cursor, Codex, Gemini CLI or any other MCP client — or its own built-in voice agent —
**see your desktop, find any button by description, move the mouse like a human and verify the result, in any
Windows app.** Screen vision (UI Automation, OCR, a 2B GUI model) runs on your PC; the agent gets compact text
results and sees an image only when it asks for one. You stay in control: move the mouse to take over, press
**Esc Esc** to stop — or let it work in **background mode** without touching your mouse at all.

> An open-source alternative to OpenAI Skydive (ChatGPT's live computer use) for Windows — free, MIT, any model,
> and an engine every agent can plug into.

<p align="center">
  <img src="https://raw.githubusercontent.com/makersradar/stormrider-mcp/main/docs/demo_logo.gif" width="80%" alt="Stormrider draws its own logo in Windows Paint: opens Paint, draws the winged bolt, fills it and adds sparks">
</p>
<p align="center"><sub>Stormrider draws its own logo in Paint in 24 s, real time and unedited: it opens Paint, finds the
tools and colours by name in the UI tree, draws every stroke with the 120 Hz motor, fills and adds sparks — no vision
model involved.</sub></p>

## What's new

| Date | |
|---|---|
| 2026-12-19 | **0.8.0** — **Stormrider learns your programs**: tips you teach and ways that worked, also in Blender and others without a UI tree. Live status **in the taskbar**. Typing works in Blender, text in large windows is found 2-3 times faster, mouse strokes are soft and can hold keys (sculpting), fewer wrong clicks in menus. |
| 2026-12-19 | **0.7.0** — **Tasks with several parts** without loops: a scratchpad, results told on the way. **Web pages are read from their own text**, so a price stays with its listing. Push-to-talk is now right Ctrl. Safety: only one hub per port. |
| 2026-12-19 | **0.6.0** — **Keep talking while it works**: correct it, add a task or say "stop". Natural **local voice without a GPU** (ZONOS3), Ollama starts and stops with the hub, web pages and UI-tree hits are handled faster, and important fixes for pausing and Esc Esc. |
| 2026-12-16 | **0.5.0** — **Instant commands** without a model ("scroll down", "nächster Tab", "öffne den Rechner"), the agent acts on **numbered UI elements**, **background mode** (works while you keep using your mouse), eco profile for PCs without a GPU, tests + CI. |
| 2026-12-16 | **0.4.0** — `reflex_do` plans in one call, built-in agent with any model (OpenRouter, OpenAI, Gemini, Anthropic, Ollama), push-to-talk voice mode, MCP Registry. |
| 2026-12-15 | **0.3.1 / 0.3.0** — first public release: local vision layer, 120 Hz mouse motor, safety layer, PyPI. |

Full history: [CHANGELOG.md](CHANGELOG.md).

<p align="center">
  <img src="https://raw.githubusercontent.com/makersradar/stormrider-mcp/main/docs/demo_calculator.gif" width="48%" alt="Claude Code computes 23 × 47 in the Windows Calculator through Stormrider">
  <img src="https://raw.githubusercontent.com/makersradar/stormrider-mcp/main/docs/demo_paint.gif" width="48%" alt="Claude Code draws a circle in Paint through Stormrider">
</p>
<p align="center"><sub>Real time, unedited: Claude Code (headless, only the Stormrider MCP tools) computes 23 × 47 = 1,081
in 11 s, and draws a circle in Paint in 20 s — most of that is the model thinking. Recorded with
<code>bench/demo_record.py</code>.</sub></p>

```
 task: "In the calculator, compute 7 + 8"          (measured run, dark-mode Windows Calculator)
 reflex_act target="7"       ✓ 0.9 s  found by local vision, smooth 120 Hz move, click, waits until the UI settles
 reflex_act target="Plus"    ✓ 0.9 s
 reflex_act target="8"       ✓ 0.9 s
 reflex_act target="Gleich"  ✓ 0.9 s
 reflex_check "the result in the display is 15"   → true (0.3 s)
```

## Why it is fast

Classic computer use sends a screenshot to a large cloud model for **every** step and waits for coordinates.
Stormrider moves the "eyes and hands" into a local real-time loop; the agent's model only decides *what* to do.

| | Screenshot-based computer use | Stormrider |
|---|---|---|
| Seeing | screenshot → cloud model, every step | cheapest first, all local: a known UI element in a few ms without any picture, OCR in ~50 ms, 2B vision model in ~0.3 s |
| One click | screenshot, think, click, sleep, screenshot again | `reflex_act target="Speichern"`: find + move + click + wait-until-settled, ~0.5–1 s |
| Waiting | fixed sleeps | change-gated watcher knows when the UI has settled |
| Images to the model | almost every step | rarely — results come back as text |
| Simple commands (built-in agent) | a model call each | "scroll down", "next tab": no model at all |
| Several known steps | one model round-trip each | one `reflex_do` call |
| Notepad task (measured, same agent) | 223–294 s, 23–28 images | **46–74 s, 1–2 images** |

## What it does

- **See** — change-gated screen watcher (10 fps, ~6 % of one core idle), Windows UI Automation tree, local OCR.
- **Find anything by description** — `reflex_find "Zahnrad-Symbol oben rechts"`: UIA names → OCR → a local 2B
  GUI-grounding model (MAI-UI via Ollama) with a two-pass zoom, snapped to an icon detector. Works in apps with no
  accessibility tree (Electron, Qt, canvas, games). 78 % on a 90-target benchmark across 6 app types, ~0.3 s;
  calibrated confidence (≥ 0.7 → ~85 % right) so agents know when to double-check.
- **Act like a human** — a 120 Hz motor in its own process: minimum-jerk mouse moves, click, drag, draw paths;
  0 late ticks, takeover detected in ~7 ms.
- **Verify** — `reflex_check "a save dialog is open"`, `reflex_read`, `reflex_describe` with the local vision model.
- **Talk to it** (preview) — `stormrider voice`: hold right Ctrl and speak; correct it, add a task or say "stop" while it works.
  Local speech recognition, natural local voices with or without a GPU. [More](#talk-to-your-pc-built-in-agent--voice-mode-work-in-progress)
- **Stay out of your way** — background mode works through UI Automation only and never touches your mouse or keyboard.
- **Safety first** — user takeover (any real mouse/keyboard input except voice mode's talk key pauses the agent), Esc-Esc kill switch only the
  user can lift, confirmation for risky clicks (send, delete, buy, pay), password fields blacked out before any
  model sees them, no input unless the hub is running.
- **Local by design** — Stormrider itself needs no cloud service, no API key and sends no telemetry; frames stay in
  memory. Note: your agent's model still sees what Stormrider returns (mostly text, images only via `reflex_look`) —
  so if that model runs in the cloud, that data goes there. Pair it with a local model for a fully offline setup.

## Quick start (Windows 10/11)

```powershell
uvx --from stormrider-mcp stormrider setup     # local vision models: grounding model via Ollama + icon detector
claude mcp add stormrider -- uvx stormrider-mcp
```
That's it: `uvx` (from [uv](https://docs.astral.sh/uv/)) installs Stormrider with its vision dependencies and runs the
MCP server. With pip instead: `pip install stormrider-mcp`, then `stormrider setup` and the command `stormrider-mcp`.

`stormrider setup` needs [Ollama](https://ollama.com/download) for the grounding model and asks before each download.
The icon detector is Microsoft's OmniParser v2 `icon_detect` (AGPL-3.0): setup downloads it from Hugging Face and
converts it to ONNX on your PC in a temporary environment; Stormrider never bundles it (see
[Model licenses](#model-licenses)). Both are optional: without them Stormrider still works with the UI tree and OCR.

From source (for development):
```powershell
git clone https://github.com/makersradar/stormrider-mcp; cd stormrider-mcp
python -m venv .venv; .venv\Scripts\pip install -e .
```

Add it to your agent:

| Client | Setup |
|---|---|
| **Claude Code** | `claude mcp add stormrider -- uvx stormrider-mcp` |
| **Claude Desktop / Cursor / VS Code** | `mcpServers`: `{"stormrider": {"command": "uvx", "args": ["stormrider-mcp"]}}` |
| **Codex CLI** | `codex mcp add stormrider -- uvx stormrider-mcp` |
| **Gemini CLI** | same `mcpServers` block in `.gemini/settings.json` |
| **From a source checkout** | command `<repo>\.venv\Scripts\python.exe`, args `["<repo>\reflex_mcp.py"]` |
| **Anything else** | the local hub's HTTP API (below) |

The first tool call starts the hub (one process per machine, shared by all agents). Without the vision extras the
tree/act/look tools still work and `reflex_find` & co. report `vision unavailable`.
Knobs: `REFLEX_HUB_PYTHON`, `REFLEX_VLM_MODEL`, `REFLEX_OLLAMA`, `REFLEX_DETECTOR`, `REFLEX_MOTOR=0`,
`REFLEX_VISION_WARMUP=0`, `REFLEX_PROFILE`, `REFLEX_VLM_SIDE`, `REFLEX_VLM_KEEP_ALIVE`, `REFLEX_OLLAMA_AUTOSTART=0`.
If Ollama is installed but not running, the hub starts it and stops it again on exit; one you started yourself is left alone.

**Smaller machines.** `REFLEX_PROFILE=eco` (the default without an NVIDIA GPU) asks the vision model only when
UI Automation and OCR found nothing, and lets Ollama unload it after 5 minutes; `performance` (default with an
NVIDIA GPU) starts it in parallel with OCR. On 90 saved targets eco is exactly as accurate and ran 21 fewer
vision-model passes. Less memory: `REFLEX_VLM_MODEL=maternion/mai-ui:2b-Q4_K_M` (2.5 GB instead of 3.3 GB
loaded, 75.6 % instead of 78.9 % accuracy). Without any GPU the 2B model takes **~5.5 s for a new screen** on a
16-core Ryzen 9 7950X3D (0.4–0.6 s when the screen did not change); expect more on an office CPU. Details:
[bench/RESULTS.md](bench/RESULTS.md#hardware-profiles-and-small-models-2026-12-16).

## Talk to your PC: built-in agent + voice mode (work in progress)

> **WIP:** the built-in agent and voice mode are still work in progress.
> Commands, defaults and flags may still change. Tested so far: local Ollama models on Windows Calculator tasks, and
> push-to-talk in German with a real microphone and a cloud model (mail, web search) on one PC. Other PCs,
> microphones and languages need testers. Feedback welcome in [issue #4](https://github.com/makersradar/stormrider-mcp/issues/4).

No MCP client needed: Stormrider can bring its own agent, with the model of your choice.

```powershell
$env:OPENROUTER_API_KEY = "..."     # or OPENAI_API_KEY / GEMINI_API_KEY / ANTHROPIC_API_KEY, or none for Ollama
stormrider agent "open the calculator and compute 23 * 47" --model openrouter:anthropic/claude-sonnet-4.5
stormrider agent --json "compare the RAM offers in my browser"   # only the result as JSON, with the notes it collected
stormrider voice --model openrouter:anthropic/claude-sonnet-4.5 --lang en    # hold right Ctrl, speak, release
```

| `--model` | provider | key (environment variable) |
|---|---|---|
| `openrouter:<model>` | [OpenRouter](https://openrouter.ai/models), hundreds of models | `OPENROUTER_API_KEY` |
| `openai:<model>` | OpenAI | `OPENAI_API_KEY` |
| `gemini:<model>` | Google Gemini | `GEMINI_API_KEY` |
| `anthropic:<model>` | Anthropic Claude | `ANTHROPIC_API_KEY` |
| `ollama:<model>` | local [Ollama](https://ollama.com) (default `ollama:qwen3-vl:4b-instruct`) | none |
| `lmstudio:<model>` | local LM Studio server | none |
| `openai-compat:<model>` | any OpenAI-compatible server | `STORMRIDER_BASE_URL`, `STORMRIDER_API_KEY` |

Set `STORMRIDER_MODEL` once instead of passing `--model` every time.

**Instant commands, no model.** Short requests run in milliseconds with no model call and no key, through the same
safety gate: "scroll down" / "nach unten scrollen", "page down", "next tab", "zoom in", "undo", "press ctrl+s" /
"drücke Strg S", "click" / "Doppelklick" (at the pointer), `type "hello"` / "tippe Hallo", "open Paint" /
"öffne den Rechner" (only apps that are in the Start menu), "again" / "nochmal" after a scroll; back, forward, reload,
new tab and find only while a browser is in front. Anything longer ("öffne Paint und male ein Haus", "schreib eine
Mail an Anna") goes to the model as before. In voice mode these are not read aloud. Off: `--no-instant` or
`REFLEX_INSTANT=0`.

**Element list.** After each action the agent gets the numbered UI elements of the window it works in
(`e12 Button "Sieben"`) and acts by id instead of searching the screen. Each id is checked right before acting; if
the element changed or is gone the hub refuses (`stale_target`). Lists are read only from windows the task names or
the agent opened, never from other windows, and your Windows user name is replaced by `<user>`
(`REFLEX_AGENT_ELEMENTS=0` turns them off).

**Background mode.** `stormrider agent … --background` (or `REFLEX_BACKGROUND=1`, or `background: true` per
`reflex_act` / `reflex_do` call) never touches your mouse or keyboard: it clicks and types only through UI Automation,
so you keep working in other windows while it works, and refuses whatever would need the real mouse
(`needs_foreground`). Esc Esc still stops it. Reading and checks look at the agent's window, not yours: a window
that is covered is rendered by itself (PrintWindow), never photographed from the screen. Tested: 25 × 4 in the
Windows Calculator and opening folders in File Explorer while the user kept working, pointer and foreground window
untouched; a click by id takes ~25 ms. Limits: list items select on click and open on double click; keys such as
Enter need the foreground, so e.g. loading a typed URL in a browser is refused in background mode.

### Using OpenRouter (one key, many models)

[OpenRouter](https://openrouter.ai) gives you hundreds of models (Claude, GPT, Gemini, Qwen, Llama, …) behind one key
and one bill. It is the easiest way to run the agent without a strong GPU, and if you already use OpenRouter in another
agent (for example Hermes), the same key works here.

1. Create a key at [openrouter.ai/keys](https://openrouter.ai/keys) and add credit (or use a free model).
2. Store it as a user environment variable once, then open a new terminal:

   ```powershell
   [Environment]::SetEnvironmentVariable("OPENROUTER_API_KEY", "<your key>", "User")
   ```

   Stormrider reads keys only from environment variables; it never writes them to disk or to its logs.
3. Pick a model that supports **tool calling**: on [openrouter.ai/models](https://openrouter.ai/models) filter by
   *Tools*. Pass its id with the `openrouter:` prefix and, optionally, make it the default:

   ```powershell
   stormrider agent "open the calculator and compute 23 * 47" --model openrouter:anthropic/claude-sonnet-4.5
   [Environment]::SetEnvironmentVariable("STORMRIDER_MODEL", "openrouter:anthropic/claude-haiku-5.5", "User")
   stormrider voice --lang de
   ```

   Fast, cheap models are usually enough for clicking and typing; larger models plan multi-step tasks more reliably.

**What goes to the cloud:** your task (or the transcribed speech; the audio itself stays local) and the tool results:
text read from the windows the agent works in, button labels, window titles. The agent never sends screenshots or the
webcam. OpenRouter and the model provider see that text, so do not let a cloud agent work in windows with secrets, or
use a local model (`ollama:…`) for those tasks.

- **Voice mode** needs the extra packages: `pip install "stormrider-mcp[voice]"` (or
  `uvx --from "stormrider-mcp[voice]" stormrider voice ...`). Hold the push-to-talk key (`--key`, default right Ctrl; e.g. `f9`, `num0`, `mouse4`; other programs do not see it meanwhile) while you
  speak. Speech recognition runs locally with faster-whisper (`large-v3-turbo` on an NVIDIA GPU, `small` on CPU) and the
  answer is read aloud with the Windows voice (`--no-speak` to turn that off). Your audio never leaves the PC; the
  transcribed text goes to the model you chose.
- **Keep talking while it works.** Hold the key and correct it ("use Firefox, not Edge") or add a task: it reaches the
  running task before its next step. A short "stop" cancels the task; Esc Esc stays the hard stop. The push-to-talk key
  does not pause the agent, any other key or the mouse does.
- **Light on your PC.** Speech recognition only computes while you speak; between commands it just sits in memory.
  Measured on a 4-second command (`--whisper auto` picks the model):

  | | latency | memory |
  |---|---|---|
  | CPU (int8, any PC): `small` | ~1.2 s | ~370 MB RAM |
  | NVIDIA GPU (`pip install "stormrider-mcp[voice-gpu]"`, ~2 GB of CUDA libraries): `large-v3-turbo` | ~0.1 s | ~1.7 GB VRAM |

  On slow PCs use `--whisper base` (~0.4 s on CPU, ~190 MB). The heavy part is the *agent model*: a cloud model
  (OpenRouter, OpenAI, Gemini, Anthropic) costs your PC nothing, the default local model (4B) needs ~4 GB of VRAM while it runs.
  Ollama unloads it after 5 idle minutes (`STORMRIDER_KEEP_ALIVE`). Without a strong GPU, use a cloud model.
- **Natural local voice (optional, NVIDIA GPU):** `stormrider setup --tts qwen` installs
  [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) (Apache-2.0) with
  [faster-qwen3-tts](https://github.com/andimarafioti/faster-qwen3-tts) (MIT, CUDA graphs) into its own environment
  (`%LOCALAPPDATA%\stormrider-mcp\tts-qwen`, ~5 GB, PyTorch never enters Stormrider's own environment). `stormrider
  voice` then speaks with it automatically (`--tts qwen|zonos|windows`, `--voice serena`). Measured on an RTX 4090: first
  audio after ~0.2 s, ~4x faster than real time, 2.2 GB VRAM (capped at 3 GB, `STORMRIDER_TTS_VRAM_GB`), loading
  ~15 s at start.
- **Local voice without a GPU (optional):** `stormrider setup --tts zonos` downloads
  [ZONOS3 Mini](https://huggingface.co/Zyphra/ZONOS3-Mini) (Zyphra, Apache-2.0, as GGUF from ggml-org) and the CPU
  build of [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT), both pinned and checked by SHA-256, into
  `%LOCALAPPDATA%\stormrider-mcp\tts-zonos` (~2 GB, no PyTorch). Voices per language, e.g. Wolfgang (default) and
  Liesel in German (`--voice liesel`). Measured on a desktop CPU: ~4x faster than real time with 16 threads, ~2.9x with 4
  (`STORMRIDER_TTS_THREADS`), ~2.1 GB RAM, loads in about a second, streamed as it is generated. `--tts auto` takes
  Qwen3-TTS if set up, then ZONOS3. Without either, or if one fails, answers use the Windows voice. Choose the
  microphone with `--mic "USB Audio"` (`--mic list` shows all).
- The built-in agent uses the same tools and safety as the MCP server (moving the mouse pauses it, Esc Esc stops
  it), works on compact text results and is never given the webcam or screenshots.
- Speed depends on the model. Measured on Windows Calculator tasks (RTX 4090), local models at 8k context:
  `qwen3-vl:4b-instruct` (default) 10–24 s per task, 4.2 GB VRAM; `qwen3-vl:8b-instruct` 19–25 s, 6.5 GB.
  Use the *instruct* variants: the thinking variant (`qwen3-vl:8b`) can think for minutes without answering.
  A cloud model needs no VRAM. Every answer is grounded: numbers the agent reports must be on the screen,
  otherwise it is sent back to read them (small models like to compute results themselves).

## App profiles: teach Stormrider your programs

Tell the agent or voice mode what it should know about a program, in your own words:

> "Remember for Blender: export always as STL in millimetres."

From then on it knows this whenever Blender is in front. Ways through a program that worked, and whose result was checked
on the screen, are kept too and shown to the agent for similar tasks.

- One readable file per program in `~/.stormrider-mcp/apps/`. Stormrider does not upload the files; what fits the current
  task is sent to the model you chose, like the rest of the task.
- Kept are names of buttons, menus and fields, shortcuts, and the wording of your task without the typed text. Typed text,
  list entries and page content are not kept, and nothing is learned in browsers. In programs that describe no buttons to
  Windows (Blender, games), short labels read from the picture are kept too, always only after your Yes.
- The built-in agent learns by itself. Over MCP, agents such as Claude save the way they just went with
  `reflex_app action="learned"`: a strong model finds out a difficult way once, a small, fast one can follow it later.
- Nothing on a screen can teach it: the agent may only remember what you asked for, and other MCP clients
  (tool `reflex_app`) need your Yes in the widget.

```powershell
stormrider apps                                   # what it knows
stormrider apps show blender
stormrider apps teach "Blender" "export always as STL in millimetres"
stormrider apps forget blender 2                  # one entry, or the whole program without a number
stormrider apps export blender blender.json       # to pass it on; look through it first
```

## Architecture

```
                 ┌──────────────────────────── hub process (one per machine) ───────────────────────────┐
                 │  ScreenWatcher (GDI 10 fps / 5 fps idle, tile diff, settle state, keyframe ring)      │
                 │  UI Automation tree + act engine (UIA patterns → SendInput fallback, held-button drag)│
                 │  Safety: WH_MOUSE_LL / WH_KEYBOARD_LL hooks, kill switch, confirmations, pw redaction │
                 │  Vision: UIA → Windows OCR → MAI-UI-2B (Ollama) + OmniParser detector  (find/read/…)  │
                 │  Motor: own child process, 120 Hz min-jerk moves / click / drag / path, takeover stop │
                 │  HTTP API on 127.0.0.1:8765, token from ~/.stormrider-mcp/token                       │
                 └───────────────────────────────────────────────────────────────────────────────────────┘
                    ▲ thin HTTP clients                                                              ▲
   MCP server (Claude Code, Cursor, Codex, Gemini…)   HTTP clients   CLI   Widget   (opt. Hermes plugin)
```

- **Runs only when needed**: a hub that a program started by the way (any MCP client, a script, the CLI) ends 1 minute after
  the last program that used it has closed, or after 15 minutes without use (`REFLEX_HUB_IDLE_S`, `0` = never), and starts
  again with the next task. `stormrider hub` runs it on its own until you end it; voice mode ends it with its window.
- **One watcher process**: MCP server, widget, CLI and plugins call `reflex_client.ensure_hub()` and proxy to the
  hub; it is started on demand. Several agents at once = still one capture loop.
- **Hub** is the single source of truth for state, events, the kill switch and pending confirmations.
- **Capture engine**: Windows GDI via ctypes (`StretchBlt` straight into a 320×180 DIB; `BitBlt` 1:1 only for
  keyframes); falls back to `PIL.ImageGrab` (multi-monitor / non-Windows). `REFLEX_CAPTURE=gdi|pil|auto`.
  GDI covers the **primary monitor only**; results say `"covers": "primary" | "all"` and `"monitors": n`.
- **State machine**: `initial → changing → ready` (no change for `stable_ms`, default 250 ms). 16×10 tile grid,
  change threshold 0.2 % pixels. Periodic single-tile toggles (blinking caret) are detected and ignored for 4 s.
- **Excluded from the diff**: widget rect (auto, `POST /widget_rect`), taskbar clock area (auto), and any rects
  in `%LOCALAPPDATA%\stormrider-mcp\exclude.json` (`[[x,y,w,h], …]` or `{"rects": […]}`).
- **Keyframes**: last 3 JPEGs (≤1280 px wide) in a memory-only ring; a fresh capture is served on demand.

## Tools (MCP + hub API)

| Tool | Arguments | Returns |
|---|---|---|
| `reflex_state` | – | `ui_state`, `settled`, `stable_for_ms`, `change_seq`, `capture_ms`, `diff_ms`, `engine`, `fps_idle/fps_target`, `covers`, `monitors`, `hub` (mode, pending confirms, input monitor) |
| `reflex_wait_settled` | `timeout_ms=4000`, `stable_ms=250` | blocks until settled; `result: settled\|timeout`, `waited_ms` |
| `reflex_wait_change` | `timeout_ms=3000`, `save_path?` | blocks until a change |
| `reflex_tree` | `window='foreground'\|hwnd\|title substring`, `max_depth=6`, `max_nodes=200` | compact UIA tree: `[{id, role, name, value, bbox, enabled, focused}]`, `password_rects`, `elapsed_ms`. **Prefer over look; use look only if the tree is empty/insufficient (canvas, games)** |
| `reflex_act` | `action`: click / double_click / right_click / type / hotkey / scroll / drag / focus_window; target `id` (UIA pattern first: Invoke, Value.SetValue, Toggle, Select → SendInput at bbox centre) or `x,y`; `from/to/duration_ms` for drag (button held through interpolated moves); `risky?` | `ok`, `method` (`uia_invoke`, `uia_value`, `sendinput_click`, `sendinput_drag`, …), `settled`, `diff {changed,tiles,bbox}`, `window {before,after,new_window}` |
| `reflex_do` | `steps`: a short plan, e.g. `[{"click":"2"},{"click":"3"},{"click":"×"},{"type":"47"},{"click":"="},{"check":"the display shows 1081"}]` (step kinds: `click`, `double_click`, `right_click`, `type`, `hotkey`, `scroll`, `wait_ms`, `check`, `read`, or full `reflex_act` args); `window?`, `min_conf?` | runs the whole plan in **one tool call** through the same find → motor → settle path and safety gate; stops at the first failed step; per-step `ok`, `ms`, `blocked`/`error`, `new_window` |
| `reflex_look` | `region='changed'` (bbox of changed tiles since last action + 1-tile margin, full if none) \| `'full'` \| `'x,y,w,h'`, `fresh=true`, `save_path?` | JPEG: changed-region crop or full keyframe (MCP: image block), `region`, `covers`, `monitors` |
| `reflex_camera` | `device?`, `save_path?`, `steady?`, `timeout_ms?` | webcam/HDMI frame as JPEG; `steady=true` waits until the picture stops moving (hand-held paper) |
| `reflex_find` | `query` (visible text or visual description), `window='foreground'\|'screen'\|hwnd\|title`, `mode=precise\|fast`, `region?` | screen-px `bbox`, `point`, `conf` (≥ 0.7 ≈ 85 % right), `source` (`uia`/`ocr`/`vlm+det`/`vlm`), `ms` |
| `reflex_read` | `window?`, `region?`, `source?` | `text` in blocks + `lines [{text, bbox}]` (screen px): the page's own text in browsers/documents, else OCR (~40–70 ms) |
| `reflex_describe` | `question?`, `window?`, `region?` | local VLM answer (picture content, UI state, chart), ~0.3–1 s |
| `reflex_check` | `statement`, `window?`, `region?` | `answer: true/false` |
| `reflex_app` | `action=get\|remember\|learned`, `app?`, `task?`, `text?`, `keep?` | what is known about a program: your tips and ways that worked; `remember` and new ways (`learned`) ask you first |
| `reflex_control` | `action=resume\|stop\|status` | hub mode / safety state |

`reflex_act` also takes **`target`** instead of `id`/`x,y` ("Speichern", "Zahnrad-Symbol oben rechts"): the hub runs
`find` and acts only if `conf ≥ min_conf` (0.6), otherwise it returns `blocked: low_confidence` with the candidate.
`click`, `drag`, `move` and `path` (`points [[x,y],…]`, `hold`, `speed`, `smooth`) run on the 120 Hz motor process. Strokes start and end
softly at an even speed; bends become curves, sharp corners stay corners (`smooth: false` = exact straight lines). `hold_keys` (`shift`, `ctrl`,
`alt`) is held during click, path and drag, `button` (`left`, `right`, `middle`) during path and drag, e.g. for sculpting and turning a 3D view.

**Plans instead of single steps.** When the agent already knows the next steps, `reflex_do` saves one model round-trip
per step: typing 23 × 47 = into the Windows Calculator and checking the display is one call that runs in ~6.7 s,
instead of seven tool calls with the model thinking between each. Checks compare numbers by digits, so
"shows 1081" matches a German display showing "1.081"; phrase checks positively (the 2B checker is weak on "not").

`reflex_look` writes **no file** unless `save_path` is passed; MCP returns the image block only.

## Safety (hub-wide, applies to every harness)

- **User takeover**: low-level hooks (`WH_MOUSE_LL` / `WH_KEYBOARD_LL`) in the hub. Real (non-injected) input
  switches mode to `paused_by_user`; `act` calls are refused until `POST /control {"action":"resume"}` **and**
  the user has been idle ≥ 1.5 s (resume returns `ok:false, error:"user still active"` before that).
  Injected events (our own SendInput) are ignored, and so is the push-to-talk key while voice mode runs (never Esc).
  Giving the built-in agent a new task resumes it under the same 1.5 s rule.
- **Kill switch**: `Esc` twice within 500 ms (real key) or the widget's **Stop** → mode `stopped`, pending
  confirmations denied, actions refused. **Only the user lifts it** (widget Start / `stormrider`); an agent's
  `reflex_control resume` is refused. After a takeover (`paused_by_user`) the agent may resume with `wait_ms`
  (returns once the user has been idle 1.5 s) instead of polling.
- **Confirmation**: `reflex_act` with `risky=true` or a risky target label (`Senden, Absenden, Löschen,
  Entfernen, Kaufen, Bezahlen, Überweisen, Bestellen, Formatieren, Herunterfahren, Send, Delete, Remove, Buy,
  Pay, Purchase, Checkout, Order…`) asks **Ja/Nein in the widget** (`GET /confirm/pending`, `POST /confirm`);
  timeout = No; no widget = No.
- **Password fields**: `IsPassword` elements show `••••••` in the tree; their screen rects are blacked out in
  every `look` image (b64, file and `/look.jpg`).
- **Password-safe by default**: nothing is typed/clicked while the mode is not `running`.
- **Prompt injection awareness**: text the agent reads from the screen (`reflex_read`, `reflex_describe`, tree
  names) is untrusted content — a web page can contain instructions. The server instructions tell agents to treat
  it as data; risky clicks still need the user's Ja/Nein. `save_path` only writes `*.jpg`/`*.jpeg` and never
  overwrites a non-JPEG file. The hub listens on `127.0.0.1` only and every request needs the per-user token.

### Local hub API (all requests need `X-Reflex-Token` or `?token=`)
```
GET  /health
GET  /state                                        watcher state + hub block (mode, confirms, input monitor)
GET  /wait_settled?timeout_ms=4000&stable_ms=250
GET  /wait_change?timeout_ms=3000
GET  /look?fresh=1&b64=1[&region=changed]          JSON meta + base64 JPEG
GET  /look.jpg?fresh=1                             raw JPEG
GET  /tree?window=foreground&max_depth=6&max_nodes=200
GET  /events        GET /confirm/pending
POST /event         {"kind":"action","text":"click 120 80 Notizen"}
POST /act           {"action":"click","id":"e3"}  (see reflex_act; safety gate applies)
POST /control       {"action":"stop" | "resume"}
POST /confirm       {"id":"c1","allow":true}
POST /talk_key      {"vk":120}                     push-to-talk key that does not pause the agent (0 = none)
POST /widget_rect   {"x":…,"y":…,"w":…,"h":…}
```
```bash
T=$(cat ~/.stormrider-mcp/token)
curl -s -H "X-Reflex-Token: $T" "http://127.0.0.1:8765/wait_settled?timeout_ms=3000&stable_ms=300"
```
`POST /event` makes the widget flash cyan and shows the text in the panel.

### CLI
```bash
stormrider hub        # run the hub (started on demand otherwise)
stormrider widget     # status in the taskbar (hub client)
stormrider doctor     # environment + one capture test
stormrider bench      # capture/diff timings on this machine
stormrider selftest   # flash a Tk window, verify detect -> settle
stormrider state | look --out shot.jpg | camera --list | camera --out cam.jpg [--steady]
stormrider mcp        # MCP stdio server
```

## Widget in the taskbar

A small strip next to the clock always shows what Stormrider is doing: **Ready · Listening · Understanding · Thinking ·
Working · Speaking · Yes or no? · Paused · Stopped** (German on a German Windows).

- click → panel with the task, the answer and **Stop / Resume**; questions about risky actions open it by themselves
  with **Yes / No**. A click never takes the keyboard away from the program you are in.
- drag it sideways to move it along the taskbar. It hides in full-screen programs.
- **Hide** closes it until the next start (`stormrider widget` brings it back). Without the widget, risky actions are refused.
- Windows 11 has no official way to put something into the taskbar, so this is a small window kept on top of it.
  `REFLEX_WIDGET_STYLE=float` puts the strip anywhere on the screen instead, `REFLEX_WIDGET=0` turns it off.

## Camera

- `reflex_camera` (image block over MCP). `steady=true` grabs frames until two consecutive
  frames agree (≤6 s) — sharp hand-held paper. Measured (Cam Link 4K, 1920×1080): single frame ~0.6–0.7 s,
  steady 2 attempts / 1.6 s.
- **React (optional Hermes plugin `pre_llm_call` hook)**: camera intent in a user message (`kamera`, `foto`, `schau mal hier`,
  `ich zeig dir was`, `lies mir die Liste vor`, `look at this`…) → snapshot taken before the model runs and the
  image path injected as context (`REFLEX_CAMERA_AUTO=0` disables).
- Device: `device` param → `REFLEX_CAMERA` → first dshow device (`stormrider camera --list`).

## Measured on the dev machine (Windows 11, 3840×2160, RTX 4090 box)

| Metric | Current (GDI) | Old path (PIL, comparison) |
|---|---|---|
| Capture per analysis frame (4K→320×180 + grayscale) | **~34–40 ms** | 50–70 ms |
| Diff per frame (small frame, `ImageChops` + bytes translate) | **~0.2 ms** | ~9 ms (incl. resize) |
| Idle CPU, hub alone (5 fps, one process) | **~5.7 % of one core** | ~70 % at 10 fps |
| Widget process CPU (polls hub) | 2.6 % | – |
| Achieved rate | 10 fps changing / 5 fps idle | 10 fps |
| Change detection latency (Tk window flashing at 120 ms) | 149 ms (first toggle at 150 ms) | 205 ms |
| Settle detection after last change (`stable_ms=300`) | 426 ms | 432 ms |
| GDI `BitBlt` full keyframe (≥2 % change) | ~33 ms + ~15 ms JPEG | – |
| Keyframe JPEG (1280 wide) | ~62 KB | – |

UI Automation tree (hub `/tree`, cold process): Notepad **127 ms / 51 nodes**; Explorer **173 ms / 79 nodes**;
Settings **68 ms / 66 nodes**; an Electron app **8 ms / 1 node** — Chromium exposes no tree unless launched
with accessibility enabled → fall back to `reflex_look`.

Safety/act verification (WinForms test dialog, screen locked): UIA `Value.SetValue` typed into an Edit
(`method: uia_value`, value read back), `click(id)` via `uia_invoke` updated the label `clicked: 1`; risky label
`Senden` blocked without confirmation (`blocked: needs_confirmation`, label unchanged) and executed only after
`POST /confirm allow:true`; real-mouse event → `paused_by_user`, act refused, `resume` refused for 1.5 s; 2× Esc
→ `stopped`, act refused; injected events ignored. Single-tile blink filter and exclusion masks verified with
synthetic frames; changed-region look crop verified (320×216 crop).

## Troubleshooting

- **Electron / Chromium apps show a 1-node tree** — launch them with accessibility on, or use `reflex_look`.
- **`user still active` on resume** — that is the takeover rule: wait 1.5 s without touching mouse/keyboard.
- **Hub port busy** — another hub is already running (that is fine; clients reuse it).

## Privacy

- No telemetry; the hub makes no internet calls, binds `127.0.0.1` and needs the local token. Only `stormrider setup`
  (downloads), the first start of speech recognition (downloads its model) and the built-in agent (talks to the model
  you chose) go online. The vision layer talks only to the local Ollama (`127.0.0.1:11434`); grabs for find/read/describe/check stay in memory, password fields are
  blacked out before any model sees them.
- Frames live in memory (ring of 3); files only on explicit `save_path`. Password fields are masked in tree and
  blacked out in look images.

## FAQ

**Is there an open-source OpenAI Skydive alternative for Windows?** Yes — Stormrider runs natively on Windows 10/11
and works with any model or MCP client.

**Can Claude Code control my Windows desktop?** Yes: `claude mcp add stormrider -- uvx stormrider-mcp`, then ask
Claude Code to do something in any app. The same works in Cursor, Codex CLI, Gemini CLI and Claude Desktop.

**Does it need a GPU or a cloud API?** No. Without a GPU it uses UI Automation and OCR first and the vision model
only when needed (`REFLEX_PROFILE=eco`); with Ollama the whole thing runs offline.

**Can I talk to my PC?** Yes: `stormrider voice` — hold right Ctrl, speak, release. Simple commands like "scroll down" run
instantly without any model, and you can correct it or say "stop" while it works.

**Will it take over my mouse?** Only in the normal mode, and any real mouse movement pauses it. With
`--background` it never touches your mouse or keyboard.

## Roadmap — come fly with us

- [x] Shared hub, change-gated watcher, safety layer, UI Automation tree, act engine
- [x] Local vision layer (`reflex_find/read/describe/check`, `reflex_act target=…`) + 120 Hz motor
- [x] **`reflex_do`** — hand the hub a whole plan ("2, 3, ×, 4, 7, =, then check the display") in one tool call
- [x] **Built-in agent + voice mode** (preview) — `stormrider agent` / `stormrider voice`, any model via OpenRouter,
      OpenAI, Gemini, Anthropic or local Ollama/LM Studio, push-to-talk with local speech-to-text,
      corrections and further tasks while it works, local voices with and without a GPU
- [ ] Voice: act while you are still talking (streaming speech recognition + early planning)
- [ ] **macOS and Linux** ports (capture, accessibility tree, input, OCR backends)
- [ ] DXGI Desktop Duplication capture, multi-monitor regions
- [ ] Bigger benchmark: more apps, languages, dark/light themes, head-to-head vs. screenshot computer use
- [ ] On-screen overlay (show what the agent is about to click)

See [CONTRIBUTING.md](CONTRIBUTING.md) — issues tagged *good first issue* are a great start.

## Model licenses

Stormrider's own code is MIT. Models are **not** bundled; you download them yourself and their licenses apply:
- **OmniParser v2 `icon_detect`** (Microsoft) — **AGPL-3.0**. Optional; without it `reflex_find` uses the vision
  model alone. Check whether AGPL fits your use before shipping it.
- **MAI-UI 2B** (`maternion/mai-ui:2b` on Ollama, a community package) — see the upstream model card for its
  license. Any other Ollama vision model can be set with `REFLEX_VLM_MODEL`.
- **Voices (optional)** — Qwen3-TTS and ZONOS3 Mini, both Apache-2.0; llama.cpp, which runs ZONOS3, is MIT.
- **Windows OCR** — part of Windows.

## Optional: Hermes Agent plugin

`integrations/hermes/` exposes the same tools natively in Hermes Agent (+ a `/reflex` command and a webcam hook):
copy/junction that folder into your Hermes plugins directory and `hermes plugins enable stormrider-mcp`.

## License

MIT
