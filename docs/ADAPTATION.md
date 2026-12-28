# Adaptation changelog

This document lists every change made to adapt Anthropic's `skill-creator`
(Claude Code) for the [pi](https://github.com/earendil-works/pi) coding agent.

## Why adaptation was needed

The upstream skill works end-to-end inside Claude Code, but three mechanisms
are Claude-specific:

1. **Eval scripts shell out to `claude -p`** (`scripts/run_eval.py`,
   `scripts/improve_description.py`) — not available under pi.
2. **Sub-agent spawning** assumes Claude Code's Task tool — pi uses
   `acp_delegate` instead.
3. **Skill discovery/invocation** assumes `.claude/` conventions — pi
   discovers skills from `~/.agents/skills/` (user) and `.agents/skills/`
   (project), loads them with `--skill <path>`, and exposes `/skill:<name>`.

Everything else (skill structure conventions, eval schemas, viewer, agent
prompt files, packaging) is harness-agnostic and was kept verbatim.

## File-by-file changes

### `scripts/run_eval.py` — rewritten

The core change. Instead of streaming Claude Code's stream-json output, each
eval query runs:

```
pi --no-skills --skill <temp-skill-dir> --mode json --no-session <query>
```

in a neutral temp working directory. Key mechanics:

- **Isolation**: `--no-skills` disables discovered skills so only the skill
  under test can trigger; the temp working directory prevents project-level
  interference; `--no-session` avoids persisting eval sessions.
- **Trigger detection**: pi's JSONL event stream is parsed line by line; a
  query counts as _triggered_ when a `tool_execution_start` event's `args`
  JSON references the temp skill's `SKILL.md` path (the agent reading the
  skill file is pi's early-exit skill invocation signal).
- **Early exit**: once the event is seen (or the query completes), the
  process is terminated to save tokens/time.
- **Description injection**: `_write_test_skill()` copies the skill to a temp
  dir and rewrites the frontmatter `description` as a YAML double-quoted
  scalar (`json.dumps`), so wording containing quotes or special characters
  is injected losslessly and `run_loop.py` can iterate on it safely.
- **Schema preserved**: output JSON keeps the upstream shape
  (`skill_name`, `description`, `results[{query, should_trigger,
trigger_rate, triggers, runs, pass, failed_runs}]`,
  `summary{total, passed, failed, failed_runs}`), so `run_loop.py`,
  `aggregate_benchmark.py`, and the viewer work unchanged. Failed eval runs
  are counted rather than silently folded into `False`, and the script exits
  non-zero when any eval run failed.
- New `skill_path` parameter (required for temp-skill creation);
  `--model` takes a pi model pattern (`provider/model-id`).
- Guard: errors out clearly if `pi` is not on `PATH`.

### `scripts/improve_description.py` — adapted

- `_call_claude()` → `_call_pi()`: calls `pi --print --no-session` with the
  prompt piped on stdin (pi prepends stdin to the first prompt; final
  assistant text lands on stdout — plugin chatter goes to stderr, so stdout
  stays clean for parsing).
- Model selection via pi's `--model <pattern>`; now optional (defaults to
  the user's configured pi model).
- Prompt wording updated: "Claude" → "agent"/"pi" throughout the system
  prompt sent to the model.
- `<new_description>` tag parsing, the >1024-char shorten-retry, and the
  history JSON schema are unchanged; a second retry additionally strips or
  rejects angle brackets (`<`/`>`) so the result always passes
  `quick_validate.py`.

### `scripts/run_loop.py` — adjusted

- Passes `skill_path=skill_path` through to the new `run_eval()` signature.
- `webbrowser.open()` wrapped in try/except (headless-safe).
- `--model` optional (pi pattern).

### `SKILL.md` — rewritten

- Sub-agent instructions: Claude Code Task tool → `acp_delegate` (worker
  agent, `async=true` for parallel with/without-skill runs).
- Skill discovery section rewritten for pi paths and `/skill:<name>` forcing.
- New section documenting pi's trigger mechanics (description advertising at
  session start, SKILL.md read on demand).
- Claude.ai / Cowork sections removed (not applicable to pi).
- Headless note: generate the static report with
  `python3 scripts/generate_report.py <dir> --static`.
- Frontmatter `name` changed to `pi-skill-creator`.

### Minor wording fixes

- `scripts/generate_report.py`: "Claude" → neutral wording in one message.
- `eval-viewer/viewer.html`: two UI strings mentioning Claude → neutral.
- `references/schemas.md`: one example path updated.

### Kept verbatim (verified harness-agnostic)

`scripts/utils.py`, `agents/comparator.md`, and `agents/grader.md` are
unchanged since the adaptation. The files originally kept verbatim that
have since received review fixes:

- `scripts/aggregate_benchmark.py` — reads real `total_tokens` from
  `timing.json` (keeps `output_chars` only as a clearly-labeled fallback);
  computes `runs_per_configuration` from actual run counts; exits 1 when no
  results are found.
- `scripts/package_skill.py` — usage strings updated to `python3
scripts/package_skill.py`; added a `__package__` import fallback.
- `scripts/quick_validate.py` — empty name/description checks; accepts
  `allowed-tools` and `disable-model-invocation` frontmatter; clear PyYAML
  install hint.
- `eval-viewer/generate_review.py` — total-order-safe sorting for mixed or
  missing eval ids; `<` escaped as `\u003c` in embedded JSON; docstring
  corrected to `--previous-workspace`.
- `agents/analyzer.md` — typo fix ("unblids" → "unblinds").
- `assets/eval_review.html` — deleted (orphaned leftover; the viewer is
  `eval-viewer/generate_review.py` + `viewer.html`).

## pi CLI facts relied on (verified)

- `pi --print "prompt"`: one-shot run, final assistant text on stdout.
- Piped stdin is prepended to the first prompt.
- `pi --mode json`: JSONL events — session header,
  `tool_execution_start` (`toolCallId`, `toolName`, `args`), `agent_settled`, …
- `--skill <path>`: explicitly load a skill (repeatable).
- `--no-skills` / `-ns`: disable skill discovery (explicit `--skill` still loads).
- `--no-session`: no session persistence.
- `--model <pattern>`: select model (`provider/model-id` pattern).
- Plugin output goes to stderr; stdout stays parseable.

## Verification performed

- `quick_validate.py` on the adapted skill: valid.
- `py_compile` on all scripts: OK.
- End-to-end `run_eval` with a 2-query trigger eval set: relevant query
  triggered (1/1), off-topic query did not (0/1); output schema matches.
- End-to-end `improve_description` on a synthetic eval result: new
  description generated via `pi --print`, `<new_description>` parsed,
  history JSON schema correct.
- `package_skill.py` produces a `.skill` archive.
- No remaining references to `claude` in the adapted skill.
