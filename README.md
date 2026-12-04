# Work daily briefing

Opens a Past / Now / Future page in the browser each weekday morning to jog my memory on where each project stands.

## How it works

    collect  ->  synthesize  ->  render  ->  deliver

- **collect** (no LLM): for each repo in `config.toml`, reads git activity, the planning-artifact work items (`.artifacts/<you>` by default), and the roadmap file. Writes `context.json`.
- **synthesize**: one `claude -p` call (subscription, no tools) with `prompt.md` and the context. Writes `briefing.json`.
- **render**: fills `template.html`. Writes `briefing.html` and refreshes `briefings/index.html`.
- **deliver**: `open`s the page.

Every day is kept in `briefings/YYYY-MM-DD/`. `briefings/index.html` lists them all.

## Setup

    cp config.example.toml config.toml        # then list your repos

## Commands

    uv run --script briefing.py run            # everything; skips if today's page exists
    uv run --script briefing.py run --force    # rebuild today
    uv run --script briefing.py collect        # one stage: collect | synthesize | render | deliver
    scripts/install-launchd.sh                 # weekdays 07:05; rerun after moving the folder
    scripts/uninstall-launchd.sh
    launchctl kickstart gui/$(id -u)/com.work-daily-briefing   # run the scheduled job now

Logs: `~/Library/Logs/work-daily-briefing/`.

## Tuning

- `config.toml` (git-ignored; start from `config.example.toml`): the repo list, each repo's trunk branch, roadmap path, optional `pin`, and `notes`. Notes are standing facts (who owns what, branch habits) the model reads every morning.
- `prompt.md`: what goes in each section, the priority order, and the length limits.
- `template.html`: the look.

## What the collector relies on

- Spec status in front matter is accurate. Story and epic state is worked out from the specs beneath them, because their own `status` is not kept current.
- Roadmaps are passed to the model as text, so any format works. Until a repo has `roadmap.md` at its root, the collector falls back to `roadmap.md` in the artifacts folder, then the newest file in its `roadmaps/`.
- "Past" covers everything since the previous briefing (so Monday covers the weekend).

## Known gaps

See `IMPROVEMENTS.md`.
