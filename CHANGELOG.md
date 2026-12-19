# Changelog

## 0.8.0 — 2026-12-19
- **App profiles: Stormrider learns your programs.** Say "remember for Blender: export always as STL in millimetres" and
  it is used from then on whenever that program is in front. Ways through a program that worked, and were checked on the
  screen, are kept too (with what did not work) and shown to the agent for similar tasks; ways that fail more often than
  they work are dropped.
  - One readable file per program in `~/.stormrider-mcp/apps/`. Stormrider does not upload the files; what fits the task
    is sent to the model you chose, like the rest of the task.
  - Kept: names of buttons, menus and fields, shortcuts, and the wording of your task without the typed text, addresses
    and long numbers. Not kept: typed text, list entries, page content. Nothing is learned in browsers.
  - Only you can teach it: the agent may remember something only if you asked for it, other MCP clients need your Yes.
  - Other agents learn too: over MCP, `reflex_app action="learned"` keeps the way a client just went. The steps are recorded
    by Stormrider, the client only names the task. A new way is shown to you for a Yes, a known one just counts up. So a
    strong model can find out a difficult way once, and a small, fast one can follow it later.
  - `stormrider apps` lists, shows, teaches, forgets, exports and imports profiles. New MCP tool `reflex_app`.
- **The widget moved into the taskbar**, next to the clock, and always shows what Stormrider is doing: ready, listening,
  understanding, thinking, working, speaking, paused, stopped. A click opens a panel with the task, the answer and
  Stop / Resume. Questions about risky actions are shown in full. It speaks German on a German Windows, is sharp on scaled
  screens, hides in full-screen programs and no longer takes the keyboard focus when clicked.
  `REFLEX_WIDGET_STYLE=float` brings the floating strip back.
- **The hub only runs when it is needed.** If a program (any MCP client, a script, the CLI) started it by the way, it ends
  with widget and Ollama 1 minute after the last program that used it has closed, or after 15 minutes without use, and
  starts again by itself with the next task. `stormrider hub` started by you stays on as before, voice mode ends it with
  its window. It never ends while you have stopped it with Esc Esc. `REFLEX_HUB_IDLE_S` changes the 15 minutes, `0` = never.
- Agent: "take a screenshot" works. The picture is saved in `Pictures/Stormrider` on this PC and copied to the clipboard;
  the model only gets the file name. Only on request, and the model can no longer choose where files are written.
- Voice: an answer that was already told on the way is not read aloud a second time. No error message after Ctrl+C.
- Fix: text was hardly found or read in windows with slanted lines (3D views, CAD, charts), because Windows OCR took the
  window for a rotated page. Such windows are now read in tiles (a Blender window: 26 of 26 labels instead of 3).
- Finding and reading text in large windows is 2-3 times faster (4K window: about 80-110 ms instead of 200-270 ms):
  the tiles are read in parallel.
- App profiles also learn ways in programs that describe no buttons to Windows (Blender, games): short labels found
  exactly as text are kept ("click text 'Add'"), file names, numbers and sentences are not, and every new way of this
  kind needs the user's Yes.
- Mouse strokes are drawn like by a hand: soft start and end, even speed, curves through the given points, sharp corners
  stay corners (`smooth: false` for exact straight lines). New for sculpting, 3D views and multiple selection: `hold_keys`
  (shift, ctrl, alt) and `button` (middle, right) for path and drag, `hold_keys` also for clicks.
- Fix: strokes given with many points ran up to three times too slowly.
- Fix: after a pause in which you moved the mouse, the first mouse action was taken for another takeover.
- Fix: when a menu entry was also written somewhere else in the window, the other place could be clicked. Text that appeared
  after the last click now comes first; results list the other places as `also_at`.
- Fix: when a menu did not open, its entry was guessed from the picture and clicked somewhere else. Such guesses, and
  clicks into the middle of a large area, are now refused as `low_confidence` with the reason.
- Fix: typing had no effect in programs with their own input handling, e.g. Blender. Text is now typed with real key
  presses for the keyboard layout of the window (incl. AltGr and Caps Lock); only characters the keyboard has no single
  key press for, like emoji, are still sent as Unicode.
- Fix: bringing a window to the front could swallow the first typed character and shrank maximized windows.
- Fix: covered windows of older programs that ignore display scaling were read too small, so positions found in them were
  off (e.g. at 125 %).
- Agent: typing into an element found with `reflex_tree` is no longer refused when another window is in front.
- Known limits: with the monitor switched off, some programs (seen with Blender) draw nothing, so Stormrider sees an empty
  window. The speed-up for large windows needs several CPU cores. Very short words can be missed in a picture; the UI tree
  has them in most programs. Small changes after a click are sometimes reported as `changed: false`.

## 0.7.0 — 2026-12-19
- **Changed:** the push-to-talk key is now right Ctrl (bottom row, easier to hold) instead of F9. `--key f9` brings the old
  one back, e.g. on laptops without a right Ctrl key. New choices: `num0` and the mouse buttons `mouse4`, `mouse5`, `middle`.
- Voice: the push-to-talk key belongs to Stormrider while voice mode runs, other programs do not get it (F9 opened the
  reader view in Firefox). Right Ctrl shortcuts therefore need the left Ctrl key meanwhile.
- **Tasks with several parts** ("read me my mail, then search for RAM"): fixed a loop. The check that numbers in an answer
  come from the screen only looked at the current screen, so the agent was sent back for what it had read two pages
  earlier. Everything read during the conversation (also names in element lists) counts now,
  and an unconfirmed answer is given with a hint instead of being replaced by "I could not confirm the result".
- Agent: a scratchpad (`note`) for names, prices, dates. It is kept for the next task, also after a task that failed.
- Agent: tells the result of each part on the way (`say`) and goes on working while it is read aloud; questions asked
  meanwhile are answered at once.
- `stormrider agent --json "<task>"` prints only the result as JSON, with the collected notes, for scripts and other agents.
- **Safety fix:** only one hub can run per port. On Windows a second one could listen on the same port, and pause or stop
  then reached one of them at random.
- Fix: "hub did not become ready in time" when Stormrider was used from Claude Desktop and from a terminal. Windows gives
  Store apps a private copy of `%LOCALAPPDATA%`, so both had different access tokens. The token now lives in
  `~/.stormrider-mcp/token`. A hub of an older version that still runs after the update is ended automatically.
- Voice: closing the terminal window ends everything voice mode started (hub, pill, Ollama, voice), not only Ctrl+C.
  A hub that was already running for other programs stays.
- Read: web pages and documents (Firefox, Chrome, Edge) are read from the text the app itself reports, in page order,
  instead of from a picture: exact characters, no mixed columns, ~90 ms in Firefox (OCR incl. the picture ~135 ms).
  Passwords arrive as bullets. Text scrolled out of view is not included. `source: "ocr"` forces OCR.
- Read: OCR text now keeps blocks together. A price stays with its own listing, and a mail list no longer mixes with
  the mail next to it.
- Agent: gets the text of `reflex_read` without the box of every line, so long pages are no longer cut off early.
- Note: a page's own text can contain text that is invisible on screen (white on white, opacity 0). It is untrusted
  data like everything else read from the screen.
- Windows are found despite invisible characters and different dashes in their title (Edge), and by program name
  ("Edge", "firefox.exe") when no title matches.
- `reflex_act` with only a `target` or `id` and no `action` is a click. With text, keys or points it stays an error.
- `GET /vision` reports what is loaded and no longer loads models itself.
- Agent and voice mode print how long each step took.

## 0.6.0 — 2026-12-19
- **Safety fix:** Esc Esc pressed while the agent was waiting for you to finish (`reflex_control resume wait_ms`) was
  lifted when that wait ended. The stop now always wins, and only you can lift it.
- Voice: the push-to-talk key no longer counts as "the user is working", so speaking does not pause the agent (any other
  key and the mouse still do; Esc can never be that key).
- Agent: a new task takes over by itself once you have been idle for 1.5 s. Before, mouse or keyboard use between two
  tasks made the first action fail with `paused_by_user` and cost two extra model steps.
- Voice: answers are read aloud without Markdown marks and link addresses.
- Find: when several UI elements share a name (Paint: the group "Pinsel", its caption and the brush tool), the UI-tree
  layer picks the one you can operate, and the act goes to exactly that element's id.
- Foreground clicks on items UI Automation can only "select" (radio buttons, list/tab/tree items) use a real click:
  apps such as Paint report the selection as done and ignore it. Background mode still selects through UIA.
- README: demo of Stormrider drawing its own logo in Paint (`docs/demo_logo.gif`).
- Hub, widget and Ollama are one unit: the hub starts `ollama serve` (hidden) when Ollama is installed but not
  running, and stops it again on exit; an Ollama it did not start is never touched (`REFLEX_OLLAMA_AUTOSTART=0`
  turns this off). Without Ollama, find/describe/check say how to install it instead of "connection refused".
- `reflex_find` / `reflex_act target=`: a hit in a fresh UI tree no longer takes a picture or waits for a running
  model query (median 66 -> 4 ms on a small test window). The element is re-read live first, so one that moved is
  found where it is now, and one that is gone falls back to the picture instead of returning its old position.
- Fix: `reflex_find` could take a UI Automation element from the tree of another window (dumped up to 3 s before)
  when it lay at the same place; trees are now kept per window and find only uses the tree of the window it looks at.
- Fix: two tree dumps at the same time (several MCP clients, voice) could hand out the same element ids, so one
  overwrote the other; each dump now reserves its id range up front. Both found and reproduced in an outside review.
- Voice: keep talking while Stormrider works. A correction ("use Firefox, not Edge") or a further task reaches the
  running task before its next step, a short "stop" / "abbrechen" cancels it (Esc Esc stays the hard stop), and
  speech is transcribed while the agent keeps working. Nothing said is lost: what comes after the last step runs next.
- Web pages in the element list: long lists (inboxes, feeds, file lists) keep their first 30 items per list, text that
  only repeats its parent's name and nameless text are left out. A mail page with 120 messages went from 250+ elements
  (cut off before the compose fields) to 78, so buttons and fields below the list are clicked by id, not by image search.
- Fix: reading or finding in a window that is not in front (`reflex_read`/`reflex_find` with a window title) failed
  with `OverflowError: int too long to convert`: 64-bit GDI handles were passed as 32-bit ints when the window had
  to render itself off-screen. This may also have crashed the hub now and then.
- Voice: optional **local voice without a GPU**, `stormrider setup --tts zonos`: ZONOS3 Mini (Apache-2.0) on the CPU
  with llama.cpp's `llama-server` (MIT), both downloaded from their sources and pinned by SHA-256. Streamed, ~4x faster
  than real time on a desktop CPU (2.9x with 4 threads), ~2.1 GB RAM. `stormrider voice --tts zonos`, `--voice wolfgang` (German default) or `liesel`;
  `--tts auto` uses Qwen3-TTS if set up, then ZONOS3, then the Windows voice.

## 0.5.0 — 2026-12-16
- Agent: **instant commands** (German and English) run without a model: scroll, page up/down, tabs, zoom, undo,
  key presses, click at the pointer, typing, opening Start-menu apps, "again"; browser shortcuts only in a browser.
- Agent: **element list** of the window it works in after every action (only windows the task is about), so it acts
  by id instead of searching the screen.
- **Background mode** (`--background`, `REFLEX_BACKGROUND=1`, `background: true`): UI Automation only, the user's
  mouse and keyboard are never touched and the user's own input does not pause it; refuses what needs the mouse.
- Element ids keep counting up across `reflex_tree` calls and are re-checked right before acting (`stale_target`,
  `unknown_id`); a target found in the UI tree is clicked/typed through UI Automation instead of the mouse.
  `reflex_do` accepts ids as click steps (`{"click": "e12"}`).
- UI Automation clicks no longer sleep 0.5 s each (25 ms instead of 505 ms per click).
- List/tree items: a click by id selects, a double click opens (before, a click opened files right away).
- Reading a window that another window covers renders that window itself (PrintWindow) instead of photographing
  the screen (which showed the covering window); refused (`window_covered`) if the app cannot render off-screen.
- Element lists for the model rank content and inputs first and replace the Windows user name with `<user>`.
- Instant "scroll" scrolls the window in front (at the pointer if it is over that window, else its centre), not
  whatever window happens to be under the mouse.
- Hardware profiles: `REFLEX_PROFILE=eco|performance` (auto: performance with an NVIDIA GPU). eco runs the vision
  model only when UI Automation and OCR found nothing and unloads it after 5 min; same accuracy on the 90-target
  bench, 21 fewer model passes. `REFLEX_VLM_SIDE`, `REFLEX_VLM_KEEP_ALIVE`, `REFLEX_VLM_CPU=1` (measure CPU-only).
- `reflex_act action=launch app=…` starts an app in one call; `path` draws several `strokes` in one call and maps
  0..1 coordinates onto a target (e.g. the Paint canvas).
- Widget: never freezes (hub polling off the UI thread), closes with its hub, right-click closes it.
- Agent typing guard: app names count ("Firefox" unlocks "… — Mozilla Firefox"), the whole conversation counts,
  windows the agent launched count.
- Tests: `tests/` (no desktop, hub or models needed) and a CI workflow on Windows for every push and PR.
- Benchmarks: `bench/profile_bench.py` (accuracy, latency, model passes per setting), `bench/goclick_bench.py`.
- Voice mode: natural local voice with Qwen3-TTS (`stormrider setup --tts qwen`, NVIDIA GPU; own environment,
  streamed, first audio ~0.2 s, VRAM capped at 3 GB); `--tts`, `--voice`; Windows voice stays the fallback.
- Voice mode: `--mic` picks the microphone (name or index, `--mic list`).
- README: OpenRouter example `anthropic/claude-haiku-5.5` (the old Gemini id no longer exists there).

## 0.4.0 — 2026-12-16

### New
- **`reflex_do`**: run a whole plan in one tool call (`click`, `type`, `hotkey`, `scroll`, `wait_ms`, `check`, `read`,
  or full `reflex_act` args). Same find → 120 Hz motor → settle path and safety gate as `reflex_act`; stops at the
  first failed step. Typing 23 × 47 = into the Windows Calculator and checking the display: one call, ~6.7 s.
- **Built-in agent (WIP)**: `stormrider agent "task" --model provider:model` with OpenRouter, OpenAI, Gemini,
  Anthropic, Ollama, LM Studio or any OpenAI-compatible server. Keys from environment variables only;
  README explains the OpenRouter setup.
- **Voice mode (WIP)**: `stormrider voice` — push-to-talk (F9), local speech recognition with faster-whisper
  (`large-v3-turbo` on an NVIDIA GPU, `small` on CPU), answers spoken with the Windows voice. Extras:
  `stormrider-mcp[voice]`, `stormrider-mcp[voice-gpu]`.
- The hub starts the **widget** automatically (`REFLEX_WIDGET=0` to opt out); the widget runs once per hub.

### Safer
- `type`/`hotkey` take `window=<title|hwnd>`: the hub focuses that window first and refuses (`wrong_window`,
  `window_not_found`) instead of typing into whatever is in front. `reflex_do` passes its plan window to keys.
- Built-in agent: keystrokes only into windows the task names or the agent opened itself; answers are grounded
  (numbers it reports must be on the screen).

### Faster / lighter
- The grounding model now requests an 8k context: Ollama defaulted to 128k on large GPUs, which took **17 GB** of
  VRAM for the 2B model; now **3.2 GB**.
- `reflex_check` matches number formatting to the screen (`1081` vs a German `1.081`).

## 0.3.1 — 2026-12-15
- `stormrider setup`: one command for the local vision models (Ollama grounding model + OmniParser icon detector,
  exported to ONNX locally, never bundled).

## 0.3.0 — 2026-12-15
- First public release: MCP server + local hub (UI tree, local OCR, 2B grounding model, icon detector, 120 Hz
  motor, safety layer), PyPI and the official MCP Registry.
