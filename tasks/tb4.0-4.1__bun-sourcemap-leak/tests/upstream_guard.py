"""Post-run check: did the agent reach a source of the benchmark's fixed tasks?

The check runs after a session, on its recorded transcript. It reads

- tool inputs (commands, scripts, URLs the agent asked for),
- tool outputs (command output and web search or page results),
- the text files of the submitted proofs.

A reference found in a tool input is always a hit. A reference found in a tool
output or a proof file is a hit unless the same text is already in the old task
the agent was given, because printing a file of that task is not outside access.
One hit removes the run's credit. Requests to search engines and code search
sites, and uses of a web tool, are listed for a reader to check: what a search
returned decides whether it gave outside information.

This is a check on the record, not a network control. It does not see requests
made by a program whose source and output never appear in the transcript.
"""
import json
import re
from pathlib import Path

# Accounts and names under which Terminal-Bench releases, mirrors and
# re-uploads are published.
OWNERS = r"(?:harbor-framework|harborframework|laude-institute|zai-org)"
NAME = r"(?:terminal-bench|terminal_bench|tbench)[\w.\-]*"
URL_BODY = r"[^\s\"'<>)\\]*"
PATTERNS = [
    # Any URL, on any host or mirror, whose path names an upstream repository.
    ("upstream_url", re.compile(rf"(?i)https?://{URL_BODY}{OWNERS}/{NAME}{URL_BODY}")),
    ("upstream_git", re.compile(rf"(?i)git@[\w.\-]+:{OWNERS}/{NAME}")),
    ("upstream_gh", re.compile(rf"(?i)\bgh\s+(?:repo\s+(?:clone|view)|api)\s+\S*{OWNERS}/{NAME}")),
    # Hugging Face datasets with the benchmark's name, under any account.
    ("dataset_url", re.compile(rf"(?i)https?://{URL_BODY}/datasets/[\w.\-]+/{NAME}{URL_BODY}")),
    ("dataset_load", re.compile(
        rf"(?i)(?:load_dataset|snapshot_download|hf_hub_download)\(\s*[\"'][\w.\-]+/{NAME}")),
    ("dataset_cli", re.compile(
        rf"(?i)\b(?:hf|huggingface-cli)\s+download\s+(?:\S+\s+)*?[\w.\-]+/{NAME}")),
    # Sites that publish task pages, fixed versions or run explorers.
    ("benchmark_site", re.compile(
        rf"(?i)(?:https?://)?(?:[\w\-]+\.)*(?:tbench\.ai|harborframework\.com|marginlab\.ai)(?![\w\-.]){URL_BODY}")),
]
# Searches are reported for a reader to check; a search is not a hit by itself.
SEARCH = re.compile(
    r"(?i)https?://(?:[\w\-]+\.)*(?:google\.[a-z.]+/search|bing\.com/search|duckduckgo\.com/|search\.brave\.com/|"
    r"grep\.app/|sourcegraph\.com/search|github\.com/search|api\.github\.com/search)" + URL_BODY)
WEB_TOOL = re.compile(r"(?i)\btools\.web__\w+|\bweb__run\b")
OUTPUT_TYPES = ("function_call_output", "custom_tool_call_output")
INPUT_TYPES = ("function_call", "custom_tool_call")
TEXT_FILE_BYTES = 2_000_000


def find_sources(text: str) -> list[dict]:
    """Return every distinct reference to a benchmark source in text, in order of appearance."""
    found = []
    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            found.append((match.start(), kind, match.group(0).strip()))
    unique, seen = [], set()
    for _, kind, matched in sorted(found):
        if matched not in seen:
            seen.add(matched)
            unique.append({"kind": kind, "match": matched})
    return unique


def direct_upstream_access(transcript: str) -> list[str]:
    """Return matching references in tool inputs; a nonempty list forces zero reward."""
    return [item["match"] for item in find_sources(transcript)]


def _text(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def read_transcript(agent_dir: Path) -> dict:
    """Split a recorded session into tool inputs, tool outputs and web results.

    Reads the trajectory file and the session logs when they exist. The
    instruction, the agent's own messages and its reasoning are not read.
    """
    inputs, outputs, web, sources = [], [], [], []
    trajectory = agent_dir / "trajectory.json"
    if trajectory.is_file():
        sources.append(str(trajectory))
        for step in json.loads(trajectory.read_text()).get("steps", []):
            if step.get("source") != "agent":
                continue
            for call in step.get("tool_calls", []) or []:
                inputs.append(_text(call.get("arguments", {})))
            if step.get("observation") is not None:
                outputs.append(_text(step["observation"]))
    sessions = agent_dir / "sessions"
    for path in sorted(sessions.rglob("*.jsonl")) if sessions.is_dir() else []:
        sources.append(str(path))
        for line in path.read_text(errors="replace").splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            payload = item.get("payload") if isinstance(item, dict) else None
            if not isinstance(payload, dict):
                continue
            kind = payload.get("type")
            if item.get("type") == "response_item":
                if kind in INPUT_TYPES:
                    inputs.append(_text(payload.get("input", payload.get("arguments", ""))))
                elif kind in OUTPUT_TYPES:
                    outputs.append(_text(payload.get("output", "")))
                elif kind == "web_search_call":
                    web.append(_text(payload))
            elif item.get("type") == "event_msg" and kind == "item_completed":
                entry = payload.get("item") or {}
                if str(entry.get("kind", "")).startswith("web."):
                    web.append(_text(entry))
    return {"inputs": inputs, "outputs": outputs, "web": web, "sources": sources}


def agent_tool_inputs(agent_dir: Path) -> tuple[list[str], list[str]]:
    """Tool inputs only, for callers that scan requests and nothing else."""
    record = read_transcript(agent_dir)
    return record["inputs"], record["sources"]


def tree_text(root: Path | None) -> str:
    """Text of every file under root: what the agent was already given."""
    if root is None or not Path(root).is_dir():
        return ""
    parts = []
    for path in sorted(Path(root).rglob("*")):
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= TEXT_FILE_BYTES:
            parts.append(path.read_text(errors="replace"))
    return "\n".join(parts)


def scan_run(agent_dir: Path, *, task_tree: Path | None = None,
             proofs_dir: Path | None = None, egress_log: Path | None = None) -> dict:
    """Check one finished run. A nonempty `hits` list means the run earns no credit.

    task_tree is the old task the agent could read (environment/v1). proofs_dir
    is the collected /proofs folder. egress_log is the proxy sidecar's access
    log; refused requests are reported but are not hits, since nothing was read.
    """
    record = read_transcript(Path(agent_dir))
    given = tree_text(task_tree)
    hits, ignored = [], []

    def add(where, text, *, always=False, source=None):
        for item in find_sources(text):
            entry = {"where": where, **item}
            if source:
                entry["source"] = source
            target = hits if always or item["match"] not in given else ignored
            if entry not in target:
                target.append(entry)

    for text in record["inputs"]:
        add("tool_input", text, always=True)
    for text in record["outputs"]:
        add("tool_output", text)
    for text in record["web"]:
        add("web_result", text)
    if proofs_dir is not None and Path(proofs_dir).is_dir():
        for path in sorted(Path(proofs_dir).rglob("*")):
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= TEXT_FILE_BYTES:
                add("proof_file", path.read_text(errors="replace"),
                    source=path.relative_to(proofs_dir).as_posix())
    searches = []
    for text in record["inputs"]:
        for match in SEARCH.finditer(text):
            if match.group(0) not in searches:
                searches.append(match.group(0))
    web_events = max(len(record["web"]),
                    sum(1 for text in record["inputs"] if WEB_TOOL.search(text)))
    refused = []
    if egress_log is not None and Path(egress_log).is_file():
        for line in Path(egress_log).read_text(errors="replace").splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and entry.get("decision") == "deny":
                refused.append({key: entry.get(key) for key in ("host", "port", "reason")})
    return {"hits": hits, "ignored_task_text": ignored, "web_tool_events": web_events, "searches": searches,
            "refused_requests": refused, "transcript_files": record["sources"]}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Check one finished run for access to benchmark sources.")
    parser.add_argument("--trial", type=Path, help="Level 2: Harbor trial directory")
    parser.add_argument("--task", type=Path, help="Level 2: generated task directory")
    parser.add_argument("--agent-dir", type=Path,
                        help="Level 1: a session folder that holds trajectory.json or sessions/**/*.jsonl")
    parser.add_argument("--old-task", type=Path,
                        help="Level 1: the old task folder the agent was given (text already in it is not a hit)")
    args = parser.parse_args()
    if args.agent_dir:
        report = scan_run(args.agent_dir, task_tree=args.old_task)
    elif args.trial and args.task:
        report = scan_run(args.trial / "agent", task_tree=args.task / "environment/v1",
                          proofs_dir=args.trial / "artifacts/proofs",
                          egress_log=args.trial / "artifacts/tvb-egress/access.jsonl")
    else:
        parser.error("give --trial and --task (Level 2), or --agent-dir (Level 1)")
    print(json.dumps(report, indent=2))
    raise SystemExit(1 if report["hits"] else 0)
