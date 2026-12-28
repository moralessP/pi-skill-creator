#!/usr/bin/env python3
"""Run trigger evaluation for a skill description (pi adaptation).

Tests whether a skill's description causes the pi agent to trigger (read the
skill's SKILL.md) for a set of queries. Outputs results as JSON.

Mechanics:
- Each query runs `pi --no-skills --skill <test-skill-dir> --mode json
  --no-session <query>` in a neutral temp directory, so only the skill under
  test is advertised and no project resources leak in.
- A query counts as "triggered" when the agent reads the skill's SKILL.md
  (detected via `tool_execution_start` events whose args reference the skill
  path). Detection is early-exit: as soon as the read is seen, the run is
  killed and counted as triggered.
- The description under test is injected into a temporary copy of the skill
  directory (frontmatter rewritten), so the original skill is never modified.
"""

import argparse
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

if __package__:
    from scripts.utils import parse_skill_md
else:
    from utils import parse_skill_md


def find_project_root() -> Path:
    """Kept for signature compatibility with run_loop.py.

    pi trigger runs deliberately execute in a neutral temp directory (with
    --no-skills), so the project root is no longer used as the working
    directory.
    """
    return Path.cwd()


def _iter_string_values(obj):
    """Yield every string leaf in a nested JSON-like structure."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_string_values(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_string_values(v)


def _write_test_skill(skill_path: Path, description: str) -> tuple[Path, Path]:
    """Copy the skill into a temp dir and override its frontmatter description.

    Returns (temp_dir, skill_md_path). Caller is responsible for cleanup.
    """
    tmp_dir = Path(tempfile.mkdtemp(prefix="skill-eval-"))
    test_skill_dir = tmp_dir / skill_path.name
    shutil.copytree(skill_path, test_skill_dir)

    skill_md = test_skill_dir / "SKILL.md"
    content = skill_md.read_text()
    lines = content.split("\n")

    # Locate frontmatter bounds.
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"{skill_md} has no frontmatter")
    end_idx = None
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        raise ValueError(f"{skill_md} frontmatter is not closed")

    # Replace the description field with a single-line YAML double-quoted
    # scalar: json.dumps produces a lossless, properly escaped YAML string, so
    # arbitrary text (quotes, backslashes, newlines) round-trips without the
    # folding pitfalls of block scalars.
    out_lines = lines[:1]
    i = 1
    replaced = False
    while i < end_idx:
        line = lines[i]
        if line.startswith("description:"):
            out_lines.append("description: " + json.dumps(description))
            replaced = True
            # Skip the original description value (single line or block).
            i += 1
            inline = line[len("description:") :].strip()
            # Skip block-scalar indicators AND a bare "description:" whose value
            # sits on an indented continuation line (otherwise the old text leaks
            # into the new description).
            if inline in (">", "|", ">-", "|-") or inline == "":
                while i < end_idx and (
                    lines[i].startswith("  ") or lines[i].startswith("\t")
                ):
                    i += 1
            continue
        out_lines.append(line)
        i += 1
    if not replaced:
        raise ValueError(f"{skill_md} has no description field")
    out_lines.extend(lines[end_idx:])

    skill_md.write_text("\n".join(out_lines))
    return tmp_dir, skill_md


def run_single_query(
    query: str,
    test_skill_dir: Path,
    skill_md_path: Path,
    timeout: int,
    model: str | None = None,
) -> bool:
    """Run a single query against pi and return whether the skill was triggered.

    Triggering is detected when the agent reads the skill's SKILL.md. The
    process is killed as soon as detection fires (or on timeout).
    """
    if shutil.which("pi") is None:
        raise RuntimeError("pi CLI not found on PATH")

    cmd = [
        "pi",
        "--no-skills",
        "--skill",
        str(test_skill_dir),
        "--mode",
        "json",
        "--no-session",
    ]
    if model:
        cmd.extend(["--model", model])
    cmd.append(query)

    marker = str(skill_md_path)
    marker_real = os.path.realpath(str(skill_md_path))

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=str(test_skill_dir.parent),
    )

    # stdout=PIPE guarantees a pipe; narrow the Optional type for checkers.
    stdout = process.stdout
    assert stdout is not None

    triggered = False
    start_time = time.time()
    byte_buffer = b""

    def _handle_line(raw: str) -> bool:
        """Process one JSONL line; returns True when the run should stop."""
        nonlocal triggered
        line = raw.strip()
        if not line:
            return False
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return False
        etype = event.get("type")
        if etype == "tool_execution_start":
            args = event.get("args", {})
            # Raw substring match (works when paths round-trip verbatim).
            if marker in json.dumps(args):
                triggered = True
                return True
            # Cross-platform fallback: compare resolved paths. Handles symlink
            # canonicalization (macOS /tmp -> /private/tmp) and Windows
            # backslash escaping in json.dumps, where the raw marker never matches.
            if any(
                os.path.realpath(v) == marker_real for v in _iter_string_values(args)
            ):
                triggered = True
                return True
        elif etype == "agent_settled":
            return True
        return False

    def _drain(final: bool) -> bool:
        """Decode+process complete lines in byte_buffer; True if a line stopped us."""
        nonlocal byte_buffer
        while b"\n" in byte_buffer:
            line_bytes, byte_buffer = byte_buffer.split(b"\n", 1)
            if _handle_line(line_bytes.decode("utf-8", errors="replace")):
                return True
        if final and byte_buffer:
            # Trailing partial line (no newline) at EOF.
            fired = _handle_line(byte_buffer.decode("utf-8", errors="replace"))
            byte_buffer = b""
            return fired
        return False

    try:
        while time.time() - start_time < timeout:
            if process.poll() is not None:
                remaining = stdout.read()
                if remaining:
                    byte_buffer += remaining
                if _drain(final=True):
                    return triggered
                break

            ready, _, _ = select.select([stdout], [], [], 1.0)
            if not ready:
                continue

            chunk = os.read(stdout.fileno(), 8192)
            if not chunk:
                break
            # Accumulate BYTES and split on newlines, decoding only complete
            # lines: decoding each chunk independently can split a multi-byte
            # character across a boundary and corrupt a line (-> dropped event).
            byte_buffer += chunk
            if _drain(final=False):
                return triggered

        return triggered
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def run_eval(
    eval_set: list[dict],
    skill_name: str,
    description: str,
    num_workers: int,
    timeout: int,
    project_root: Path,
    runs_per_query: int = 1,
    trigger_threshold: float = 0.5,
    model: str | None = None,
    skill_path: Path | None = None,
) -> dict:
    """Run the full eval set and return results (same schema as the original).

    Signature kept compatible with run_loop.py; `skill_path` (the directory of
    the skill under test) must be provided — run_loop passes it via the
    keyword argument.
    """
    if skill_path is None:
        raise ValueError("run_eval requires skill_path")
    if not eval_set:
        raise ValueError("eval_set must be non-empty")
    if runs_per_query <= 0:
        raise ValueError("runs_per_query must be >= 1")
    # Fail fast if pi is missing: otherwise every worker raises RuntimeError,
    # which run_eval would swallow as "query failed" -> a misleading 0% trigger
    # rate instead of a clear error.
    if shutil.which("pi") is None:
        raise RuntimeError("pi CLI not found on PATH")

    # Fail fast on duplicate queries: results are keyed by eval-set index, so
    # duplicates would silently collapse and corrupt the output ordering.
    queries = [item["query"] for item in eval_set]
    if len(set(queries)) != len(queries):
        raise ValueError("eval_set contains duplicate queries; each must be unique")

    tmp_dir, skill_md_path = _write_test_skill(Path(skill_path), description)
    results = []

    try:
        with ProcessPoolExecutor(max_workers=num_workers) as executor:
            future_to_info = {}
            for idx, item in enumerate(eval_set):
                for run_idx in range(runs_per_query):
                    future = executor.submit(
                        run_single_query,
                        item["query"],
                        tmp_dir / Path(skill_path).name,
                        skill_md_path,
                        timeout,
                        model,
                    )
                    future_to_info[future] = (idx, run_idx)

            # Key results by eval-set index so output preserves input order.
            query_triggers: dict[int, list[bool]] = {}
            failed_per_query: dict[int, int] = {}
            for future in as_completed(future_to_info):
                idx, _ = future_to_info[future]
                if idx not in query_triggers:
                    query_triggers[idx] = []
                try:
                    query_triggers[idx].append(future.result())
                except Exception as e:
                    # Worker failures are counted, NOT folded into False: a
                    # failed run says nothing about triggering.
                    print(f"Warning: query failed: {e}", file=sys.stderr)
                    failed_per_query[idx] = failed_per_query.get(idx, 0) + 1

        for idx, item in enumerate(eval_set):
            triggers = query_triggers.get(idx, [])
            if triggers:
                trigger_rate = sum(triggers) / len(triggers)
                if item["should_trigger"]:
                    did_pass = trigger_rate >= trigger_threshold
                else:
                    did_pass = trigger_rate < trigger_threshold
            else:
                # Every run for this query failed; triggering cannot be shown.
                trigger_rate = 0.0
                did_pass = False
            results.append(
                {
                    "query": item["query"],
                    "should_trigger": item["should_trigger"],
                    "trigger_rate": trigger_rate,
                    "triggers": sum(triggers),
                    "runs": len(triggers),
                    "failed_runs": failed_per_query.get(idx, 0),
                    "pass": did_pass,
                }
            )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    passed = sum(1 for r in results if r["pass"])
    total = len(results)

    return {
        "skill_name": skill_name,
        "description": description,
        "results": results,
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "failed_runs": sum(failed_per_query.values()),
        },
    }


def load_eval_set(path: Path) -> list[dict]:
    """Load an eval-set JSON file with clear errors for the common failure modes."""
    path = Path(path)
    if not path.exists():
        raise ValueError(f"eval set file not found: {path}")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise ValueError(f"eval set file {path} is not valid JSON: {e}") from e
    if not isinstance(data, list):
        raise ValueError(f"eval set file {path} must contain a JSON array")
    for i, item in enumerate(data):
        if not isinstance(item, dict) or "query" not in item:
            raise ValueError(
                f"eval set entry {i} in {path} must be an object with a 'query' field"
            )
    return data


def main():
    parser = argparse.ArgumentParser(
        description="Run trigger evaluation for a skill description (pi)"
    )
    parser.add_argument("--eval-set", required=True, help="Path to eval set JSON file")
    parser.add_argument("--skill-path", required=True, help="Path to skill directory")
    parser.add_argument(
        "--description", default=None, help="Override description to test"
    )
    parser.add_argument(
        "--num-workers", type=int, default=10, help="Number of parallel workers"
    )
    parser.add_argument(
        "--timeout", type=int, default=60, help="Timeout per query in seconds"
    )
    parser.add_argument(
        "--runs-per-query", type=int, default=3, help="Number of runs per query"
    )
    parser.add_argument(
        "--trigger-threshold", type=float, default=0.5, help="Trigger rate threshold"
    )
    parser.add_argument(
        "--model",
        default=None,
        help="pi model pattern to use (default: user's configured model)",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Print progress to stderr"
    )
    args = parser.parse_args()

    try:
        eval_set = load_eval_set(Path(args.eval_set))
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    skill_path = Path(args.skill_path)

    if not (skill_path / "SKILL.md").exists():
        print(f"Error: No SKILL.md found at {skill_path}", file=sys.stderr)
        sys.exit(1)

    name, original_description, content = parse_skill_md(skill_path)
    description = args.description or original_description

    if args.verbose:
        print(f"Evaluating: {description}", file=sys.stderr)

    output = run_eval(
        eval_set=eval_set,
        skill_name=name,
        description=description,
        num_workers=args.num_workers,
        timeout=args.timeout,
        project_root=find_project_root(),
        runs_per_query=args.runs_per_query,
        trigger_threshold=args.trigger_threshold,
        model=args.model,
        skill_path=skill_path,
    )

    if args.verbose:
        summary = output["summary"]
        print(
            f"Results: {summary['passed']}/{summary['total']} passed", file=sys.stderr
        )
        for r in output["results"]:
            status = "PASS" if r["pass"] else "FAIL"
            rate_str = f"{r['triggers']}/{r['runs']}"
            print(
                f"  [{status}] rate={rate_str} expected={r['should_trigger']}: {r['query'][:70]}",
                file=sys.stderr,
            )

    print(json.dumps(output, indent=2))
    # Non-zero exit when any eval run failed, so callers can detect it.
    if output["summary"]["failed_runs"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
