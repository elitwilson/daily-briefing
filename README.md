# Work daily briefing

Opens a Past / Now / Future page in the browser each weekday morning to jog my memory on where each project stands.

## How it works

    collect  ->  synthesize  ->  render  ->  deliver

- **collect** (no LLM): for each repo in `config.toml`, reads git activity, the planning-artifact work items (`.artifacts/<you>` by default), and the roadmap file. Writes `context.json`.
- **synthesize**: one `claude -p` call (subscription, no tools) with `prompt.md` and the context. Writes `briefing.json`.
- **clients**: one `claude -p` call per project with `client-prompt.md`, each given only that project's context so no page can mention another client's work. Writes `clients/<project>.json`.
- **render**: fills `template.html`. Writes `briefing.html`, one `clients/<project>.html` per project, and refreshes `briefings/index.html`.
- **deliver**: `open`s the page.

Every day is kept in `briefings/YYYY-MM-DD/`. `briefings/index.html` lists them all.

## Client views

The daily page is for you. Its "Client views" links open one project's page written for that project's client, for screen sharing: what was released in the past week and what it changed, what is on deck, and broad themes ahead. Arrows, space and Page Up/Down step through the sections; Esc returns to the daily page.

To fix wording before a meeting, click the faint ✎ in the bottom-right corner: dates, headlines and bullets become editable, and bullets can be added or removed. Edits are saved in this browser's localStorage for that day and project only, never in the JSON, and are dropped if the page is rebuilt with different text. Reset discards them.

Releases are read from tags (`vX.Y.Z`, or environment-prefixed like `test-X.Y.Z`). Where a release went comes from deploy-record commits whose subject contains `update YAML files for <tag>`. A repo without matching tags gets a note under its link.

## Setup

    cp config.example.toml config.toml        # then list your repos

## Commands

    uv run --script briefing.py run            # everything; skips if today's page exists
    uv run --script briefing.py run --force    # rebuild today
    uv run --script briefing.py clients        # rebuild only the client pages from today's context
    uv run --script briefing.py collect        # one stage: collect | synthesize | clients | render | deliver
    scripts/install-launchd.sh                 # weekdays 07:05; rerun after moving the folder
    scripts/uninstall-launchd.sh
    launchctl kickstart gui/$(id -u)/com.work-daily-briefing   # run the scheduled job now

Logs: `~/Library/Logs/work-daily-briefing/`.

## Tuning

- `config.toml` (git-ignored; start from `config.example.toml`): the repo list, each repo's trunk branch, roadmap path, optional `pin`, and `notes`. Notes are standing facts (who owns what, branch habits) the model reads every morning.
- `prompt.md`: what goes in each section, the priority order, and the length limits.
- `client-prompt.md`: the same for client pages, including what a client should never see.
- `template.html`: the look.

## What the collector relies on

- Spec status in front matter is accurate. Story and epic state is worked out from the specs beneath them, because their own `status` is not kept current.
- Roadmaps are passed to the model as text, so any format works. Until a repo has `roadmap.md` at its root, the collector falls back to `roadmap.md` in the artifacts folder, then the newest file in its `roadmaps/`.
- "Past" covers everything since the previous briefing (so Monday covers the weekend).

## Known gaps

See `IMPROVEMENTS.md`.
