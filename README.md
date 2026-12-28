# pi-skill-creator

A fork of [Anthropic's `skill-creator`](https://github.com/anthropics/skills/tree/main/skills/skill-creator) skill, adapted to work with the [pi](https://github.com/earendil-works/pi) coding agent.

`skill-creator` teaches an agent how to create, test, evaluate, and iterate on **Agent Skills** — including optimizing a skill's `description` so it triggers reliably, and reviewing benchmark results in a browser viewer. The upstream skill is built for Claude Code: its scripts shell out to `claude -p`, it relies on Claude Code's Task tool for sub-agents, and it assumes `.claude/` conventions. This fork replaces all of that with pi-native equivalents while keeping the same workflow, scripts layout, and output schemas.

Full details in [`docs/ADAPTATION.md`](docs/ADAPTATION.md).

## Installation

Clone the repo and copy the skill into your pi skills directory:

```bash
git clone https://github.com/moralessP/pi-skill-creator.git /tmp/pi-skill-creator
mkdir -p ~/.agents/skills/pi-skill-creator
cp -r /tmp/pi-skill-creator/skills/pi-skill-creator/. ~/.agents/skills/pi-skill-creator/
```

**Requirements:**

Python 3 and [PyYAML](https://pypi.org/project/PyYAML/) (used by `quick_validate.py`)

## Usage

### Conversational (recommended)

Just ask pi to create or improve a skill:

> "Create a skill for writing conventional-commit messages"

> "Optimize the description of my `web-search` skill using trigger evals"

The skill's `SKILL.md` guides pi through the full workflow: draft → write test prompts → run evals (with/without the skill) → review results in the viewer → iterate → package.

### Manual script usage

From the skill directory (`skills/pi-skill-creator/`):

```bash
# Validate a skill (frontmatter + structure)
python3 scripts/quick_validate.py ~/.agents/skills/my-skill

# Trigger evals: does the skill fire on relevant queries and stay silent otherwise?
python3 -m scripts.run_eval \
  --eval-set ../../examples/trigger_evals.json \
  --skill-path ~/.agents/skills/my-skill \
  --runs-per-query 3 --num-workers 2 --verbose

# Optimize a skill's description against trigger evals (iterative)
python3 -m scripts.run_loop \
  --eval-set ../../examples/trigger_evals.json \
  --skill-path ~/.agents/skills/my-skill \
  --max-iterations 5 --verbose

# Package a skill as a .skill file
python3 -m scripts.package_skill ~/.agents/skills/my-skill
```

See `python3 -m scripts.run_eval --help` (and the same for `run_loop`, `improve_description`) for all flags.

### How trigger evals work in pi

For each eval query, the script runs a fresh pi process **without** skill discovery (`--no-skills`) but **with** an explicit temp copy of the skill loaded (`--skill <tmpdir>`), in a neutral temp working directory so nothing else can interfere. A query counts as _triggered_ when the agent reads the temp skill's `SKILL.md` (detected via a `tool_execution_start` event); the process is killed early once the answer is known. The description under test is injected into the temp copy's frontmatter, so `run_loop` can iterate on wording without touching your real skill.

### Headless environments

The eval viewer opens a browser automatically. On a headless machine, generate the static report instead:

```bash
python3 eval-viewer/generate_review.py <workspace-dir> --static report.html
```

## Attribution & License

This is a derivative work of Anthropic's `skill-creator` skill, Copyright Anthropic, licensed under the **Apache License 2.0** (see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)). The pi adaptation (scripts rewrites, `SKILL.md` rewrite) is distributed under the same license.
