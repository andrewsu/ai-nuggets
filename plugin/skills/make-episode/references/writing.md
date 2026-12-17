# Writing the episode

Adapted from the production rules of the original AI Nuggets shows. Each
rule here fixed something that went wrong in a real episode.

## The take, not the recap

Center each summary on the **significance** of the work and the **intuition
behind the method**. Specifics (architecture, datasets, sample sizes, effect
sizes, baselines, ablations, limitations) appear **only when they change how
the listener should think about the work**. The audience can read the paper;
the show's value is the judgment. Be opinionated, and say what you would want
to know before trusting the result.

## Read the full text before drafting

Title and abstract are enough to *select* an item, not to *summarize* it.
Abstracts compress or omit the mechanism, the regime where the method works,
the scale of the experiment and the result that makes it interesting.

- Single-pick and spotlight items: full text is mandatory.
- Roundups: full text is mandatory for the lead and for any item whose
  abstract leaves a real question about significance. Short tail mentions can
  rest on a self-contained abstract.

**Full text is an eligibility gate, not a disclosure.** If you cannot read
the full text of an item that needs it, the item is not eligible today. Do
not ship it with "based on the abstract". Pick the next-best item.

Two kinds of unavailability:

- **Not yet available**: typically a preprint posted in the last ~12–36
  hours whose body has not rendered. Defer it: it stays a live candidate on
  later days. Note it in `notes.md` under "Deferred" so the next run checks it.
- **Unobtainable**: paywall with no preprint, request-only, withdrawn. Drop it.

## Writing for the ear

The script is read aloud by a synthetic voice.

- **Never say DOIs, arXiv IDs or URLs.** Links go in the show notes.
- **No tables, bullets or markdown in the `## Script` section.** Use prose
  with spoken transitions ("first", "the second result", "one caveat").
- **No pseudo-headings.** Don't open paragraphs with a label like
  "Architecture." or "The catch." It sounds like a stilted announcement.
  Open with a real sentence instead: "The architecture is where it gets
  interesting: three agents...".
- **Say things the way a person would.** Spell out or rephrase Greek
  letters, symbols, chemical formulas, alphanumeric IDs, tickers and money
  ("about two point four billion dollars", "IL-6" as "I-L six").
- Short and medium sentences. Avoid stacked parentheticals; a listener cannot
  re-read.
- Don't list authors. Name the lab only when it helps place the work.
- Open with what the episode covers in one or two sentences; close with the
  take, not a generic sign-off.

## Accuracy

- Every claim about a paper must come from what you read in it.
- Every link must be a real URL you opened. Never construct a URL from a
  pattern without checking it (bioRxiv DOIs have two prefixes, `10.1101/`
  and `10.64898/`; use the one the bioRxiv API returns).
- Numbers: quote them only if you saw them in the source, and say what they
  measure.
