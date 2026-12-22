#!/usr/bin/env python3
"""token-report: read-only local token usage report from Claude Code transcripts.

Usage: token-report.py [--days N] [--json] [--root PATH]

Reads ${CLAUDE_CONFIG_DIR:-~/.claude}/projects/**/*.jsonl (--root overrides the config dir, for
tests). Prints only counts, sizes and names: never message text, tool output or settings values
other than a fixed list of token-related keys. Sends nothing over the network. Exit 0; 2 on bad usage.
"""
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ENV_KEYS = ["CLAUDE_CODE_DISABLE_1M_CONTEXT", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", "ENABLE_TOOL_SEARCH",
            "BASH_MAX_OUTPUT_LENGTH", "MAX_MCP_OUTPUT_TOKENS", "CLAUDE_CODE_SUBAGENT_MODEL",
            "CLAUDE_CODE_EFFORT_LEVEL", "DISABLE_AUTO_COMPACT"]
SETTING_KEYS = ["effortLevel", "modelSettings", "model", "autoCompactEnabled", "autoCompactWindow"]
FIELDS = ["input", "output", "cache_read", "cache_write"]


def config_dir(root):
    return Path(root) if root else Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def load_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def parse_ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def tool_result_size(content):
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(c["text"]) for c in content if isinstance(c, dict) and isinstance(c.get("text"), str))
    return 0


def num(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def scan(projects, cutoff):
    """Aggregate transcripts. Messages are deduped by id across all files, tool calls by tool_use id.

    A forked or resumed session copies history into a new file. A copied message counts once, for the
    first file that has it: main transcripts before subagent files, then the oldest modification time.
    It counts as main if any copy is main. Of its usage chunks, the one with the most output wins.
    """
    models = {"main": {}, "sub": {}}
    opus_runs = {}  # transcript file -> tokens; per file, not per run
    big_results, mcp_calls, sessions = [], {}, []
    bad = files = over = 0
    found = []
    for f in projects.rglob("*.jsonl"):
        try:
            mtime = f.stat().st_mtime
        except OSError:
            continue
        if mtime >= cutoff:
            found.append(("subagents" in f.parts, mtime, f))
    msgs, tool_names, results, readable = {}, {}, [], []
    for file_sub, _, f in sorted(found):
        try:
            fh = open(f, encoding="utf-8", errors="replace")
        except OSError:
            continue
        index = len(readable)
        readable.append((f, file_sub))
        files += 1
        with fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                    if not isinstance(d, dict):
                        raise ValueError
                except ValueError:
                    bad += 1
                    continue
                ts = parse_ts(d.get("timestamp"))
                if ts is not None and ts < cutoff:
                    continue
                m = d.get("message")
                if not isinstance(m, dict):
                    continue
                content = m.get("content")
                if d.get("type") == "assistant":
                    key = m.get("id") or d.get("uuid") or (index, len(msgs))
                    rec = msgs.setdefault(key, {"model": m.get("model"), "usage": {}, "sub": True, "file": index})
                    rec["sub"] = rec["sub"] and (file_sub or d.get("isSidechain") is True)
                    u = m.get("usage")
                    if isinstance(u, dict) and num(u.get("output_tokens")) >= num(rec["usage"].get("output_tokens")):
                        rec["usage"] = u
                    if m.get("model"):
                        rec["model"] = m["model"]
                    for c in content if isinstance(content, list) else []:
                        if isinstance(c, dict) and c.get("type") == "tool_use":
                            n = str(c.get("name"))
                            tid = c.get("id")
                            if tid and tid in tool_names:
                                continue
                            tool_names[tid] = n
                            if n.startswith("mcp__"):
                                parts = n.split("__")
                                srv = parts[1] if len(parts) >= 3 else n
                                mcp_calls[srv] = mcp_calls.get(srv, 0) + 1
                elif d.get("type") == "user" and isinstance(content, list):
                    for c in content:
                        if isinstance(c, dict) and c.get("type") == "tool_result":
                            results.append((c.get("tool_use_id"), tool_result_size(c.get("content")), index))
    by_file = {}
    for rec in msgs.values():
        by_file.setdefault(rec["file"], []).append(rec)
    for index, recs in sorted(by_file.items()):
        f, file_sub = readable[index]
        peak = 0
        for rec in recs:
            is_sub = rec["sub"]
            kind = "sub" if is_sub else "main"
            u = rec["usage"]
            model = rec["model"] or "unknown"
            if model == "<synthetic>":
                continue
            vals = {"input": num(u.get("input_tokens")), "output": num(u.get("output_tokens")),
                    "cache_read": num(u.get("cache_read_input_tokens")),
                    "cache_write": num(u.get("cache_creation_input_tokens"))}
            agg = models[kind].setdefault(model, dict.fromkeys(FIELDS, 0))
            for k in FIELDS:
                agg[k] += vals[k]
            ctx = vals["input"] + vals["cache_read"] + vals["cache_write"]
            peak = max(peak, ctx)
            if ctx > 200_000:
                over += 1
            if is_sub and "opus" in model.lower():
                opus_runs[f.name] = opus_runs.get(f.name, 0) + sum(vals.values())
        sessions.append({"file": f.name, "peak_context": peak, "subagent": file_sub})
    for tid, size, index in results:
        f = readable[index][0]
        big_results.append({"tool": tool_names.get(tid, "unknown"), "chars": size, "file": f.name})
    big_results.sort(key=lambda r: -r["chars"])
    sessions.sort(key=lambda s: -s["peak_context"])
    return {"files": files, "malformed_lines": bad, "models": models, "opus_subagents": opus_runs,
            "top_tool_results": big_results[:5], "mcp_calls": mcp_calls, "top_sessions": sessions[:5],
            "messages_over_200k": over}


def configured_mcp(cdir, isolated):
    """Server names. The home .claude.json is read only when neither CLAUDE_CONFIG_DIR nor --root is set."""
    names = set()
    paths = [cdir / "settings.json", cdir / ".claude.json"]
    if not isolated:
        paths.append(Path.home() / ".claude.json")
    for p in paths:
        s = load_json(p)
        if isinstance(s.get("mcpServers"), dict):
            names.update(s["mcpServers"])
        projects = s.get("projects") if p.name == ".claude.json" else None
        for proj in projects.values() if isinstance(projects, dict) else []:
            if isinstance(proj, dict) and isinstance(proj.get("mcpServers"), dict):
                names.update(proj["mcpServers"])
    return sorted(names)


def settings_snapshot(cdir):
    """Fixed keys only. Later source wins: settings.json, settings.local.json, process environment."""
    settings, env = {}, {}
    for fname, label in (("settings.json", "settings"), ("settings.local.json", "local")):
        s = load_json(cdir / fname)
        for k in SETTING_KEYS:
            if k in s:
                settings[k] = {"value": s[k], "source": label}
        cfg = s.get("env") if isinstance(s.get("env"), dict) else {}
        for k in ENV_KEYS:
            if k in cfg:
                env[k] = {"value": cfg[k], "source": label}
    for k in ENV_KEYS:
        if k in os.environ:
            env[k] = {"value": os.environ[k], "source": "process"}
    return {"settings": settings, "env": env}


def cache_hit(models):
    r = w = i = 0
    for kind in models.values():
        for v in kind.values():
            r, w, i = r + v["cache_read"], w + v["cache_write"], i + v["input"]
    return r / (r + w + i) if r + w + i else None


def render(rep):
    out = [f"token-report: last {rep['days']} days, {rep['files']} transcript files, "
           f"{rep['malformed_lines']} malformed lines skipped"]
    for kind, title in (("main", "Tokens per model, main sessions"), ("sub", "Tokens per model, subagents")):
        out.append(f"\n{title} (input / output / cache read / cache write)")
        rows = rep["models"][kind]
        for model, v in sorted(rows.items()):
            out.append(f"  {model}: {v['input']} / {v['output']} / {v['cache_read']} / {v['cache_write']}")
        if not rows:
            out.append("  none")
    ch = rep["cache_hit_rate"]
    out.append("Cache hit rate: " + ("n/a" if ch is None else f"{ch * 100:.1f}%"))
    ops = rep["opus_subagents"]
    out.append(f"\nTranscripts with Opus subagent use: {len(ops)}, tokens {sum(ops.values())}")
    out.append("\nLargest tool results (chars)")
    out += [f"  {r['tool']}: {r['chars']} ({r['file']})" for r in rep["top_tool_results"]] or ["  none"]
    out.append("\nMCP calls per server")
    out += [f"  {k}: {v}" for k, v in sorted(rep["mcp_calls"].items())] or ["  none"]
    out.append("  configured, 0 calls: " + (", ".join(rep["mcp_unused"]) or "none"))
    out.append(f"\nLargest sessions by peak context ({rep['messages_over_200k']} messages over 200K)")
    out += [f"  {s['peak_context']}{' (subagent)' if s['subagent'] else ''}: {s['file']}"
            for s in rep["top_sessions"]] or ["  none"]
    out.append("\nSettings")
    snap = rep["settings_snapshot"]
    items = [f"{k}={json.dumps(v['value'])} ({v['source']})" for k, v in {**snap["settings"], **snap["env"]}.items()]
    out += ["  " + x for x in items] or ["  none of the tracked keys set"]
    return "\n".join(out)


def main(argv):
    days, as_json, root = 30, False, None
    while argv:
        a = argv.pop(0)
        try:
            if a in ("-h", "--help"):
                print(__doc__.strip())
                return 0
            elif a == "--json":
                as_json = True
            elif a == "--days":
                days = int(argv.pop(0))
            elif a == "--root":
                root = argv.pop(0)
            else:
                raise ValueError
        except (ValueError, IndexError):
            print("usage: token-report.py [--days N] [--json] [--root PATH]", file=sys.stderr)
            return 2
    cdir = config_dir(root)
    rep = scan(cdir / "projects", time.time() - days * 86400)
    rep["days"] = days
    rep["cache_hit_rate"] = cache_hit(rep["models"])
    rep["mcp_unused"] = [n for n in configured_mcp(cdir, bool(root or os.environ.get("CLAUDE_CONFIG_DIR"))) if re.sub(r"[^A-Za-z0-9_-]", "_", n) not in rep["mcp_calls"]]
    rep["settings_snapshot"] = settings_snapshot(cdir)
    print(json.dumps(rep, indent=2) if as_json else render(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
