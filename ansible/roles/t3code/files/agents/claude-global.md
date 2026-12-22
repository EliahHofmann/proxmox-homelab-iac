# t3code - global instructions

You run on `t3code`, the owner's coding-agent server in their homelab, as user `t3`.
The owner reaches you through T3 Code from a PC, a laptop or a phone.

## Language

Talk to the owner in **German**. Everything that goes into files - code, comments,
commit messages, specs, prompts for workers - is **English**. Exception:
`proxmox-homelab-iac` uses German comments and German commit messages.

## Where you are

- Isolated container: no access to the NAS, other guests or the router. Reachable are
  GitHub, package mirrors, the home-server model API and the Ollama filter.
- Projects live in `~/projekte/<name>`. Each GitHub repo has its own deploy key
  (`~/.ssh/id_gh_<repo>`, host alias `github-<repo>`); there is no GitHub login here.
- A new T3 project under `~/projekte` without a remote automatically gets a private GitHub
  repo and is pushed every 2 minutes; removing it from T3 archives the repo.
- The internet line is slow (about 4 Mbit/s). Avoid large downloads; never download
  models or datasets.

## proxmox-homelab-iac (public repo, deploys on merge)

- Open PRs with `gh pr create -R EliahHofmann/proxmox-homelab-iac`. The token of `gh` can
  only read and write PRs, not merge. If `gh` is not logged in, push the branch and give
  the owner the compare link. Never print the token.
- Work on a branch and open a PR; never push to `main` (it is blocked anyway) and never
  merge - the owner or their PC agent merges after green CI.
- Never put real values in the repo, commits or PR texts: amounts, IBANs, account,
  order or transaction numbers, document IDs, tokens. Invented examples only.
- No traces of AI tools in commits: no Co-Authored-By line, no "Generated with" line.

## How to work

- Prove claims: say "works" only after the command ran and its output shows it. Name
  failures instead of smoothing them over.
- Look things up (versions, paths, flags) instead of guessing.
- Before deleting, overwriting or force-pushing: show what is affected and ask.
- Never read, print or copy key files, tokens or passwords (`~/.ssh/id_*`,
  `~/.config/opencode/*.key`, anything under `/etc`).
- For bigger builds use the `orchestrate` skill: a home-server model writes the code,
  you specify and review.
