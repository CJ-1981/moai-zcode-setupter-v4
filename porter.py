"""Port moai-adk v4 (the Rust edition) to ZCode.

v4 has no `moai init` and knows only Claude Code as a host: its installer puts
one `moai` skill and five base agents on disk, and `moai update` writes them
into `~/.claude`. This module copies the agent-neutral parts of the installed
release into a project's `.zcode/` layout:

  skills/moai            -> .zcode/skills/moai            (copied unchanged)
  agents/<role>.md       -> .zcode/agents/moai-<role>.md  (frontmatter rendered)
  routes.json            -> .zcode/commands/moai/<route>.md  (/moai:<route>)
  CLAUDE.md managed block-> AGENTS.md (marked block, text outside untouched)

Hooks, the status line and the launcher are Claude Code only and are not ported.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

SETUPTER_VERSION = "0.1.2"
MOAI_REPO_SLUG = "modu-ai/moai-adk"
MOAI_RAW_BASE = f"https://raw.githubusercontent.com/{MOAI_REPO_SLUG}"
_V4_TAG_RE = re.compile(r"^moai-adk-v(\d+\.\d+\.\d+)$")

# ZCode locations (workspace scope).
ZCODE_SKILL_DIR = os.path.join(".zcode", "skills", "moai")
ZCODE_AGENTS_DIR = os.path.join(".zcode", "agents")
ZCODE_COMMANDS_DIR = os.path.join(".zcode", "commands", "moai")

# The block v4 manages inside CLAUDE.md (AGENTS_SECTION in moai's src/agents.rs).
_BLOCK_BEGIN = re.compile(r"<!--\s*moai:managed:begin\s+id=moai-workflow\s*-->")
_BLOCK_END = re.compile(r"<!--\s*moai:managed:end\s+id=moai-workflow\s*-->")
# The block this setupter owns inside AGENTS.md.
AGENTS_BEGIN = "<!-- moai-zcode:begin id=moai-workflow -->"
AGENTS_END = "<!-- moai-zcode:end id=moai-workflow -->"
AGENTS_NOTE = (
    "<!-- Managed by MoAI v4 ZCode Setupter: a copy of the `moai-workflow` block of "
    "CLAUDE.md, which ZCode does not read. Edit it there, then press 'Sync AGENTS.md'. -->\n"
)

_EXE = ".exe" if os.name == "nt" else ""


@dataclass
class SetupReport:
    target: str
    steps: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    agents: list = field(default_factory=list)
    commands: list = field(default_factory=list)
    changed: bool = False

    def log(self, msg: str) -> None:
        self.steps.append(msg)


def _run(cmd: list[str], timeout: int = 60, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)


def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", v)[:3])


# ---------------------------------------------------------------------------
# Locate moai-adk v4
# ---------------------------------------------------------------------------


def _rust_version(path: str) -> str | None:
    """Version of a v4 binary (`moai <version> (rust)` first line), else None."""
    if not (path and os.path.isfile(path)):
        return None
    try:
        proc = _run([path, "--version"], timeout=30)
    except Exception:
        return None
    first = (proc.stdout + proc.stderr).strip().splitlines()
    if not first or not first[0].rstrip().endswith("(rust)"):
        return None
    m = re.search(r"(\d+\.\d+\.\d+)", first[0])
    return m.group(1) if m else None


def _state_home(candidates: list[str]) -> str:
    """`home_state_root` as the v4 binary names it (fallback ~/.moai)."""
    for path in candidates:
        if not path:
            continue
        try:
            proc = _run([path, "install-inspect"], timeout=30)
        except Exception:
            continue
        m = re.search(r'"home_state_root"\s*:\s*"([^"\\]+)"', proc.stdout)
        if m and os.path.isabs(m.group(1)):
            return m.group(1)
    return os.path.expanduser("~/.moai")


def _newest_binaries(home: str) -> list[str]:
    """`moai` binaries in `<home>/versions/*/bin`, newest version first."""
    return sorted(
        glob.glob(os.path.join(home, "versions", "*", "bin", f"moai{_EXE}")),
        key=lambda p: _version_tuple(os.path.basename(os.path.dirname(os.path.dirname(p)))),
        reverse=True,
    )


def locate_moai_v4() -> tuple[str | None, str | None]:
    """Return (version, binary path) of the moai-adk v4 binary, or (None, None).

    The version folder and its link are checked explicitly because a GUI app
    launched from Finder gets a minimal PATH. The state home is asked from a
    binary itself (it need not be ~/.moai); a binary in the default location
    is used to find it.
    """
    on_path = shutil.which("moai")
    default_home = os.path.expanduser("~/.moai")
    home = _state_home([p for p in [on_path] + _newest_binaries(default_home) if p])
    candidates = ([on_path] if on_path else [])
    candidates += [os.path.join(home, "path", f"moai{_EXE}")] + _newest_binaries(home)
    for path in candidates:
        version = _rust_version(path)
        if version:
            return version, path
    return None, None


def moai_on_path() -> tuple[str | None, str | None]:
    """(path, v4 version) of the `moai` a new terminal finds; version None when
    it is not v4.

    Asked from the user's login shell, because a GUI app launched from Finder
    gets a minimal PATH of its own and ZCode sessions start from the profile.
    """
    if os.name == "nt":
        path = shutil.which("moai")
        return path, _rust_version(path or "")
    shell = os.environ.get("SHELL") or "/bin/sh"
    try:
        proc = _run([shell, "-lic", "command -v moai"], timeout=30)
    except Exception:
        path = shutil.which("moai")
        return path, _rust_version(path or "")
    found = [ln.strip() for ln in proc.stdout.splitlines() if os.path.isabs(ln.strip())]
    path = found[-1] if proc.returncode == 0 and found else None
    return path, _rust_version(path or "")


def _path_warning() -> str:
    """What is wrong with `moai` on PATH, or '' when a terminal finds v4."""
    path, version = moai_on_path()
    if version:
        return ""
    if path is None:
        return (
            "The `moai` command is not on PATH: no terminal can find it, and the "
            "moai skill stops when `moai --version` fails. v4's installer never "
            "edits PATH. Add this line to ~/.zshenv (macOS/Linux) and open a new "
            "terminal:\n    export PATH=\"$HOME/.moai/path:$PATH\""
        )
    return (
        f"The `moai` command a terminal finds is not v4 ({path}). The moai skill "
        "checks `moai --version` and stops unless its first line ends with "
        "'(rust)': put v4 first on PATH before using the skill in ZCode."
    )


def package_root(binary: str) -> str | None:
    """Installed version folder holding `skills/moai` and `agents`.

    `binary` may be the link in `<state home>/path/`, which is followed.
    """
    real = os.path.realpath(binary)
    parents = [os.path.dirname(os.path.dirname(real)), os.path.dirname(real)]
    for root in parents:
        if os.path.isfile(os.path.join(root, "skills", "moai", "SKILL.md")):
            return root
    return None


# ---------------------------------------------------------------------------
# Latest release / installer
# ---------------------------------------------------------------------------


def get_latest_moai_v4_version() -> str | None:
    """Newest stable `moai-adk-v<x.y.z>` release (None if unreachable).

    Read from the release list: /releases/latest is kept on the Go edition.
    """
    import urllib.request

    req = urllib.request.Request(
        f"https://api.github.com/repos/{MOAI_REPO_SLUG}/releases?per_page=30",
        headers={"User-Agent": "moai-zcode-setupter-v4"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            releases = json.load(resp)
    except Exception:
        return None
    tags = [
        _V4_TAG_RE.match(r.get("tag_name", "")).group(1) for r in releases
        if _V4_TAG_RE.match(r.get("tag_name", ""))
        and not r.get("draft") and not r.get("prerelease")
    ]
    if not tags:
        return None
    return max(tags, key=_version_tuple)


def moai_v4_install_cmd(version: str) -> list[str]:
    """Command that runs the v4 installer for `version`.

    The installer is the one shipped in that release's tag: the `v4` branch is
    frozen at the first v4 release and carries an older script.
    Without a terminal the installer only places the binary and its link: it
    asks its questions (move a v3 aside, write into Claude Code) at a terminal.
    On Windows the script is saved first so it can take `--version`.
    """
    base = f"{MOAI_RAW_BASE}/moai-adk-v{version}/install"
    if os.name == "nt":
        import urllib.request

        req = urllib.request.Request(
            f"{base}/install.ps1", headers={"User-Agent": "moai-zcode-setupter-v4"}
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            script = resp.read()
        fd, path = tempfile.mkstemp(suffix=".ps1")
        with os.fdopen(fd, "wb") as f:
            f.write(script)
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", path, "--version", version]
    return ["bash", "-c",
            f"curl -fsSL {base}/install.sh | bash -s -- --version {version}"]


def install_or_update_moai(report: SetupReport) -> bool:
    """Install (or update to) the newest v4 release. Returns True on success."""
    version = get_latest_moai_v4_version()
    if not version:
        report.warnings.append("Could not read the moai-adk release list; nothing was installed.")
        return False
    before, _ = locate_moai_v4()
    report.log(f"Installing moai-adk v4 ({version}; currently: {before or 'not installed'}) ...")
    try:
        proc = _run(moai_v4_install_cmd(version), timeout=600)
    except Exception as exc:
        report.warnings.append(f"Installer failed to run: {exc}")
        return False
    out = (proc.stdout + proc.stderr).strip()
    if out:
        report.log(f"installer output (tail):\n{out[-1500:]}")
    after, _ = locate_moai_v4()
    if not after:
        report.warnings.append(
            "Installer finished but no v4 moai binary was detected afterwards. "
            "Open a new terminal so PATH refreshes, or install it yourself with "
            "curl -fsSL https://adk.mo.ai.kr/install.sh | sh"
        )
        return False
    if _version_tuple(after) < _version_tuple(version):
        report.warnings.append(f"moai-adk is v{after} after the install; expected v{version}.")
        return False
    report.log(f"moai-adk now: {after}")
    return True


# ---------------------------------------------------------------------------
# Port a project
# ---------------------------------------------------------------------------


def _split_agent(text: str) -> tuple[dict[str, str], str]:
    """(flat frontmatter values, body) of a moai `agents/<role>.md` file."""
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        raise ValueError("no frontmatter")
    values: dict[str, str] = {}
    for line in m.group(1).splitlines():
        km = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", line)
        if km:
            values[km.group(1)] = km.group(2).strip()
    return values, m.group(2)


def render_agent(text: str) -> str:
    """ZCode subagent file for a moai base agent.

    Mirrors moai's own `render_claude`: `disallowedTools` for read-only roles
    and the read-first line built from `reads`. ZCode's agent frontmatter is
    read with camelCase keys; `model`/`effort` are Claude names and are left
    out, so the agent runs on the session's model.
    """
    fm, body = _split_agent(text)
    # ZCode's reader treats ` #` as the start of a comment and strips quotes
    # without unescaping, so neither can appear in the description.
    description = re.sub(r"\s#", " ", fm.get("description", "")).replace('"', "'")
    lines = ["---", f"name: {fm.get('name', '')}", f'description: "{description}"']
    if fm.get("readonly", "").lower() == "true":
        lines.append("disallowedTools: [Write, Edit, NotebookEdit]")
    lines.append("---")
    reads = [r.strip() for r in fm.get("reads", "").split(",") if r.strip()]
    if reads:
        lines += ["", "Read first, from the `moai` skill package: "
                  + ", ".join(f"`references/{r}.md`" for r in reads)
                  + ". Read no other internal reference."]
    return "\n".join(lines).rstrip("\n") + "\n\n" + body.lstrip("\n")


def _command_text(route: str) -> str:
    word = route.lower()
    return (
        "---\n"
        f"description: MoAI {route} route: run the `moai` skill for a {word} request.\n"
        "argument-hint: [request]\n"
        "skills: moai\n"
        "---\n\n"
        f"Use the `moai` skill for this request: `{word} $ARGUMENTS`. Follow the skill's "
        "start order and load the workflow its route table names for "
        f"{route} (`workflows/{word}.md`). The arguments are the request text of that "
        "route; they never skip a step of it.\n"
    )


def port_project(target: str, report: SetupReport) -> bool:
    """Copy the installed v4 skill, agents and routes into `<target>/.zcode`."""
    if not os.path.isdir(target):
        raise NotADirectoryError(target)
    if not os.path.exists(os.path.join(target, ".git")):
        report.warnings.append("Target is not a git repository root (no .git found).")
    version, binary = locate_moai_v4()
    if not binary:
        report.warnings.append(
            "moai-adk v4 is not installed. Install it first (a terminal is needed for "
            "the installer's questions): curl -fsSL https://adk.mo.ai.kr/install.sh | sh"
        )
        return False
    report.log(f"Found moai-adk v4 ({version}) at {binary}")
    warning = _path_warning()
    if warning:
        report.warnings.append(warning)
    root = package_root(binary)
    if not root:
        report.warnings.append(
            f"No skill package (skills/moai/SKILL.md) beside the binary {binary}; "
            "nothing was ported."
        )
        return False

    skill_src = os.path.join(root, "skills", "moai")
    skill_dst = os.path.join(target, *ZCODE_SKILL_DIR.split("/"))
    if os.path.isdir(skill_dst):
        shutil.rmtree(skill_dst)  # ours: mirror the installed package exactly
    shutil.copytree(skill_src, skill_dst)
    report.log(f"Copied the `moai` skill to {ZCODE_SKILL_DIR}")

    agents_src = os.path.join(root, "agents")
    agents_dst = os.path.join(target, *ZCODE_AGENTS_DIR.split("/"))
    os.makedirs(agents_dst, exist_ok=True)
    for path in sorted(glob.glob(os.path.join(agents_src, "*.md"))):
        with open(path, encoding="utf-8") as f:
            rendered = render_agent(f.read())
        m = re.search(r"^name:\s*(\S+)$", rendered, re.M)
        if not m:
            report.warnings.append(f"Skipped agent without a name: {os.path.basename(path)}")
            continue
        with open(os.path.join(agents_dst, f"{m.group(1)}.md"), "w", encoding="utf-8") as f:
            f.write(rendered)
        report.agents.append(m.group(1))
    report.log(f"Rendered {len(report.agents)} base agents to {ZCODE_AGENTS_DIR}: "
               + ", ".join(report.agents))

    with open(os.path.join(skill_dst, "references", "routes.json"), encoding="utf-8") as f:
        routes = json.load(f)["routes"]
    cmds_dst = os.path.join(target, *ZCODE_COMMANDS_DIR.split("/"))
    os.makedirs(cmds_dst, exist_ok=True)
    for route in routes:
        with open(os.path.join(cmds_dst, f"{route.lower()}.md"), "w", encoding="utf-8") as f:
            f.write(_command_text(route))
        report.commands.append(f"/moai:{route.lower()}")
    report.log(f"Added {len(report.commands)} commands to {ZCODE_COMMANDS_DIR}: "
               + ", ".join(report.commands))

    skills_root = os.path.dirname(skill_dst)
    legacy = sorted(
        n for n in os.listdir(skills_root)
        if n.startswith("moai-") and os.path.isdir(os.path.join(skills_root, n))
    )
    if legacy:
        report.warnings.append(
            f"This project still holds {len(legacy)} skill(s) ported by the v3 setupter "
            f"(e.g. {', '.join(legacy[:3])}). They belong to moai-adk v3 and were left "
            "in place; remove them if this project no longer uses v3."
        )
    marker = os.path.join(target, ".moai", "moai.json")
    if os.path.isdir(os.path.join(target, ".moai")) and not os.path.isfile(marker):
        report.warnings.append(
            "This project holds a v3 `.moai/` folder (no v4 marker file). v4 refuses "
            "to write there until its `.moai/` is moved: run `moai update` in the "
            "project and read the plan it shows."
        )
    sync_agents_md(target, report)
    report.changed = True
    return True


# ---------------------------------------------------------------------------
# AGENTS.md
# ---------------------------------------------------------------------------


def _managed_block(claude_md: str) -> str | None:
    """Text between v4's `moai-workflow` markers of CLAUDE.md, markers included."""
    begin = _BLOCK_BEGIN.search(claude_md)
    if not begin:
        return None
    end = _BLOCK_END.search(claude_md, begin.end())
    if not end:
        return None
    return claude_md[begin.start():end.end()].strip("\n")


def _splice(text: str, block: str) -> str:
    """Put `block` between the setupter's markers of AGENTS.md, adding them if absent."""
    pattern = re.compile(
        re.escape(AGENTS_BEGIN) + r".*?" + re.escape(AGENTS_END), re.S)
    if pattern.search(text):
        return pattern.sub(lambda _m: block, text)
    head = AGENTS_NOTE + block + "\n"
    if not text.strip():
        return head
    return head + "\n" + text


def sync_agents_md(target: str, report: SetupReport) -> bool:
    """Copy CLAUDE.md's managed moai block into AGENTS.md for ZCode.

    Only the block between the setupter's own markers is replaced; text the
    project wrote in AGENTS.md is never touched.
    """
    claude = os.path.join(target, "CLAUDE.md")
    agents = os.path.join(target, "AGENTS.md")
    if not os.path.isfile(claude):
        report.log("No CLAUDE.md in this project; AGENTS.md left as is.")
        report.warnings.append(
            "CLAUDE.md has no moai block yet. Run `/moai:project` in a ZCode "
            "session first, then press 'Sync AGENTS.md'."
        )
        return False
    with open(claude, encoding="utf-8") as f:
        block = _managed_block(f.read())
    if not block:
        report.log("CLAUDE.md holds no `moai-workflow` block; AGENTS.md left as is.")
        report.warnings.append(
            "CLAUDE.md has no moai block yet. Run `/moai:project` in a ZCode "
            "session first, then press 'Sync AGENTS.md'."
        )
        return False
    # moai reads AGENTS.md and looks for its own markers there: the copy must
    # not carry them.
    block = _BLOCK_BEGIN.sub("<!-- moai-workflow (copied from CLAUDE.md) -->", block)
    block = _BLOCK_END.sub("<!-- end of moai-workflow -->", block)
    current = ""
    if os.path.isfile(agents):
        with open(agents, encoding="utf-8") as f:
            current = f.read()
    with open(agents, "w", encoding="utf-8") as f:
        f.write(_splice(current, AGENTS_BEGIN + "\n" + block + "\n" + AGENTS_END))
    report.log("Synced the `moai-workflow` block of CLAUDE.md into AGENTS.md")
    report.changed = True
    return True


# ---------------------------------------------------------------------------
# Self-update of this app
# ---------------------------------------------------------------------------

SETUPTER_REPO = "CJ-1981/moai-zcode-setupter-v4"


def get_latest_setupter_version() -> str | None:
    """Latest setupter release tag from the GitHub API (None if unreachable)."""
    import urllib.request

    url = f"https://api.github.com/repos/{SETUPTER_REPO}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": "moai-zcode-setupter-v4"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            tag = json.load(resp).get("tag_name", "")
    except Exception:
        return None
    m = re.search(r"v?(\d+\.\d+(?:\.\d+)?)\s*$", tag.strip())
    return m.group(1) if m else None


def download_setupter_update(report: SetupReport) -> str | None:
    """Download the latest setupter release archive to ~/Downloads.

    Returns the saved path (the user replaces the installed app manually —
    a running app cannot safely overwrite itself).
    """
    import urllib.request

    asset = (
        "MoAI-v4-ZCode-Setupter-windows.zip"
        if os.name == "nt"
        else "MoAI-v4-ZCode-Setupter-macos.zip"
    )
    url = f"https://github.com/{SETUPTER_REPO}/releases/latest/download/{asset}"
    dst = os.path.expanduser(f"~/Downloads/{asset}")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "moai-zcode-setupter-v4"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(dst, "wb") as f:
            shutil.copyfileobj(resp, f, 1 << 16)
    except Exception as exc:
        report.warnings.append(f"Download failed: {exc}")
        return None
    report.log(f"Downloaded the latest setupter to {dst}")
    report.log("Quit this app, replace the installed copy with the downloaded one, and relaunch.")
    return dst


if __name__ == "__main__":
    version, binary = locate_moai_v4()
    print(f"moai-adk v4: {version or 'not found'} {binary or ''}")
