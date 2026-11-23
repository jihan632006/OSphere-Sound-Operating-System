# OSphere — Sound Operating System

Control Ubuntu with your voice: speak a sentence, OSphere works out what you
want, turns it into a **validated** Linux command, runs it, and tells you what
happened.

```
🎤 Voice input → 📝 Speech-to-text → 🧠 Intent → 🛡️ Command (allowlist) → ⚙️ Ubuntu → 💬 Feedback
```

Each stage is a separate Python module, so every part can be demoed, tested and
explained on its own — then wired together by `osphere/pipeline.py`.

---

## ملخص سريع (Arabic)

المشروع بيسمع كلامك، يحوّله نص، يفهم النية (Intents ثابتة)، يحوّلها لأمر Ubuntu
من **قائمة مسموحة فقط**، ينفّذه بـ `subprocess` بدون shell، ويرجّع لك رسالة نجاح
أو خطأ. أوامر الملفات محصورة جوّه مجلد `~/OSphere`، والأوامر الخطيرة
(حذف / إغلاق / إعادة تشغيل) بتطلب تأكيد قبل التنفيذ.

```bash
python main.py --demo                     # عرض كامل بدون تنفيذ فعلي
python main.py --text "open firefox"
python main.py                            # وضع الصوت
python main.py --serve --dry-run --open   # لوحة تحكم ويب محلية
```

---

## 1. Requirements

| Component | Needed for |
|---|---|
| Ubuntu 22.04 / 24.04, Python 3.10+ | everything |
| `portaudio19-dev` | microphone capture (`sounddevice`) |
| `faster-whisper` (pip) | offline speech-to-text |
| `xdg-utils` (`xdg-open`) | opening websites |
| `gnome-screenshot` | screenshots |
| `pulseaudio-utils` (`pactl`) | volume control |
| `espeak-ng` (optional) | spoken feedback |

Install the system packages:

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip portaudio19-dev \
                    xdg-utils gnome-screenshot pulseaudio-utils espeak-ng
```

Set up Python:

```bash
git clone <your-repo> osphere && cd osphere
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

The first voice run downloads the Whisper model (the `small` model is ~460 MB);
do it once before the demo so it is not downloading on stage.

The web dashboard (section 3) uses only the Python standard library, so it adds
nothing to `requirements.txt` and works offline.

## 2. Run it

```bash
python main.py                                   # voice loop (Ctrl+C to quit)
python main.py --model base --language en        # faster / forced language
python main.py --text "create a folder called Projects"
python main.py --text "shutdown" --dry-run       # preview only, no execution
python main.py --demo                            # scripted demo, always dry
python main.py --text "volume up" --yes          # auto-confirm
python main.py --list-intents                    # what the system understands
python main.py --text "list files" --json        # machine-readable output

python main.py --serve --dry-run --open          # live dashboard (no installs)
python main.py --serve --port 8888               # live dashboard on another port
```

`--dry-run` prints the exact command it *would* run — perfect for the report and
for running the demo on a machine that isn't Ubuntu.

## 3. Live dashboard

`--serve` starts a local web page that shows the same pipeline working, with no
front-end build step and no extra packages:

```bash
python main.py --serve --dry-run --open   # safe: shows commands, runs nothing
python main.py --serve                    # real execution
```

| In the page | What it shows |
|---|---|
| stage strip | which of the six stages the current sentence reached |
| last heard | the transcript (from typing or from Whisper) |
| last command | intent + slots + exact argv + output |
| history | every turn with timestamp, source and status |
| microphone button | starts/stops the voice loop from the browser |
| confirmation banner | approve or cancel a `DELETE` / power command |

How it works: `POST /api/text` runs the pipeline, and the result is pushed to
the page over Server-Sent Events (`GET /api/events`), so the UI is a *view* of
the real system rather than a separate implementation. Risky commands are not
executed when they are submitted — they are parked with a one-time token and
only run after `POST /api/confirm`, so the confirmation rule survives the move
off the terminal. Tokens expire after two minutes.

Security: the server binds `127.0.0.1` only, rejects requests whose `Host` header
isn't loopback (DNS rebinding), requires same-origin `application/json` POSTs,
caps request bodies at 64 KB, sends `no-store` + a strict CSP, and never sends
CORS headers. `--host 0.0.0.0` is possible for a LAN demo but disables the Host
check — do not use it on a shared network.

## 4. Supported commands

| Say | Intent | Ubuntu command |
|---|---|---|
| "open firefox" / "open terminal" / "open calculator" | `OPEN_APP` | `firefox`, `gnome-terminal`, … |
| "open google.com" / "go to github" | `OPEN_WEBSITE` | `xdg-open <url>` |
| "list files" / "list files in Projects" | `LIST_FILES` | `ls -lh -- <path>` |
| "where am i" | `SHOW_CWD` | `pwd` |
| "what's the date" / "what time is it" | `SHOW_DATE` / `SHOW_TIME` | `date ...` |
| "create a folder called Projects" | `CREATE_FOLDER` | `mkdir -p -- <sandbox>/Projects` |
| "create a file called notes.txt" | `CREATE_FILE` | `touch -- <sandbox>/notes.txt` |
| "delete Projects" | `DELETE` | `rm -r -- <sandbox>/Projects` ⚠️ |
| "disk space" / "system info" / "processes" | `DISK_USAGE` / `SYSTEM_INFO` / `LIST_PROCESSES` | `df -h`, `uname -a`, `ps …` |
| "take a screenshot" | `TAKE_SCREENSHOT` | `gnome-screenshot -f …` |
| "volume up" / "volume down" / "mute" | `VOLUME` | `pactl set-sink-volume …` |
| "lock the screen" | `LOCK_SCREEN` | `loginctl lock-session` |
| "shutdown" / "restart" | `SHUTDOWN` / `REBOOT` | `systemctl poweroff` / `reboot` ⚠️ |

Arabic phrasings work through an alias layer: "افتح المتصفح", "اعمل فولدر اسمه
Projects", "اعرض الملفات", "التاريخ", "اقفل الشاشه", "اطفي الجهاز" …

## 5. Project structure

```
main.py                     launcher (python main.py)
osphere/
  config.py                 all settings, from environment variables
  intents.py                the closed Intent vocabulary
  validators.py             name / path / URL validation (security boundary)
  nlu/
    rules.py                deterministic rules + Arabic aliases
    llm.py                  optional OpenAI-compatible fallback
    classifier.py           rules first, LLM only when unsure
  commands/registry.py      allowlist: Intent + slots -> argv (+ risk level)
  executor.py               subprocess with shell=False, timeout, output capture
  stt/
    recorder.py             microphone + voice-activity detection
    whisper_engine.py       faster-whisper transcription
  feedback.py               success/failure messages, optional espeak-ng
  pipeline.py               wires stages 1→6 together
  cli.py                    command line interface
  web/
    dashboard.py            dashboard controller (deferred confirmations, voice)
    hub.py                  bounded turn history + SSE fan-out
    server.py               stdlib HTTP server, JSON API, loopback-only
    dashboard.html          the page (single file, no build, no CDN)
tests/                      pytest suite (rules, validators, registry, executor, pipeline, dashboard)
```

## 6. Security model

The report's security requirements are enforced in code, not just documented:

1. **No shell.** `subprocess.run(argv, shell=False)` — arguments are a list, so
   `;`, `$()`, `|` and backticks are inert.
2. **Allowlist only.** `Intent` is a closed enum and `commands/registry.py` maps
   each intent to exactly one argv. An LLM can choose an intent, never a command.
3. **Slots are validated twice.** Names reject `/`, `..`, leading `-`, `;`,
   `$`, quotes and 60+ character names; URLs must be `http(s)`.
4. **Sandbox.** Every filesystem path resolves inside `OSPHERE_SANDBOX`
   (default `~/OSphere`), including through symlinks.
5. **Confirmation.** `DELETE`, `SHUTDOWN` and `REBOOT` carry a risk level and
   ask before running (`--yes` for demos). No `sudo` is ever invoked.
6. **Bounded execution.** A timeout kills hung commands and output is truncated.
7. **The dashboard is not a back door.** Loopback bind, Host check, same-origin
   JSON only, and risky commands still need an explicit approve click.

## 7. Optional LLM fallback

Rules handle the common phrasings offline. For unusual sentences you can enable
an OpenAI-compatible endpoint:

```bash
export OSPHERE_LLM=1
export OSPHERE_LLM_API_KEY=sk-...
export OSPHERE_LLM_MODEL=gpt-4o-mini        # or gemini-*, llama-*, …
# export OSPHERE_LLM_BASE_URL=http://localhost:11434/v1   # e.g. Ollama
```

The model receives the intent list and must answer with JSON
(`{"intent": …, "slots": {…}}`). Unknown intents and invalid slots are rejected
by the same validators as the rule path. If anything fails, the rules win.

## 8. Tests

```bash
pip install -r requirements-dev.txt
python -m pytest            # 134 tests
```

The suite covers intent mapping (English + Arabic), name extraction with casing,
path-traversal and injection rejection, argv shapes, risk levels, `shell=False`,
dry runs, output truncation, the full pipeline including cancellation, and the
dashboard: confirmation tokens/expiry, the voice loop, real HTTP round-trips,
the SSE stream, CSP/Host/Origin rejection.

## 9. Adding a new command

1. Add the intent to `osphere/intents.py`.
2. Add patterns + slot extraction in `osphere/nlu/rules.py`.
3. Add the argv builder and risk level in `osphere/commands/registry.py`.
4. Add a test in `tests/test_registry.py` and `tests/test_rules.py`.

Nothing else needs to change: the executor, feedback and CLI pick it up.

## 10. Mapping to the project plan

| Report stage | Module | Owner |
|---|---|---|
| 1. Voice input | `stt/recorder.py` | Basmala |
| 2. Speech-to-text | `stt/whisper_engine.py` | Basmala |
| 3. Intent understanding | `nlu/` | Asmaa |
| 4. Command processing | `commands/registry.py` | Ahmed Mohamed |
| 5. Execution | `executor.py` | Ahmed Mohamed |
| 6. Integration | `pipeline.py`, `cli.py`, `web/` | Rana |
| Security | `validators.py`, registry risk levels, confirmations | Jihan |
| Testing & docs | `tests/`, this README | Ahmed Abdelfattah |
| Demo | `--demo` script | Jana Mohamed |

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `PortAudioError` / no microphone | install `portaudio19-dev`, check `arecord -l`, allow mic access in VM settings |
| First run seems frozen | it is downloading the Whisper model; or use `--model base` |
| Arabic not recognised | `--language ar` (Whisper auto-detect needs a couple of seconds of speech) |
| `pactl: command not found` | `sudo apt install pulseaudio-utils` |
| Screenshot fails on Wayland | `gnome-screenshot` needs X11; use `--dry-run` on Wayland or install `grim` support later |
| Commands blocked off Ubuntu | expected: execution is Linux-only, use `--dry-run` |
| `Could not start the dashboard on ...` | port busy: `--port 8888`, or `--port 0` to pick a free one |
| Dashboard page never updates | the server must stay running; the page reconnects automatically, or check the `--serve` terminal for errors |
| `403 Cross-origin` in the browser | open the page from the printed URL, not a copied `file://` copy |

## 12. Known limitations

- Real execution and microphone capture were verified by design and tests on a
  non-Linux host; run the voice demo once on the actual Ubuntu machine before
  presenting.
- Volume control assumes PulseAudio/PipeWire (`pactl`).
- Intent coverage is deliberately small and allowlisted; extend it through the
  four steps in section 9.
- The dashboard speaks HTTP/1.1 without TLS on loopback; it is a local demo
  surface, not a multi-user service.
