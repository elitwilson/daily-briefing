#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Work daily briefing: collect -> synthesize -> render -> deliver.

Each day gets briefings/YYYY-MM-DD/ holding:
  context.json   facts gathered from the repos (no LLM)
  briefing.json  the model's Past / Now / Future, as data
  briefing.html  the page that opens in the browser
  clients/       one page per project, written for that project's client
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        from pip._vendor import tomli as tomllib  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parent
BRIEFINGS = ROOT / "briefings"
DONE = {"complete", "completed", "done", "closed"}
SECTIONS = ("past", "now", "future")
ROADMAP_CHAR_LIMIT = 14000
OTHER_DOC_CHAR_LIMIT = 6000
CLAUDE_TIMEOUT_SECONDS = 900
CLIENT_WINDOW_DAYS = 7
# v1.2.3, or env-prefixed like test-1.2.3; the prefix names the environment the tag deploys to.
RELEASE_TAG = re.compile(r"^(?:([A-Za-z]+)-)?v?(\d+)\.(\d+)\.(\d+)$")
# Deploy record commits, e.g. "chore(stage test): update YAML files for v1.2.3".
DEPLOY_COMMIT = re.compile(r"\((?:stage )?([\w ,-]+)\): update YAML files for (\S+)")


def log(msg: str) -> None:
    print(f"{datetime.now():%H:%M:%S} {msg}", flush=True)


def load_config() -> dict:
    path = ROOT / "config.toml"
    if not path.exists():
        sys.exit("config.toml not found: copy config.example.toml to config.toml and edit it")
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_workdev"] = (ROOT / cfg.get("workdev", "..")).resolve()
    return cfg


def day_dir(day: date) -> Path:
    path = BRIEFINGS / day.isoformat()
    path.mkdir(parents=True, exist_ok=True)
    return path


def previous_day(day: date) -> date | None:
    """The most recent earlier day that has a finished briefing."""
    days = sorted(
        p.name for p in BRIEFINGS.glob("????-??-??")
        if (p / "briefing.json").exists() and p.name < day.isoformat()
    )
    return date.fromisoformat(days[-1]) if days else None


# ---------------------------------------------------------------- collect

def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "safe.directory=*", "-C", str(repo), *args],
        capture_output=True, text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def collect_git(repo: Path, trunk: str, authors: list[str], since: date) -> dict:
    author_args = [f"--author={a}" for a in authors]
    lines = git(
        repo, "log", "--all", "--no-merges", f"--since={since.isoformat()} 00:00",
        *author_args, "--format=%ad|%s", "--date=short",
    ).splitlines()
    last = git(repo, "log", "-1", "--all", *author_args, "--format=%ad|%s", "--date=short")
    cutoff = (date.today() - timedelta(days=120)).isoformat()
    unmerged = [
        {"branch": b, "last_commit": d}
        for b, _, d in (
            row.partition("|") for row in git(
                repo, "branch", "--no-merged", trunk, "--sort=-committerdate",
                "--format=%(refname:short)|%(committerdate:short)",
            ).splitlines()
        )
        if d >= cutoff and b not in ("main", "master")
    ]
    out = {
        "current_branch": git(repo, "branch", "--show-current"),
        "trunk": trunk,
        "my_last_commit": dict(zip(("date", "subject"), last.split("|", 1))) if last else None,
        "my_commits_since": len(lines),
        "my_commit_subjects": [dict(zip(("date", "subject"), l.split("|", 1))) for l in lines[:50]],
        "branches_not_merged_to_trunk": unmerged[:8],
        "uncommitted_files": len(git(repo, "status", "--porcelain").splitlines()),
    }
    if trunk != "main" and git(repo, "rev-parse", "--verify", "--quiet", "main"):
        out["trunk_commits_not_on_main"] = int(git(repo, "rev-list", "--count", f"main..{trunk}") or 0)
    return out


def collect_releases(repo: Path, trunk: str, since: date) -> dict:
    """Releases are tags; where they went is read from deploy-record commits naming the tag."""
    tags = []
    for row in git(repo, "for-each-ref", "refs/tags", "--format=%(refname:short)|%(creatordate:short)").splitlines():
        name, _, made = row.partition("|")
        m = RELEASE_TAG.match(name)
        if m:
            tags.append({"tag": name, "date": made, "prefix": m.group(1) or "",
                         "version": tuple(int(x) for x in m.group(2, 3, 4))})
    if not tags:
        return {"note": "no release tags (expected vX.Y.Z or <env>-X.Y.Z)"}

    deploys: dict[str, list[dict]] = {}
    for row in git(repo, "log", "--all", "--format=%ad|%s", "--date=short", "--grep=update YAML files for").splitlines():
        made, _, subject = row.partition("|")
        m = DEPLOY_COMMIT.search(subject)
        if m:
            deploys.setdefault(m.group(2), []).append({"environment": m.group(1), "date": made})

    tags.sort(key=lambda t: (t["date"], t["version"]))
    previous = {}  # tag -> the tag before it in the same series
    for prefix in {t["prefix"] for t in tags}:
        series = sorted((t for t in tags if t["prefix"] == prefix), key=lambda t: t["version"])
        previous.update({b["tag"]: a["tag"] for a, b in zip(series, series[1:])})

    def release(t: dict) -> dict:
        span = f"{previous[t['tag']]}..{t['tag']}" if t["tag"] in previous else t["tag"]
        commits = git(repo, "log", "--no-merges", "--format=%ad|%s", "--date=short", span).splitlines()
        row = {"tag": t["tag"], "date": t["date"], "in_past_week": t["date"] >= since.isoformat(),
               "commits": [dict(zip(("date", "subject"), c.split("|", 1))) for c in commits[:30]],
               "commit_count": len(commits)}
        if t["prefix"]:
            row["tag_environment"] = t["prefix"]
        if deploys.get(t["tag"]):
            row["deployed"] = deploys[t["tag"]]
        return row

    latest = tags[-1]
    chosen = [t for t in tags if t["date"] >= since.isoformat()] or [latest]
    unreleased = git(repo, "log", "--no-merges", "--format=%ad|%s", "--date=short", f"{latest['tag']}..{trunk}").splitlines()
    return {
        "releases": [release(t) for t in reversed(chosen[-6:])],
        "latest_release": {"tag": latest["tag"], "date": latest["date"]},
        "unreleased_on_trunk": [dict(zip(("date", "subject"), c.split("|", 1))) for c in unreleased[:30]],
        "unreleased_commit_count": len(unreleased),
    }


def front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    fm = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if m:
            fm[m.group(1)] = m.group(2).strip().strip("'\"")
    return fm, text[end + 4:]


def shorten(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def load_items(art: Path, kind: str) -> list[dict]:
    items = []
    for path in sorted((art / kind).glob("*.md")):
        fm, body = front_matter(path.read_text(errors="replace"))
        heading = re.search(r"^#\s+(.+)$", body, re.M)
        title = fm.get("title") or (heading.group(1).strip() if heading else path.stem)
        goal = re.search(r"^##\s+Goal\s*\n+(.+?)(?:\n\s*\n|\n---|\Z)", body, re.M | re.S)
        items.append({
            "file": path.name,
            "slug": re.sub(r"^\d+-", "", path.stem),
            "fm": fm,
            "status": fm.get("status", "").lower(),
            "title": re.sub(r"^(Feature|Spec|Story|Epic)\s*:\s*", "", title),
            "goal": shorten(goal.group(1), 260) if goal else "",
            "modified": date.fromtimestamp(path.stat().st_mtime).isoformat(),
        })
    return items


def spec_evidence(repo: Path, art: Path, trunk: str, sp: dict) -> dict:
    """What git says about a spec, independent of the status written in its front matter."""
    stem = Path(sp["file"]).stem
    branches = []
    for b in git(repo, "branch", "--format=%(refname:short)").splitlines():
        if re.search(rf"(^|/){re.escape(stem)}", b):
            ahead = int(git(repo, "rev-list", "--count", f"{trunk}..{b}") or 0)
            branches.append({"branch": b, "last_commit": git(repo, "log", "-1", "--format=%ad", "--date=short", b),
                             "commits_not_on_trunk": ahead, "merged_to_trunk": ahead == 0})
    mentions = git(repo, "log", "--all", "-i", f"--grep={stem}", "--format=%ad|%s", "--date=short").splitlines()
    marked = [m for m in mentions if "complete" in m.lower()]
    return {
        "branches": branches,
        "commits_naming_spec": len(mentions),
        "commits_naming_spec_on_trunk": len(git(repo, "log", trunk, "-i", f"--grep={stem}", "--format=%h").splitlines()),
        "commit_marking_it_complete": marked[0] if marked else None,
        "spec_file_last_changed": file_date(repo, art / "specs" / sp["file"]),
    }


def file_date(repo: Path, path: Path) -> str:
    return git(repo, "log", "-1", "--all", "--format=%ad", "--date=short", "--", str(path.relative_to(repo)))


def collect_work(repo: Path, art: Path, trunk: str, since: date) -> dict:
    """Read initiatives/epics/stories/specs and work out real state from the specs.

    Spec status is kept current by the harness; story and epic status is not,
    so their state is derived from the specs beneath them.
    """
    if not art.is_dir():
        return {"note": f"no artifacts folder at {art.name}"}
    specs, stories, epics, inits = (load_items(art, k) for k in ("specs", "stories", "epics", "initiatives"))
    since_s = since.isoformat()
    story_by_slug = {s["slug"]: s for s in stories}

    for sp in specs:
        linked = sp["fm"].get("story") or story_by_slug.get(sp["slug"], {}).get("fm", {}).get("id")
        sp["story"] = linked
        sp["done"] = sp["status"] in DONE
        # No recorded completion date: the spec file's last commit is the best evidence.
        sp["completed"] = sp["fm"].get("completed") or (
            (file_date(repo, art / "specs" / sp["file"]) or sp["modified"]) if sp["done"] else None)

    for st in stories:
        mine = [sp for sp in specs if sp["story"] and sp["story"] == st["fm"].get("id")]
        if mine:
            if all(sp["done"] for sp in mine):
                st["state"] = "done"
            elif any(sp["done"] or sp["status"] == "in-progress" for sp in mine):
                st["state"] = "in_progress"
            else:
                st["state"] = "ready"
            st["finished"] = max((sp["completed"] or "" for sp in mine), default="")
        elif st["status"] in DONE:
            st["state"], st["finished"] = "done", st["modified"]
        elif st["status"] in ("open", "draft", "ready", ""):
            st["state"] = "not_specced"
        else:
            st["state"] = "unknown"  # says "specced" but no spec can be tied to it

    story_epic = {st["fm"].get("id"): st["fm"].get("epic") for st in stories}

    for ep in epics:
        kids = [st for st in stories if st["fm"].get("epic") == ep["fm"].get("id")]
        states = [st["state"] for st in kids]
        ep["stories_done"] = f"{states.count('done')}/{len(kids)}"
        if ep["status"] in DONE or (kids and all(s == "done" for s in states)):
            ep["state"] = "done"
            ep["finished"] = max((st.get("finished", "") for st in kids), default="") or ep["modified"]
        elif not kids:
            ep["state"] = "no_stories_yet"
        elif any(s in ("done", "in_progress") for s in states):
            ep["state"] = "in_progress"
        elif "unknown" in states:
            ep["state"] = "unknown"
        else:
            ep["state"] = "not_started"

    def epic_row(ep: dict) -> dict:
        row = {"id": ep["fm"].get("id"), "title": ep["title"], "state": ep["state"],
               "stories_done": ep["stories_done"], "created": ep["fm"].get("created")}
        if ep["fm"].get("initiative"):
            row["initiative"] = ep["fm"]["initiative"]
        if ep["state"] != "done":
            row["goal"] = ep["goal"]
        else:
            row["finished"] = ep.get("finished")
        return row

    def spec_row(sp: dict) -> dict:
        row = {"number": sp["fm"].get("number"), "title": sp["title"], "status": sp["status"]}
        if sp["story"]:
            row["story"], row["epic"] = sp["story"], story_epic.get(sp["story"])
        if sp["done"]:
            row["completed"] = sp["completed"]
        else:
            row["git_evidence"] = spec_evidence(repo, art, trunk, sp)
        return row

    # Most recent finished work regardless of the window, so every project has a "last done".
    latest = sorted((sp for sp in specs if sp["done"]), key=lambda sp: sp["completed"] or "", reverse=True)[:5]
    for sp in latest:
        if not sp["fm"].get("completed"):  # no recorded date: use the spec file's last commit
            sp["completed"] = file_date(repo, art / "specs" / sp["file"]) or sp["completed"]
    done_epics = sorted((ep for ep in epics if ep["state"] == "done"), key=lambda ep: ep.get("finished") or "", reverse=True)[:3]

    open_epics = [ep for ep in epics if ep["state"] != "done"]
    recent = sorted((sp for sp in specs if sp["done"] and (sp["completed"] or "") >= since_s),
                    key=lambda sp: sp["completed"], reverse=True)
    counts: dict[str, int] = {}
    for sp in specs:
        counts[sp["status"] or "none"] = counts.get(sp["status"] or "none", 0) + 1
    return {
        "spec_counts": counts,
        "specs_not_done": [spec_row(sp) for sp in specs if not sp["done"]],
        "specs_completed_since": [spec_row(sp) for sp in recent[:40]],
        "latest_completed_specs": [spec_row(sp) for sp in latest],
        "latest_finished_epics": [epic_row(ep) for ep in done_epics],
        "newest_spec_number": max((sp["fm"].get("number") or "" for sp in specs), default=""),
        "high_priority_open_stories": [
            {"id": st["fm"].get("id"), "title": st["title"], "state": st["state"]}
            for st in stories if st["fm"].get("priority", "").lower() == "high" and st["state"] != "done"
        ],
        "epics_finished_since": [epic_row(ep) for ep in epics
                                 if ep["state"] == "done" and (ep.get("finished") or "") >= since_s],
        "epics_not_done_count": len(open_epics),
        "epics_not_done": [epic_row(ep) for ep in open_epics[-10:]],
        "initiatives": [{"id": i["fm"].get("id"), "title": i["title"], "goal": i["goal"],
                         "epics": [epic_row(ep) | {"goal": ""} for ep in epics
                                   if ep["fm"].get("initiative") == i["fm"].get("id")]}
                        for i in inits],
    }


def collect_planning_docs(repo: Path, art: Path, configured: str) -> list[dict]:
    """Roadmap first, then whatever else describes direction. Any format; the model reads it as prose."""
    found: list[tuple[str, Path, int]] = []
    roadmaps = [repo / configured, art / "roadmap.md"]
    if (art / "roadmaps").is_dir():
        roadmaps += sorted((art / "roadmaps").glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:2]
    found += [("roadmap", p, ROADMAP_CHAR_LIMIT if i == 0 else OTHER_DOC_CHAR_LIMIT) for i, p in enumerate(p for p in roadmaps if p.is_file())]
    found += [("vision", p, OTHER_DOC_CHAR_LIMIT) for p in (repo / "vision.md", art / "vision.md")]
    found += [("backlog", p, OTHER_DOC_CHAR_LIMIT) for p in (art / "idea-backlog.md", repo / "backlog.md")]
    docs, seen = [], set()
    for kind, path, limit in found:
        if not path.is_file() or path in seen:
            continue
        seen.add(path)
        text = path.read_text(errors="replace")
        docs.append({"kind": kind, "file": str(path.relative_to(repo)),
                     "last_changed": file_date(repo, path) or date.fromtimestamp(path.stat().st_mtime).isoformat(),
                     "text": text[:limit] + ("\n[cut]" if len(text) > limit else "")})
    return docs


def collect(cfg: dict, day: date) -> dict:
    prev = previous_day(day)
    since = prev or day - timedelta(days=int(cfg.get("window_days", 3)))
    authors = cfg.get("me", {}).get("authors", [])
    default_artifacts = cfg.get("me", {}).get("artifacts", f".artifacts/{getpass.getuser()}")
    repos = []
    for r in cfg.get("repo", []):
        repo = cfg["_workdev"] / r["path"]
        entry = {"name": r["name"], "notes": r.get("notes", "")}
        if "pin" in r:
            entry["pin"] = r["pin"]
        if not repo.is_dir():
            entry["error"] = f"repo folder not found: {r['path']}"
        else:
            art = repo / r.get("artifacts", default_artifacts)
            entry["git"] = collect_git(repo, r.get("trunk", "main"), authors, since)
            trunk = r.get("trunk", "main")
            entry["work"] = collect_work(repo, art, trunk, since)
            entry["planning_docs"] = collect_planning_docs(repo, art, r.get("roadmap", "roadmap.md"))
            entry["releases"] = collect_releases(repo, trunk, day - timedelta(days=CLIENT_WINDOW_DAYS))
        repos.append(entry)
        log(f"collect: {r['name']}")
    previous = json.loads((day_dir(prev) / "briefing.json").read_text()) if prev else None
    return {"today": day.isoformat(), "weekday": f"{day:%A}", "since": since.isoformat(),
            "repos": repos, "previous_briefing": previous}


# ------------------------------------------------------------- synthesize

def call_claude(prompt: str, context: str) -> str:
    """Headless `claude -p` on the subscription, no tools, neutral working directory."""
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    argv = ["claude", "-p", prompt, "--output-format", "text", "--tools", "", "--strict-mcp-config"]
    with tempfile.TemporaryDirectory() as cwd:
        result = subprocess.run(argv, input=context, env=env, cwd=cwd, timeout=CLAUDE_TIMEOUT_SECONDS,
                                capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"claude exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def parse_sections(text: str, need_project: bool) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise SystemExit("model reply had no JSON object")
    data = json.loads(text[start:end + 1])
    for section in SECTIONS:
        items = data.get(section)
        if not isinstance(items, list):
            raise SystemExit(f"reply is missing the '{section}' list")
        for item in items:
            if not item.get("headline") or (need_project and not item.get("project")):
                raise SystemExit(f"'{section}' has an item without project or headline")
            item["details"] = [str(d) for d in item.get("details") or []]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(item.get("date") or "")):
                item["date"] = None
    return data


def parse_briefing(text: str, repo_names: list[str]) -> dict:
    data = parse_sections(text, need_project=True)
    data.setdefault("priority", [{"project": n, "why": ""} for n in repo_names])
    return data


def synthesize(context: dict) -> dict:
    reply = call_claude((ROOT / "prompt.md").read_text(), json.dumps(context, ensure_ascii=False))
    return parse_briefing(reply, [r["name"] for r in context["repos"]])


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def synthesize_clients(context: dict, folder: Path) -> None:
    """One call per project, each seeing only its own project, so no page can mention another client's work."""
    out = folder / "clients"
    out.mkdir(exist_ok=True)
    prompt = (ROOT / "client-prompt.md").read_text()
    since = (date.fromisoformat(context["today"]) - timedelta(days=CLIENT_WINDOW_DAYS)).isoformat()
    repos = [r for r in context["repos"] if "error" not in r]

    def one(repo: dict) -> None:
        project = {"today": context["today"], "since": since, "project": repo}
        data = parse_sections(call_claude(prompt, json.dumps(project, ensure_ascii=False)), need_project=False)
        data["project"] = repo["name"]
        data["release_note"] = repo.get("releases", {}).get("note")
        (out / f"{slug(repo['name'])}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))

    with ThreadPoolExecutor(max_workers=len(repos) or 1) as pool:
        futures = {pool.submit(one, r): r["name"] for r in repos}
    for future, name in futures.items():
        try:
            future.result()
            log(f"clients: wrote {name}")
        except (SystemExit, Exception) as err:  # one failed page must not cost the others or the briefing
            log(f"clients: {name} failed: {err}")


# ----------------------------------------------------------------- render

def embed(data: object) -> str:
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def render(day: date) -> Path:
    folder = day_dir(day)
    briefing = json.loads((folder / "briefing.json").read_text())
    context = json.loads((folder / "context.json").read_text())
    prev = previous_day(day)
    clients = []
    for path in sorted((folder / "clients").glob("*.json")):
        data = json.loads(path.read_text())
        clients.append({"project": data["project"], "href": f"clients/{path.stem}.html", "note": data.get("release_note")})
        page_data = {"date": day.isoformat(), "client": data["project"], "briefing": data}
        (folder / "clients" / f"{path.stem}.html").write_text(page(page_data, day))
    payload = {"date": day.isoformat(), "since": context["since"], "previous": prev.isoformat() if prev else None,
               "briefing": briefing, "clients": clients}
    out = folder / "briefing.html"
    out.write_text(page(payload, day))
    render_index()
    return out


def page(payload: dict, day: date) -> str:
    return (ROOT / "template.html").read_text().replace("__DATE__", day.isoformat()).replace("__DATA__", embed(payload))


def render_index() -> None:
    rows = []
    for folder in sorted(BRIEFINGS.glob("????-??-??"), reverse=True):
        if not (folder / "briefing.html").exists():
            continue
        now = json.loads((folder / "briefing.json").read_text()).get("now") or [{}]
        rows.append({"date": folder.name, "project": now[0].get("project", ""), "headline": now[0].get("headline", "")})
    page = (ROOT / "index-template.html").read_text().replace("__DATA__", embed(rows))
    (BRIEFINGS / "index.html").write_text(page)


# -------------------------------------------------------------------- cli

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("stage", choices=["run", "collect", "synthesize", "clients", "render", "deliver"],
                        help="clients rebuilds only the client pages, from today's context.json")
    parser.add_argument("--force", action="store_true", help="rebuild even if today's briefing exists")
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    parser.add_argument("--date", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD (default today)")
    args = parser.parse_args()
    folder = day_dir(args.date)
    html_path = folder / "briefing.html"

    if args.stage == "run" and html_path.exists() and not args.force:
        log("today's briefing already exists; use --force to rebuild")
        return 0
    if args.stage in ("run", "collect"):
        context = collect(load_config(), args.date)
        (folder / "context.json").write_text(json.dumps(context, indent=1, ensure_ascii=False))
        log(f"collect: wrote context.json ({(folder / 'context.json').stat().st_size // 1024} KB)")
    if args.stage in ("run", "synthesize"):
        context = json.loads((folder / "context.json").read_text())
        log("synthesize: asking claude")
        (folder / "briefing.json").write_text(json.dumps(synthesize(context), indent=1, ensure_ascii=False))
    if args.stage in ("run", "clients"):
        log("clients: asking claude, one call per project")
        synthesize_clients(json.loads((folder / "context.json").read_text()), folder)
    if args.stage in ("run", "clients", "render"):
        log(f"render: wrote {render(args.date)}")
    if args.stage in ("run", "deliver") and not args.no_open:
        subprocess.run(["open", str(html_path.resolve())], check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
