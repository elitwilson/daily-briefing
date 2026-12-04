# Improvements to aim for

Roughly in order of how much they would sharpen the page.

## Data the briefing cannot see yet
- **Repos without a current roadmap.** Future falls back to `vision.md` milestones, backlogs and unstarted epics, which is coarse.
- **Issues and priorities.** No issue tracker is read. Priority comes from recency, unmerged work, ready specs, the story `priority` field, and `pin` in `config.toml`.
- **Work that is not agent work.** Decisions being waited on, deploys, reviews and meetings are not recorded anywhere the collector reads.
- **Ownership in shared projects.** A team roadmap covers everyone's work; a sentence in `notes` is all the model has to know which part is yours.

## Tracking that drifts in the repos
- **Story and epic status never rolls up.** The collector derives it from the specs beneath them.
- **Spec status is wrong where work sits on an unmerged branch.** The "mark complete" commit lives on the feature branch, so trunk still says `ready`. The collector checks git for every spec not marked done, and the prompt tells the model to believe git over the status.
- **Specs without a `story:` key** are tied to stories by matching file names, which will miss some.
- **Specs without a `completed:` date** fall back to the file's modified time.

## The tool itself
- No tests yet; this is one script.
- Branches older than 120 days are ignored when listing unmerged work.
- The roadmap is cut at 14,000 characters per repo.

## Ideas not yet started
- **Learning from feedback.** A small note box on the page for "you missed X" or "do Y next time". This needs a local server, because a `file://` page can't save. A `claude -p` step would sort each note into a judgment fix (added to a lessons file the briefing reads), a project fact (added to that repo's `notes`) or a data gap (a proposed collector change for a human to apply). Lessons would be merged rather than appended, with each change committed to a local-only git repo for personal state. Replaying a past `context.json` would show whether a lesson helped.
- **Viewing on iPhone.** Serve the same local server over Tailscale and add it to the home screen, which keeps it off the public internet. Fallbacks: a read-only copy in iCloud Drive, or the same Wi-Fi only. A native app isn't worth it.
- **Meeting notes as a supplement.** Notes say what you meant to do, not what happened, so the briefing never reads them raw. One `claude -p` step extracts only what git and planning files can't show: promises you made, requests not yet planned, what you're waiting on, and changes of direction. Most meetings yield nothing, and each item keeps its meeting date. The briefing gets that list with strict rules: artifacts decide what's true; drop an item the artifacts already cover or git shows done; at most one dated detail per project; never a headline or a Past item; never on client pages. For a Google Doc in a Workspace account that may block third-party apps, an Apps Script can save a plain-text copy each night to a folder that Drive for desktop syncs. Try the extraction once on a manual export before building access.
