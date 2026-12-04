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
