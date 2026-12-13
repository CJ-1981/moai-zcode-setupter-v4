# MoAI-ADK v4 → ZCode Setupter

A small desktop app (PySide6) that ports **moai-adk v4** (the Rust edition) to
ZCode, for projects where you want to run MoAI's workflow in ZCode instead of
Claude Code.

For moai-adk **v3** (the Go edition) use
[moai-zcode-setupter](https://github.com/CJ-1981/moai-zcode-setupter) — v4 is a
different generation and needs a different port.

## What it does

moai-adk v4 only knows Claude Code as a host: `moai update` writes its skill
into `~/.claude`, and v4 rejects `zcode` as a host in its profile. The parts of
v4 that are not Claude-specific are portable, and this app copies them from the
installed v4 release into a project's `.zcode/` folder:

| From the v4 release | Into the project | ZCode sees |
| --- | --- | --- |
| `skills/moai/` | `.zcode/skills/moai/` | the `moai` skill |
| `agents/<role>.md` (audit, docs, impl, plan, research) | `.zcode/agents/moai-<role>.md` | five subagents |
| the ten routes of `routes.json` | `.zcode/commands/moai/<route>.md` | `/moai:project`, `/moai:plan`, `/moai:run`, … |
| the `moai-workflow` block of `CLAUDE.md` | a marked block in `AGENTS.md` | MoAI's project instructions |

## Use

1. **Install moai-adk v4** yourself, in a terminal (the installer asks
   questions there): `curl -fsSL https://adk.mo.ai.kr/install.sh | sh`.
2. **Put v4 on PATH.** The installer never edits PATH, so a new terminal
   cannot find `moai` until you add this line to `~/.zshenv` (macOS/Linux) and
   open a new terminal:

   ```sh
   export PATH="$HOME/.moai/path:$PATH"
   ```

   The `moai` a terminal finds must be v4: the moai skill checks
   `moai --version` and stops unless the first line ends with `(rust)`.
3. Start this app, choose the project folder, press **Port moai-adk v4 to ZCode**.
4. Open the project in ZCode and run `/moai:project` there. MoAI sets the
   project up and writes its instructions into `CLAUDE.md`.
5. Back in this app, press **Sync AGENTS.md** so ZCode reads those instructions.

A project that still holds a v3 `.moai/` needs one more step: v4 refuses to
write there until you run `moai update` in the project and apply the plan it
shows.

**Update moai-adk** appears when a newer v4 release is installed; it runs the
official installer for that version. Port your projects again afterwards to
pick up the new skill.

## Not ported

These are Claude Code features with no ZCode equivalent: hooks (so write-scope
and read-only enforcement is not active in ZCode), the status line, rules,
output styles, the `moai cc` / `moai glm` launchers, and LSP plugins. The moai
skill text has fallbacks for a host without them.

## Install (macOS)

Download `MoAI-v4-ZCode-Setupter-macos.zip` from the
[latest release](https://github.com/CJ-1981/moai-zcode-setupter-v4/releases/latest),
unzip, and move `MoAI-v4-ZCode-Setupter.app` to `/Applications`. The app is not
notarized, so on first launch right-click → Open.

## Run from source

```bash
uv sync
uv run python main.py
```

Python 3.12+ and [uv](https://docs.astral.sh/uv/).
