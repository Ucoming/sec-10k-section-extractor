# Full-text validation

The benchmark sampled eight filings per fiscal year from 2019 through 2026 without replacement. The four groups contain 24, 16, 16, and 8 filings. The last group, `fresh`, was drawn after the final source-code change. All 64 primary documents were HTML. Older groups were replayed on the same final extractor.

| Group | Filings | Correct complete text and status | Correctly absent |
| --- | ---: | ---: | ---: |
| `tuning` | 24 | 107 | 13 |
| `holdout` (subsequently used for fixes) | 16 | 70 | 10 |
| `confirmation` (subsequently used for fixes) | 16 | 71 | 9 |
| `fresh` | 8 | 36 | 4 |

[`random_content_sample.json`](random_content_sample.json) identifies each input by ZIP basename, member name, member offset, and SHA-256. The `random_content_references_*.json` files contain independently reviewed reference intervals in the rendered filing. The `random_content_results_*.json` files record section status, character counts, and SHA-256 for both normalized texts. Whitespace and limited Unicode representation differences are normalized. Punctuation, signs, numbers, word order, and visible table text are compared.

The original evaluation used local annual SEC filing archives. Exact replay requires those archives with matching member bytes and offsets. The manifest contains filing identifiers and file hashes. Source filings are read into a temporary cache on replay.

```sh
python -m pip install -r tenk_extractor/requirements.txt beautifulsoup4==4.15.0
python tenk_validation/random_content_audit.py fresh --prepare path/to/10-k-archives
python tenk_validation/random_content_audit.py fresh
```

To repeat the other groups, substitute `tuning`, `holdout`, or `confirmation` for `fresh` in both commands. Add `--review` in a separate invocation to inspect candidate heading context.

The original report files record the initial release's `core.py` hash, `8c7d4373f3b33cd00ddaa9257351b3df183b3ac9c0f0159aab330f57b1cb38b5`.

## Version 0.2.0 review and regression tests

Completed November 27, 2026 (Pacific time). The four `review_results_*.json` files for `tuning`, `holdout`, `confirmation`, and `fresh` preserve the 0.2.0 replay of the earlier 64 filings. Those results contain 191 narrative sections, 93 explicit filing statements, and 36 correctly recognized absences. The eight `fresh` filings were held out from the initial fixes and are regression cases for 0.2.0. Only two of the 284 sections used the EdgarTools fallback. The sec2md fallback was not used on these 64 filings.

The reference renderer traverses the HTML separately but uses the same lxml parsing library as the production renderer. The scores measure agreement with reviewed boundaries, status labels, and the two text renderings. Both renderings retaining the same incorrect character was possible in the initial release. Version 0.2.0 normalizes Windows-1252 controls for the text comparison. The standalone tests assert literal expected output independently of either reference renderer.

| Additional check | Result |
| --- | --- |
| Earlier 22 local filings from 1994–2018 | 64 exact section-and-status matches and 46 correctly absent, including 45 decisions on 9 plain-text filings |
| Five FY 2025 semiconductor filings | 21 exact text-and-status matches and 4 expected manual reviews, all in Intel's cross-reference index |
| Regression tests with literal expected output | 6 passed, including heading punctuation, HTML entities, short status statements, form variants, indexes, metadata, and resumable parallel output |
| Real ZIP resumability and summary | 4 records extracted from the 1994 and 2019 archives, then 6 appended using `--resume` with a third worker and a year-level summary |

Intel's index contains an explicit Item 1B `None` statement. For Items 1, 1A, 1C, and 7 the source maps topics to pages and the extractor reports `review`; it skips the index text as a section body. `sector_results.json` lists the accession numbers and primary SEC URLs for all five filings. The sector check supports either the original ZIP or a directory of the five HTML documents using their SEC filenames. [Intel FY 2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/50863/000005086326000011/intc-20251227.htm)

The 34 ZIP catalogs contain 197,811 member filenames labeled `10-K`, including modern and older fiscal years. That inventory verifies filenames. Submission metadata inside the documents can provide a more specific form label. The full-corpus section-status summary remains to be run. The original 64- and 22-filing replays use the matching local ZIPs. The semiconductor cases include public SEC accession provenance.

```sh
python -m unittest discover -s tests -v
python tenk_validation/random_content_audit.py fresh --prepare path/to/10-k-archives
python tenk_validation/random_content_audit.py fresh --report review_results_fresh
python tenk_validation/random_content_audit.py legacy --prepare path/to/10-k-archives
python tenk_validation/random_content_audit.py legacy --report review_results_legacy
python tenk_validation/sector_audit.py --filings-dir path/to/edgar-primary-filings
```

The 0.2.0 extractor's `core.py` SHA-256 is `5fc04085070d8def932b46064aed21458806642991e8b31c9a0aacc95f2a2c3e`.

## Version 0.2.1 follow-up fixes

November 27, 2026 (Pacific time). The regression tests cover the original issues with compact `PART I—ITEM 1` headings, short Item 1B and MD&A declarations, misleading `Type:` fields within the filing body, reporting-year summaries for standalone files, and source-code changes during resumable runs. Ten test methods passed. A separate CLI test changed `core.py` in a temporary copy without changing the version string. The CLI rejected `--resume` and preserved the existing JSONL byte for byte.

The same 86 earlier filings gave 348 exact section-and-status matches and 82 correct absences. Their `v021_results_*.json` records include `fresh`, `tuning`, `holdout`, `confirmation`, and `legacy`. As before, the 22 legacy filings include documents used during development of the first release.

After the production code was frozen, 13 further filings were randomly drawn from selected fiscal years, one per year in 1993–1999, 2002, 2008, 2018, 2019, 2023, and 2025. Their source hashes are distinct from the earlier benchmark and reference samples. Five were plain text and eight were HTML. The manually checked reference ranges gave **38 exact text-and-status matches and 27 correct absences**. The 38 matches comprise 30 narrative sections and eight statements. The Upwork Item 1 reference was corrected after re-reading its end against the filing. `PART I` is repeated before Item 1A, and the reference originally counted that repeated header in Item 1. Production code stayed frozen. EdgarTools timed out on the Prosperity Bancshares filing and sec2md supplied the usable boundary candidates. See [new-sample results](v021_results_post_fix.json) and [reference ranges](random_content_references_post_fix.json).

The five-company semiconductor replay still showed 21 exact matches and four intended review flags. Intel's Items 1, 1A, 1C, and 7 require separate review because the index links to page ranges. See [semiconductor replay](v021_sector_results.json).

For the first seven complete archive years, 1993–1999, the default engines processed 225 filings with zero file-level errors. There were 244 `review` decisions, all in 1999 and all marked `unverified_boundaries`. This was a coverage scan rather than a correctness audit. The 1999 archive alone contains 195 files, giving 244 review decisions out of 975 Item decisions. Coverage varies by vintage, and a full 197,811-file scan is still pending. [Early archive coverage summary](v021_coverage_1993_1999.json)

A separate default-engine throughput and coverage run processed the first 120 members of the 2024 ZIP in archive order. Its 600 Item decisions included 20 `review` flags, all `unverified_boundaries`, with zero file-level errors. This run took approximately 314 seconds with one worker, compared with 106 seconds for the 225 older files. The 2024 prefix is a convenience run for coverage and performance, with a selection rule distinct from the manually reviewed random sample. [2024 prefix coverage summary](v021_coverage_2024_prefix.json)

```sh
python -m unittest discover -s tests -v
python tenk_validation/random_content_audit.py post_fix --prepare path/to/10-k-archives
python tenk_validation/random_content_audit.py post_fix --report v021_results_post_fix
python -m tenk_extractor path/to/10-k-archives --years 1993 1994 1995 1996 1997 1998 1999 --status-only --output statuses.jsonl --summary status-by-year.json
```

The 0.2.1 extractor's `core.py` SHA-256 is `20a0aabf19ddd24c206c4d0636f5ef6a437377dbcb21d80fdc648ec9d60b69fd`. The CLI separately fingerprints the entire Python package for resumability.

## Version 0.2.2 review and regression tests

Completed November 27, 2026 (Pacific time), using the local annual ZIP archives. The Item 1B fixes use nearby paginated rows to verify a contents-only declaration, prefer verified body text when present, and classify recognizable standalone no-comment statements. Joint-registration attribution checks the archive member CIK against the filing's registrants found in its SEC header and inline XBRL.

| Check | Result |
| --- | --- |
| Re-extracted 99 previously reviewed filings | 386 exact normalized text-and-status matches and 109 correct absences across `v022_results_{tuning,holdout,confirmation,fresh,legacy,post_fix}.json` |
| New random HTML sample, one filing from each fiscal year 2019 through 2026 | 36 exact normalized text-and-status matches and 4 correct absences. The 36 include 24 narrative sections, 8 explicit no-comment or not-applicable statements, and 4 General Instruction J omissions |
| Targeted 2024 archive members | Two exact Item 1B declarations in the contents and 15 verified `none` statuses. The two tested Duke joint-filing members have identical source bytes and distinct verified CIKs |
| ZIP extraction through the CLI | Repackaged four unmodified source members covering both directory declarations and both Duke registrants. The default engine settings and two workers gave the expected Item 1B text, status, and member CIK in all four JSONL records |
| Five-company semiconductor replay | 21 exact matches and 4 review flags for the sections identified only by page ranges in Intel's cross-reference index |
| Regression suite | 12 test methods passed |

The new filings were drawn after the code was frozen, excluding previously reviewed archive members. The resulting source hashes are distinct from the earlier evaluation samples. The raw filing text supplied the manually reviewed boundaries and expected states. Scoring compares normalized full text and state for each item. Targeted cases measure the specific defects and the random sample covers eight filings. A full-corpus accuracy estimate remains unavailable. [New reference ranges](random_content_references_v022_fresh.json) · [New random results](v022_results_v022_fresh.json) · [Targeted results](v022_targeted_results.json) · [Semiconductor replay](v022_sector_results.json)

```sh
python -m unittest discover -s tests -v
python tenk_validation/random_content_audit.py v022_fresh --prepare path/to/10-k-archives
python tenk_validation/random_content_audit.py v022_fresh --report v022_results_v022_fresh
python tenk_validation/review_v022.py path/to/2024_archive.zip
python tenk_validation/sector_audit.py --archive path/to/2025_archive.zip --report v022_sector_results
```

The 0.2.2 `core.py` SHA-256 is `4b501d7dcff709514cf99d33a11fe9f9f3b5c607aabc300b9230b651aedfa89a`.

## Version 0.2.4 readiness check

On November 27, 2026 (Pacific time), the input inventory contained 49,326 archive members for fiscal years 2019–2026, including 49,322 HTML files, three TXT files and one PDF. The PDF produces five `unsupported_pdf` review decisions. The batch trial used the three pinned dependencies and the standard CLI with two workers. It wrote eight filings, resumed with another sixteen, and retained the first eight records byte for byte. The JSONL output for the initial sample was 7.96 MB. Extrapolating its per-year average document sizes to the corresponding archive counts gives approximately 14.3 GiB for the full eight-year set. This is a sample-based disk estimate for the default output options.

The first sample revealed that AEI Income & Growth Fund XXI's Item 7 absorbed its Item 7A when the market-risk heading used an ampersand. Its MD&A contained 113 extra normalized characters. A second sample revealed that two Item 1B sections with correct text had incorrect status labels. Toro used the page footer “Table of Content” and SUIC wrote “Not applicable for smaller reporting companies.” The 0.2.4 tests check those cases as well as narrative text following a short statement. The package SHA-256 is `3b1dfa33aa91e76c0f00c0494a0ddfb05d63f1680202a5ce7b2d9aa3436dbe3e`.

The 40 CLI inputs came from three successive random samples, stratified by fiscal year. In the 24-filing pilot, the first draw in each year was compared with source text. All five decisions were also scored for every filing in the next two eight-filing samples, including the final post-fix holdout. The 0.2.4 run returned 107 exact text-and-state matches and 13 correct absences across the 24 audited filings. The remaining sixteen pilot filings received operational checks. All 40 completed with zero file errors, fallback-engine errors or review flags. The report includes input hashes, reviewed intervals, full-text comparison hashes, and the three earlier-version mismatches. [Readiness results](v024_readiness.json)

The frozen 0.2.4 package also replayed the seven pre-existing benchmark groups. The 107 filings yielded 422 exact text-and-status matches and 113 correct absences. The 75 filings from 2019 onward accounted for 334 matches and 41 absences. The separate five-filing semiconductor replay yielded 21 exact matches and four Intel review decisions. All 17 targeted Item 1B checks and both Duke member attributions passed. The regression suite passed all 14 tests. [Semiconductor replay](v024_sector_results.json) · [Targeted replay](v024_targeted_results.json)
