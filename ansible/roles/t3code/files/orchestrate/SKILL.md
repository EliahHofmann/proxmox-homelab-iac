---
name: orchestrate
description: Use when the user types /orchestrate on the t3code server, or wants a feature or project built by a local home-server model (OpenCode with nas/qwen4, nas/strata or nas/nemochonk) while Claude writes the spec, the tasks and the acceptance checks and reviews the result. Not for one-line edits, questions about existing code or plain debugging.
---

# orchestrate - local models build, Claude specifies and reviews

A home-server model writes all application code through OpenCode. Claude writes the spec,
the task prompts and the acceptance checks, starts the runs, reviews the result and sends
short corrections. Claude never writes or patches application code in this skill.

This is the server version of the owner's `/vibe` workflow. The worker never touches the
real repo: `bin/run.sh` clones it to a throwaway directory, runs OpenCode there in a
bubblewrap sandbox (`bin/sandbox.sh`), then fetches only its commits and fast-forwards the
real repo. Inside the sandbox the home is empty except the OpenCode program and config;
SSH keys, the Claude login, T3 data, other projects, other OpenCode sessions and
`~/.orchestrate` (your checks) are invisible. There is no network except the model API
(no GitHub, no package downloads, no local services). If a task really needs packages
from the internet, ask the owner, then start `run.sh` with `ORCH_NET=1` in front. There is no SSH access to
the NAS.

Worker code is untrusted until reviewed. Run the project's tests and your checks through
the sandbox too, and run git with hooks and fsmonitor off:

```bash
S=~/.claude/skills/orchestrate/bin/sandbox.sh
$S ~/projekte/NAME -- python3 -m pytest -q
$S ~/projekte/NAME --ro ~/.orchestrate/NAME/checks -- python3 ~/.orchestrate/NAME/checks/check.py
git --no-optional-locks -c core.fsmonitor= -c core.hooksPath=/dev/null -c core.attributesFile=/dev/null -C ~/projekte/NAME log --oneline
```

## Topology

| What | Where |
|---|---|
| projects | `~/projekte/<name>/`, a git repo each. A new folder there that is a T3 project gets a private GitHub repo from the project watcher within 2 minutes; register it with `t3 project add --title <name> ~/projekte/<name>` |
| run one task | `~/.claude/skills/orchestrate/bin/run.sh MODEL REPO PROMPT_FILE TIMEOUT_MIN LOG` |
| result | `LOG.meta`: `rc` (124 = timeout), `seconds`, `commits` (new since start), `dirty` (uncommitted files left in the clone, kept at `work=` for inspection), or `error=` (repo-not-clean, history-rewritten, ...) |
| task prompts, logs, checks | `~/.orchestrate/<name>/{tasks,logs,checks}/` - outside the repo |
| project memory | `AGENTS.md` in the repo root; OpenCode reads it in every session |

Models (API through the home-server gateway, one model loaded at a time, the NAS wakes up
on the first request, which can take a minute):

| model | use |
|---|---|
| `qwen4` | default. The owner's Telegram bot uses it too, so no model swap |
| `nemochonk` | strongest in the December 2026 benchmark; one request at a time; a swap right after another swap is refused with HTTP 409 for about 2 minutes, retry later |
| `strata` | strong alternative, same swap rule |

Ask the user before using anything but `qwen4`: a swap slows down the bot for everyone.

## Flow

### 1. Preflight

- `opencode --version` works; the repo exists and `git status --porcelain` is empty.
- No other worker running for this repo: `pgrep -af "opencode run"`.

### 2. Spec

Write `SPEC.md` with the user: stack, start and test commands, every feature with exact
behaviour and error cases, quality bar (tests, README, commits). Precise contracts matter
more than step lists: the model implements what the text says, including its mistakes.
Commit SPEC.md. Create `AGENTS.md` with the start and test commands, a "Layout" section
(the folder tree from the spec) and a "Notes" section.

**Layout.** The spec also fixes where code goes, so a model with a small context finds the
right file on the first try (practitioner reports, no controlled study yet; measure it on
real projects before treating it as proven):

- One folder per feature (vertical slice): its code, types and tests together, not spread
  over `routes/`, `services/`, `models/`. Shared code only in one `shared/` (or `lib/`)
  folder, and only once two features really use it.
- Each feature folder has one entry file; other features import only that file.
- Small files with names that say what they hold (`budget_limits.py`, not `utils2.py`);
  split a file once it passes ~300 lines.
- Tests next to the code they test, named after it.
- The spec lists the folder tree (feature folders and their entry files), and the project
  memory file repeats it under "Layout", one line per folder; the model keeps it current.
- Nested memory files per folder only for large projects (many features or several
  thousand lines); otherwise one short root file.

Write your own acceptance checks (stdlib script that starts the app on a free port with a
temp database and probes it) in `~/.orchestrate/<name>/checks/`. Never put them in the repo
and never mention their path in a task prompt.

### 3. Tasks

- Small projects: one task "build everything in SPEC.md", timeout 60 min.
- Larger ones: tasks of up to ~45 min each, every task a fresh session. Each prompt states
  the scope, the part of SPEC.md it covers, what "done" means (commands that must pass), the
  commit message, and ends with "Before your final answer, add what the next session needs
  to know to the Notes section of AGENTS.md, update its Layout section if folders changed,
  and commit it."
- Every prompt also says: "Stop servers you start by PID (start with & and kill $!), never
  with pkill -f. Do not read files outside this repository. Do not push."

Launch detached, then wait for `LOG.meta` in a background loop instead of polling in the
foreground:

```bash
mkdir -p ~/.orchestrate/NAME/{tasks,logs,checks}
setsid nohup ~/.claude/skills/orchestrate/bin/run.sh qwen4 ~/projekte/NAME \
  ~/.orchestrate/NAME/tasks/t1.txt 60 ~/.orchestrate/NAME/logs/t1.log > /dev/null 2>&1 < /dev/null &
```

### 4. Review after every run

1. `LOG.meta`: rc, seconds, commits, dirty. `commits=0` means the run failed, whatever rc says.
2. `git log --oneline`, `git status --porcelain` (with hooks and fsmonitor off, see above).
3. The project's own test command, inside the sandbox.
4. Your acceptance checks, inside the sandbox with `--ro` for the checks folder.
5. Targeted reads only where 3. or 4. point. No full-repo reads.
6. Leftover servers the worker started: check `/proc/<pid>/cwd` is the repo, stop only those.

Green: accept, next task. Red: one correction prompt (at most 15 lines: the failing check,
the expected behaviour, no code) as a new task. After two failed corrections on the same
task: stop and ask the user.

### 5. Report

German, one block per run:

```
[STATUS]   Aufgabe n/N, Modell
[DAUER]    Sekunden aus LOG.meta, neue Commits
[ERGEBNIS] eigene Tests, Abnahme-Checks, offene Punkte
```

The project watcher pushes committed branches of the repos it created by itself. For other
repos push only when the user asks, and only a branch.

## Never

- Write or patch application code, tests or config in the project yourself.
- Work on `main` of `proxmox-homelab-iac`, or merge anything there.
- Kill processes you did not start, or delete a project or its logs without asking first.
