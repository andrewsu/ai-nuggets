# Source recipes

Use what the show's PROMPT.md asks for. If an MCP connector for a source is
available in this session (PubMed, bioRxiv, etc.), prefer it; otherwise use
the HTTP recipes below with `curl`. Put downloads in `$AI_NUGGETS_HOME/.scratch/`.

**A failed source must not abort the run.** Retry once after ~30 seconds if
the failure looks transient, then move on with the other sources and record
the gap in the run summary. Skipping the day is for when the *content* bar is
not met, not for outages.

## bioRxiv / medRxiv

- Listing (whole window, not a sample):
  `curl -s 'https://api.biorxiv.org/details/biorxiv/<START>/<END>/<CURSOR>'`
  with dates as `YYYY-MM-DD` and cursor starting at `0`. Each page holds up
  to 100 records; keep paging (cursor += 100) until you have
  `messages[0].total` records. A 4-day window is typically 800–1,400
  preprints. Filter the *entire* collection by the show's keywords on title
  + abstract, and optionally by `category`.
  For medRxiv use `/details/medrxiv/...`.
- Full text: `www.biorxiv.org` is behind Cloudflare and refuses direct
  fetches (including WebFetch). Use the bundled helper:
  `python3 <scripts>/fetch_preprint.py <url-or-doi>`, where `<scripts>` is the plugin scripts folder named in SKILL.md.
  If it says only the abstract was retrieved, the full text is not yet
  available: defer the item.
- Links: `https://www.biorxiv.org/content/<doi>v<version>` using the exact
  DOI the API returned.

## arXiv

- Listing, one combined query (the API allows one request per 3 seconds;
  don't fan out per category):
  `curl -s 'https://export.arxiv.org/api/query?search_query=cat:cs.AI+OR+cat:q-bio.QM&sortBy=submittedDate&sortOrder=descending&max_results=200'`
  Use `https://` (http redirects and counts against the limit). If you need a
  second call, `sleep 4` first. On HTTP 429, wait 60 s once, then fall back
  to a `site:arxiv.org` web search.
- Full text: WebFetch `https://arxiv.org/pdf/<id>`; fall back to
  `https://arxiv.org/abs/<id>`.

## PubMed

- Search (server-side filtering; the daily volume is large):
  `curl -s 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term=<TERMS>&reldate=5&datetype=pdat&retmax=200&retmode=json'`
  then `esummary.fcgi?db=pubmed&id=<PMIDS>&retmode=json` for titles, or
  `efetch.fcgi?db=pubmed&id=<PMIDS>&rettype=abstract&retmode=text` for
  abstracts. Stay under 3 requests per second.
- Full text: PubMed Central (`https://pmc.ncbi.nlm.nih.gov/articles/<PMCID>/`)
  for open-access work; otherwise look for a preprint of the same work.

## Journals

WebFetch the article page. On an auth wall (`idp.nature.com`,
`auth.elsevier.com`, ScienceDirect, etc.) look for a preprint of the same
work and read that. If there is none, the item is unobtainable.

## News, press releases, product launches

Use WebSearch restricted to the show's window, then WebFetch the primary
announcement plus any technical companion (paper, model card, README).
Prefer the primary source over coverage of it.

## Recency

Apply each source's window from PROMPT.md strictly, using posting or
announcement dates, not crawl dates.
