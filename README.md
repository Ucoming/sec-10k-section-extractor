# SEC EDGAR 10-K Section Extractor

Extract **Item 1 Business, Item 1A Risk Factors, Item 1B Unresolved Staff Comments, Item 1C Cybersecurity, and Item 7 Management’s Discussion and Analysis (MD&A)** from local SEC EDGAR Form 10-K filings. The Python CLI reads standalone HTML, plain-text filings, SEC complete-submission TXT, and annual ZIP archives. It writes one JSONL record per filing and runs locally without an API key.

## Quick start

Open a terminal in the repository root. Use Python 3.11 or later.

```sh
python -m pip install -r tenk_extractor/requirements.txt
python -m tenk_extractor path/to/10-k-archives --years 2024 --limit 20 --output sections.jsonl
```

Pass one ZIP file or one filing instead of a directory to process it directly. The output path must be a new file. When the input is a directory, `--years` matches the leading four digits in annual ZIP filenames. `--limit` caps the number of source files across the run.

### Example output

This is a shortened JSONL record from the [Alerus Financial 2019 Form 10-K](https://www.sec.gov/Archives/edgar/data/903419/000155837020003143/alrs-20191231x10k.htm). Its Item 1B header uses the punctuation `ITEM 1.B.`.

```json
{"member":"alrs-20191231x10k.htm","format":"html","sections":{"1B":{"status":"none","text":"ITEM 1.B. UNRESOLVED STAFF COMMENTS\nNone.","method":"toc_anchor","offsets":[249218,249268]}}}
```

Each result records its archive member and source SHA-256. Section offsets refer to the rendered primary filing text. Status values distinguish extracted text, explicit `none`, `not_applicable`, `omitted`, and `incorporated_by_reference` statements, as well as `absent` and `review`. Text incorporated by reference is identified through the in-filing statement. Table text is retained as text.

## How the sections are located

The extractor uses table-of-contents anchors, complete section captions, filing order, and Part boundaries. It recognizes headings such as `ITEM 1.B.` and `1A. RISK FACTORS`. For ambiguous HTML boundaries it can ask [EdgarTools](https://github.com/dgunning/edgartools) and [sec2md](https://github.com/lucasastorian/sec2md) for candidates. It accepts a fallback only when both ends match a unique candidate interval in the source. The returned text is always taken from that source interval. Pass `--engines` with no values to use the structural rules alone.

## Full-text validation

We audited 64 randomly sampled HTML filings from fiscal years **2019–2026**, eight per year. Reference boundaries and filing states were established by reviewing the source. Scoring compared the entire section after whitespace and limited encoding normalization, including punctuation, numbers, and table text. The audit covers rendered text and section status. It does not score table layout or linked exhibits.

| Evaluation | Full text and state matched | Correctly marked absent |
| --- | ---: | ---: |
| All 64 sampled filings, including samples used for fixes | 284 of 284 | 36 of 36 |
| 8 new filings drawn after the final fix | 36 of 36 | 4 of 4 |

The numerator includes explicit filing statements as well as narrative sections. The benchmark comprises sampled HTML filings. See the [sample manifest](tenk_validation/random_content_sample.json), [final fresh-sample results](tenk_validation/random_content_results_fresh.json), and [validation guide](tenk_validation/README.md).
