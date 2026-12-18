---
name: new-show
description: Create a new AI Nuggets podcast show, or retune an existing one, by interviewing the user about their research interests and writing the show's brief (PROMPT.md). Use when the user wants a new podcast/show/feed, or wants to change what a show covers, its sources, length, tone or voice ("make it shorter", "more about X", "stop covering Y").
argument-hint: "[show-slug]"
---

# Create or retune a show

Plugin scripts folder: `${CLAUDE_PLUGIN_ROOT}/scripts` (called `<scripts>` below).
Tool: `python3 <scripts>/nuggets.py`. Workspace: `$AI_NUGGETS_HOME`, default
`~/nuggets`. If the workspace does not exist, run the `setup` skill first.

The brief (`shows/<slug>/PROMPT.md`) is the most important file in the
system: it decides what every episode is about. A vague brief makes vague
episodes. Spend the effort here.

## Retuning an existing show

If the show exists (`nuggets.py list-shows`), read its `PROMPT.md` and
`notes.md`, make the change the user asked for, show them the edited
section, and add a dated line to `notes.md` saying what changed and why.
Voice changes go in `show.json` under `"tts"` (e.g.
`{"provider": "elevenlabs", "voice": "<id>"}`); test with
`nuggets.py tts-sample --show <slug>` before saving. Done.

## Creating a show: the interview

Ask a few questions at a time, conversationally, and offer concrete
options. Cover:

1. **Who is it for?** Their role and field, and how expert they are. (It
   can be for someone else, such as a colleague or a lab.)
2. **What should it cover?** Specific topics, methods, organisms, diseases,
   drug classes, technologies. Ask for two or three recent papers or stories
   they wished they hadn't missed: these sharpen the brief more than any
   description. Also ask what to avoid.
3. **Which sources?** Suggest a set based on the field: bioRxiv/medRxiv
   (life sciences), arXiv (CS/ML/quantitative), PubMed (published
   biomedical work), ChemRxiv, specific journals, news outlets (e.g. STAT,
   Endpoints, Fierce Biotech for industry), company or funder press pages.
4. **Shape:** a single deep pick per day (the original AI Nuggets format)
   or a roundup of several items with one spotlight.
5. **Length and cadence:** typically 4–8 minutes. Convert to a word cap at
   about 150 words per minute. Daily, or weekdays only.
6. **Tone:** opinionated vs. neutral, skeptical, casual vs. formal.
7. **Name:** suggest two or three titles and a slug (lowercase, hyphens).

Then draft the keyword list and the per-source recency windows yourself
(defaults: 4 days for preprints, 5 for PubMed, 3 for news) and show them.

## Creating a show: writing it

1. `nuggets.py new-show <slug> --title "<Title>" --description "<one sentence>" --author "<name>"`
2. Fill in `shows/<slug>/PROMPT.md`, replacing every placeholder comment
   in the template with specifics from the interview. Be concrete: name
   subject areas, arXiv categories, PubMed query terms, outlets, keywords and
   the example papers they gave (as "the kind of item we want").
3. Show them the finished brief and ask for corrections.
4. If they want a different voice for this show than the default, set it in
   `shows/<slug>/show.json` under `"tts"` and test with
   `nuggets.py tts-sample --show <slug>`.
5. Offer to make the first episode now with the `make-episode` skill.
   If schedules are already set up, remind them that the new show needs
   adding to the schedule (`schedule` skill).
