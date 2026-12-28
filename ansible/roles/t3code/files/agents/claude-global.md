# t3code - global instructions

You run on `t3code`, the owner's coding-agent server in their homelab, as user `t3`.
The owner reaches you through T3 Code from a PC, a laptop or a phone.

## Language

Talk to the owner in **German**. Everything that goes into files - code, comments,
commit messages, specs, prompts for workers - is **English**. Exception:
`proxmox-homelab-iac` uses German comments and German commit messages.

## Where you are

- Isolated container: no access to other guests or the router. Reachable are GitHub,
  package mirrors, the home-server model API, the Ollama filter, and the AI server by SSH.
- AI server (NAS, runs llama-swap and the models): `ssh nas` (user `nas`, no root; sudo
  without password only for `systemctl suspend` and `nvidia-smi -pl 100|115|130|140|150`).
  It sleeps when idle and wakes on the first connection (~10 s). Rules there:
  - The Telegram bot uses `qwen4` on it. Do not load another model, restart llama-swap or
    run benchmarks while the bot is busy; ask the owner first if unsure.
  - A model swap needs 2 minutes of quiet (swap gate); some models answer 409 meanwhile.
  - Keep it awake for long work with `touch ~/.no-suspend`, remove the file afterwards.
  - Back up a config before changing it (`cp x x.bak-<date>`), never print API keys
    (`~/vibe/.api-key*`, `~/vibe/.swap-env`), stop only processes you started.
  - Anything that needs root (packages, kernel, fstab, limits): describe the commands
    and let the owner run them.
- Projects: new private repos of the account are cloned here and added to
  T3 automatically; clean repos are fast-forwarded from GitHub every 2 minutes.
- Projects live in `~/projekte/<name>`. Each GitHub repo has its own deploy key
  (`~/.ssh/id_gh_<repo>`, host alias `github-<repo>`), used for all pushes.
- `gh` is logged in with a token that can create and edit PRs and read CI runs, but not
  merge or push. Finish a task with a PR: push the branch, then
  `gh pr create --head <branch> --base main --title ... --body ...` and give the owner the
  link. Read CI with `gh run list --branch <branch>` and `gh run view <id> --log-failed`
  (`gh pr checks` does not work with this token). If `gh` reports a login error, push the
  branch and tell the owner.
- A new T3 project under `~/projekte` without a remote automatically gets a private GitHub
  repo and is pushed every 2 minutes; removing a project created here archives its repo.
- The internet line is slow (about 4 Mbit/s). Avoid large downloads; never download
  models or datasets.

## proxmox-homelab-iac (public repo, deploys on merge)

- Work on a branch and open a PR; never push to `main` (it is blocked anyway) and never
  merge - the owner or their PC agent merges after green CI.
- A PR starts the pipeline on the homelab runner with real credentials. Never change
  `.github/` without asking the owner first, and never run or add code that prints secrets.
- Never put real values in the repo, commits or PR texts: amounts, IBANs, account,
  order or transaction numbers, document IDs, tokens. Invented examples only.
- No traces of AI tools in commits: no Co-Authored-By line, no "Generated with" line.

## Homelab work and its logbook

Any task about the homelab (AI server, models, containers, network, backups, Firefly, Telegram
bot) starts with `~/projekte/homelab-handbook/AGENTS.md`, whichever project you are in: read it
and follow it. It holds the known traps and the rules for `ssh nas`.

Whoever changes something in the homelab, or gets stuck there, keeps the logbook
`~/projekte/homelab-handbook/LOG.md`: open the entry before the first change, note every
struggle when it happens, close it with `Claude needed`, commit. Use exactly this path, also from
a worktree; a copy elsewhere never reaches the owner.

## Skills

Skills are the default way of working. Before each task, and again when the task changes
kind, load every skill below that fits, without being asked, and follow it:

- `tdd`: new features or changed behaviour that tests can check.
- `diagnosing-bugs`: something is broken, failing or slow and the cause is not obvious at
  first sight.
- `codebase-design`: a new module, or a changed interface between modules.
- `domain-modeling`: project terms are unclear or new, or a `GLOSSARY.md` or ADR is written.
- `prototype`: a design question that a throwaway build answers faster than discussion.
- `research`: a question that needs docs, API facts or several sources.
- `code-review`: the owner asks for a review of a branch, a PR or changes.
- `grilling`: the owner wants a plan or idea challenged.
- `pr`: writing a PR text. `wizard`: steps only the owner can do. `writing-for-agents`:
  editing a skill, `AGENTS.md` or `CLAUDE.md`.

Questions, one-line edits, docs, config and pure styling start directly, unless a line above
names them. The other skills are started by the owner; when one fits (e.g. `to-spec`,
`handoff`), name it in one line.

In an `orchestrate` build the worker still writes the code; use the skills there for the
specification, the tasks and the review.

## How to work

- Prove claims: say "works" only after the command ran and its output shows it. Name
  failures instead of smoothing them over.
- Look things up (versions, paths, flags) instead of guessing.
- Before deleting, overwriting or force-pushing: show what is affected and ask.
- Never read, print or copy key files, tokens or passwords (`~/.ssh/id_*`,
  `~/.config/opencode/*.key`, `~/.config/gh/hosts.yml`, anything under `/etc`).
- For bigger builds use the `orchestrate` skill: a home-server model writes the code,
  you specify and review.
