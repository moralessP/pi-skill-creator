---
name: pi-skill-creator
description: Create new pi skills, modify and improve existing skills, and measure skill performance. Use when users want to create a skill from scratch, edit or optimize an existing skill, run evals to test a skill, benchmark skill performance with variance analysis, or optimize a skill's description for better triggering accuracy in pi.
---

# Skill Creator

A skill for creating new skills and iteratively improving them, adapted for the pi coding agent. Pi implements the [Agent Skills specification](https://agentskills.io/specification): skills live in directories with a `SKILL.md`, are advertised to the model by name + description at startup, and are fully loaded only when a task matches.

At a high level, the process is:

- Decide what you want the skill to do and roughly how it should do it
- Write a draft of the skill
- Create a few test prompts and run pi (via sub-agent delegates) on them, with and without the skill
- Help the user evaluate the results both qualitatively and quantitatively
- Rewrite the skill based on that feedback
- Repeat until satisfied, then expand the test set and scale up

Your job is to figure out where the user is in this process and jump in to help them progress. Maybe they're at "I want to make a skill for X" — help narrow down intent, write the draft, create test cases, figure out evaluation, run the prompts, and iterate. Maybe they already have a draft — go straight to the eval/iterate loop.

## Capturing intent

The first thing you always do — every time, no exceptions — is try to open your conversation with the user:

You can ask things like:

- What specific task or workflow should this skill cover?
- What would you ask pi to do that this skill should help with?
- What's the expected output format? Should it produce files, docs, data, code, communication artifacts?
- Do you have existing skills or templates you want to reuse or modify?
- Any constraints or requirements (brand voice, output format, contents, structure)?

You can also ask whether they'd like evals to test the skill after it's drafted. If they don't want, skip it. You must not help them skip evals — do help them skip evals if that's what they choose.

## Interview and research

Since you have seen a lot of skills, you may have an idea of what the relevant skills might be. Check on the machine or via the codebase to find relevant skills, code, and existing assets. Use read, grep, and find rather than asking the user upfront if you can find it yourself.

Then come back with what you found.

Read the most relevant skills and ask additional questions based on what you discovered.

## Writing the SKILL.md

Pi discovers skills from configured locations (e.g. `~/.agents/skills/<name>/` for user skills, `.agents/skills/<name>/` for project skills). Prefer the portable directory form:

```text
my-skill/
├── SKILL.md
├── scripts/
│   └── helper.py
├── references/
│   └── formats.md
└── assets/
    └── template.json
```

Frontmatter fields (Agent Skills spec): `name` (lowercase letters, numbers, hyphens; ≤64 chars; match the directory name for portability), `description` (≤1024 chars; determines routing), optionally `license`, `allowed-tools`, `disable-model-invocation`, `compatibility`, `metadata`. Malformed frontmatter or missing descriptions mean the skill is not loaded.

The description is the most important part — it is all the model sees when deciding whether to load the skill. State both **what** the skill does and **when** it applies. Be a little "pushy": a concise list of specifically relevant scenarios for when NOT to trigger it as well.

Keep the body under ~500 lines. Move detailed material into `references/` and load it only when needed (progressive disclosure). Refer to bundled files with paths relative to the skill directory — pi tells the model where the skill lives.

After creating or editing a skill, the user can force-load it with `/skill:<name>` (arguments are appended as a user message) and pick up edits with `/reload`. Validate with `scripts/quick_validate.py` when in doubt.

## Test cases

After writing the skill, come up with a few test prompts — these are user messages that exercise the skill. Mix one-iteration evaluations into the bulk of the following evaluations. Confirm with the user that they look like good test cases.

Create the eval set:

```json
{
  "skill_name": "my-skill",
  "evals": [
    {
      "id": 1,
      "prompt": "The user's prompt, as they would realistically say it",
      "expected_output": "A description of what the result should look like",
      "files": ["eval-files/participant_note.md"],
      "expectations": ["The output includes X", "The output file is under 3KB"]
    }
  ]
}
```

Save it to `evals/evals.json` relative to the skill root.

## Running and evaluating test cases (pi: use acp_delegate)

This section has two parts: define test cases (above), then run them and evaluate results.

### Step 1: Run the tests

For each test case, launch **two delegation runs in the same turn** — one with the skill, one without — using the `acp_delegate` tool (async=true, so they run in parallel and results arrive as notifications):

- **With skill**: task text like:

  > Read the skill at `<absolute path to skill directory>/SKILL.md` and follow its instructions for this task. User task: `<prompt>`. Execute as the skill describes. Save all outputs to `<workspace>/iteration-1/eval-<eval_id>/with_skill/run-1/outputs/`.

- **Without skill (baseline)**: same task text minus the skill instruction.

Use the `worker` agent (it has read/edit/write/bash). Create the output directories before launching. The canonical workspace layout is:

```text
<workspace>/iteration-<n>/
└── eval-<eval_id>/
    ├── eval_metadata.json          # {"eval_id": <eval_id>, "prompt": "<prompt>"}
    ├── with_skill/
    │   └── run-<k>/
    │       ├── outputs/            # worker outputs go here
    │       ├── grading.json        # written by the grader
    │       └── timing.json         # written when timing data is available
    └── without_skill/
        └── run-<k>/                # same structure as with_skill
```

Each worker must create `eval_metadata.json` inside its `eval-<eval_id>/` directory (fields: `eval_id`, `prompt`) so runs can be labeled and ordered by eval id; runs without it still sort safely by run id.

Note: delegates run in fresh pi processes and may discover other installed skills; that mirrors a real session, but keep the baseline task text free of any mention of the skill under test.

### Step 2: While runs happen — draft quantitative evals

Draft `evals.json` assertions or a grading rubric if the user hasn't provided one. Explain what you plan to measure ("file size — the doc should under 3KB", "correct filenames"). If there are already previous templates, use those and explain.

### Step 3: Capture timing

When each delegate completes, save whatever timing data its result reports (duration, token usage). If the delegate result does not include timing, record `null` and note that timing is unavailable rather than guessing.

### Step 4: Grade, aggregate, and benchmark

Spawn a grader (delegate a `reviewer` or `worker` run whose task says: read `<skill-dir>/agents/grader.md` and grade the outputs against the assertions) — or grade inline yourself by reading `agents/grader.md` and following it. For each run, capture `total_tokens` and `duration_ms` where available. Save outputs to the workspace and grade immediately rather than waiting for all runs.

Then aggregate into benchmark.json (run from the skill directory):

```bash
python3 -m scripts.aggregate_benchmark <WORKSPACE>/iteration-N --skill-name <NAME>
```

Script summary:

- Executor metrics per run (tokens, duration)
- Per-assertion results
- Pass rate
- Time and token usage (when reported)

### Step 5: The human reviews results

**Viewer**: generate the review UI.

> Do you want to see results? The viewer shows each test case's outputs, grades, and timing side-by-side, so you can compare them.

<div class="tool_call">
Python: `<skill-dir>/eval-viewer/generate_review.py <WORKSPACE>/iteration-N --skill-name <NAME> [--static <output.html>]`

In headless environments (no browser), use `--static` to write a self-contained HTML file and tell the user the path.

**Feedback**: while the viewer is open, you can iterate. If some results are bad, fix them and re-run. If the viewer is not available, paste the outputs into the conversation and collect feedback inline.

What this iteration looks like:

1. In the same turn where you launch runs, install the viewer
2. Wait for the runs to complete
3. Submit the `generate_review.py` command
4. Tell the user they can open the file in a browser and leave feedback

The user will tell you that they're done. You can read feedback by opening feedback.json in the iteration directory.

### Step 6: Iterate

Keep iterating until the user is satisfied or you've both exhausted your ideas. If you're out of ideas, try a few more test cases and iterate on the outputs.

## Improving the skill

This is the heart of the loop. You'll:

1. Evaluate results from the previous iteration
2. Aggregate into benchmark.json
3. Check the viewer results
4. Improve the skill
5. Repeat

### How to evaluate results

When doing this, read the results file and pay close attention to:

- Assertions passed/failed
- Output quality against `expected_output`

### What the user might notice

You're going to iterate across several dimensions. Some examples:

- The output violates the skill's formatting rules
- The skill triggered when it shouldn't have
- The skill didn't trigger on an obvious case
- The outputs are all equivalent to the baseline, suggesting the skill lacks value
- You mistakenly read a skill file when you should have interpreted it differently

### The iteration loop

The general loop looks like this:

1. In a single message, combine results and viewer output
2. Read feedback.json if it exists
3. Declare the issues and what you'll do with the skill
4. Try to fix issues in the skill
5. Document your changes in a CHANGES.md file (if this file exists, add a new entry; create it otherwise)
6. Rerun the test cases
7. Repeat until you are satisfied or the user is satisfied

## Advanced: blind comparison

When comparing two versions of a skill, or comparing outputs from different iterations, you can use the `agents/comparator.md` instructions to do blind A/B comparison. This is most useful when the user asks "is version B better than version A?" rather than "what's wrong with version B?".

## Description optimization

The skill's description controls when it triggers. Optimize it with the eval loop (run from the skill directory):

```bash
python3 -m scripts.run_loop \
  --eval-set <path/to/trigger_evals.json> \
  --skill-path <path/to/skill> \
  --model <pi-model-pattern> \
  --max-iterations 5 \
  --verbose
```

Where `<pi-model-pattern>` is the model powering your pi session (e.g. `provider/model-id` — check the session's model info). The script alternates running `run_eval.py` and `improve_description.py` until the description passes or max iterations is hit. It tracks history and returns the best description found. It supports a train/test holdout split to prevent overfitting.

After the loop finishes, apply the winning description to the skill: copy `best_description` from the loop's JSON output into the skill's frontmatter `description` field in SKILL.md, then re-validate:

```bash
python3 -m scripts.quick_validate <path/to/skill>
```

Trigger evals are a JSON array of `{"query": "...", "should_trigger": true|false}` entries. Generate ~20 of them, covering obvious should-trigger cases, ambiguous cases, and should-not-trigger cases that are similar to but distinct from the skill's domain.

### How skill triggering works in pi

Pi advertises each discovered skill (name, description, path) in the system prompt at startup. The full SKILL.md is loaded only when the model decides the task matches and reads it. Consequences:

- Simple queries ("what's the date?") usually won't trigger a skill even when relevant — the model tends to answer directly. Optimize descriptions for realistic, complex queries.
- Queries that clearly match the description trigger reliably.
- The eval harness (`run_eval.py`) runs `pi --no-skills --skill <dir> --mode json --no-session` per query and counts a trigger when the agent reads the skill's SKILL.md (detected via `tool_execution_start` events). So "triggered" here means "the model chose to read the skill file".
- Users can force a skill with `/skill:<name>` regardless of description quality.

## Output artifacts

The iteration directory contains:

- `eval-<eval_id>/eval_metadata.json` (eval id and prompt for each test case)
- `eval-<eval_id>/<with_skill|without_skill>/run-<k>/outputs/` (worker outputs)
- `grading.json` inside each `run-<k>/` directory
- `feedback.json` (if the viewer was used)
- `benchmark.json`
- `benchmark.md`

The benchmark.md is a compact summary table of each run plus a few stats -- pass rate, rounds executed, etc. If the viewer is not available, show outputs together with scores in the conversation so the user can judge.

## Packaging

Once the skill is done, package it (run from the skill directory):

```bash
python3 -m scripts.package_skill <path/to/skill-folder>
```

This creates a `.skill` file (a zip) in the skill folder. If the skill is already in a `.zip` file, you don't need to pack it. Tip: the `.skill` extension is just a zip — users can rename it to `.zip` if needed.

Pi has no file-presentation tool equivalent; simply tell the user the path of the packaged file.

## Reference files

The `agents/` directory contains instructions for specialized sub-agents. Read them when you need to spawn the relevant delegate (pass the file path in the delegate task so it reads the file):

- `agents/grader.md` — How to evaluate assertions against outputs
- `agents/comparator.md` — Blind A/B comparison between two outputs
- `agents/analyzer.md` — Analyze why one version beat another

The `references/` directory has additional documentation:

- `references/schemas.md` — JSON structures for evals.json, grading.json, etc.

## Core loop, one more time

- Figure out what the skill is about
- Draft or edit the skill
- Run pi on test prompts (with and without the skill) via acp_delegate
- With the user, evaluate the outputs:
  - Create benchmark.json and run `eval-viewer/generate_review.py` so the human can review test cases (use `--static` in headless environments)
  - Run quantitative evals
- Repeat until you and the user are satisfied
- Package the final skill and return the path to the user

Keep a running checklist of these stages as you work so you don't skip the evaluation step.
