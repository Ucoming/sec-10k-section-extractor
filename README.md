# SEC EDGAR 10-K Section Extractor

Extract **Item 1 Business, Item 1A Risk Factors, Item 1B Unresolved Staff Comments, Item 1C Cybersecurity, and Item 7 Management’s Discussion and Analysis (MD&A)** from local SEC EDGAR Form 10-K filings. The Python CLI reads standalone HTML, plain-text filings, SEC complete-submission TXT, and annual ZIP archives. It writes one JSONL record per filing and runs locally without an API key.

## Quick start

Open a terminal in the repository root. Use Python 3.11 or later.

```sh
python -m pip install -r tenk_extractor/requirements.txt
python -m tenk_extractor path/to/10-k-archives --years 2024 --limit 20 --output sections.jsonl
```

You can also pass one ZIP file or one filing. When the input is a directory, `--years` matches the leading four digits in annual ZIP filenames. `--limit` caps the total number of files in the output, including files already present when resuming.

- `--workers 4` processes up to four filings concurrently and keeps input order in the JSONL.
- `--resume` validates the existing JSONL against the input order, extractor version, Python source fingerprint, and options before appending. For ZIP members it checks member path, header offset, size, and CRC. A truncated last line is reported before any appending. Use a new output path when changing extractor versions.
- `--summary status-by-year.json` reports file errors, section statuses, and `unextracted_reasons`. Annual ZIPs are grouped by archive year and standalone filings by the reporting period when available.
- `--status-only` writes metadata and section decisions with offsets in a compact JSONL. Pair it with `--summary` to measure coverage without writing the full sections.
- `--include-rendered-text` includes the complete rendered filing for searches outside the five extracted items.

### Example output

This is a shortened JSONL record from the [Alerus Financial 2019 Form 10-K](https://www.sec.gov/Archives/edgar/data/903419/000155837020003143/alrs-20191231x10k.htm). Its Item 1B header uses the punctuation `ITEM 1.B.`.

```json
{"member":"alrs-20191231x10k.htm","format":"html","sections":{"1B":{"status":"none","text":"ITEM 1.B. UNRESOLVED STAFF COMMENTS\nNone.","method":"toc_anchor","offsets":[249218,249268]}}}
```

Each result records its archive member, source SHA-256, and `extractor_version`. It also supplies `cik`, `accession_number`, `form`, `period_of_report`, and `filing_date` when these can be read from the source or a recognized filename. Unavailable identifiers are `null`. Section offsets refer to the rendered primary filing text. Each extracted section includes `text` and `cleaned_text`. Cleaning removes known patterns such as table-of-contents links and explicit `Page 27 of 120` lines. Standalone page numbers and ordinary running headers can remain, since standalone numbers may also come from tables. Status values distinguish extracted text and explicit `none`, `not_applicable`, `omitted`, and `incorporated_by_reference` statements. A blank section has status `absent` when the source indicates the filing lacks the section, or `unextracted` with a diagnostic `reason` when a source interval could not be recovered. Both blank states omit the text field. The in-filing statement is retained for incorporated material.

For joint filings, `registrant_ciks` lists the CIKs identified in the filing metadata, `filing_cik` records the first one seen, and `member_cik` records the CIK in a recognized archive member name. A match gives that member its own `cik` and `cik_attribution: verified_member`. `joint_unassigned` means multiple registrants were detected and the member could not be attributed. `member_conflict` means the member CIK disagrees with the filing metadata. Both unresolved states return the filing-level CIK as `cik`.

## How the sections are located

Version 0.3.3 uses the filing's own text, links, captions, page markers and Part boundaries. The Python API and CLI share the same native extractor. Its sole external runtime dependency is lxml. All output locations refer to one rendering of the primary document. For stacked exemption-table cells, the extractor also checks the underlying HTML row structure.

The extractor checks that linked captions and page numbers in the contents point to matching body headings. It also recognizes printed contents, page continuations and repeated running headings when the filing supplies enough evidence to distinguish them. It recognizes headings such as `ITEM 1.B.`, `1A. RISK FACTORS`, and `Items 7 and 7A`, and annual-report form variants such as `10-K/A`, `10-K405`, and `10-KSB`. Items mapped only to cross-reference page ranges are left blank when the body interval cannot be established. EdgarTools and sec2md can be run independently as comparison tools outside the extraction package.

For the Python API, call `from tenk_extractor import extract` followed by `source, sections = extract(raw_bytes)`. JSONL output records `extractor_version` and the code fingerprint. Start a fresh output when changing extractor versions so each dataset uses one set of rules.

When the sole Item 1B statement is a verifiable, bounded declaration in the table of contents, `toc_declaration` retains the statement on its own. Recognized standalone statements reporting no unresolved staff comments are labeled `none` and retain their original wording.

For asset-backed issuers that explicitly list items omitted under General Instruction J, the extractor checks individual list labels and captions. It keeps the caption's source interval and records `omitted`. A separate, bounded Item 1B statement such as “None.” retains its own text and status. If a joint filing's issuer cannot be assigned reliably, the corresponding issuer-specific chapter is blank.

In a joint filing with separate MD&As, pass the original archive member name to the Python API, e.g. `extract(raw_bytes, source_name=member_name)`. The CLI supplies this automatically. The extractor matches the issuer to the filing cover, checks that the issuer's index links identify both its Item 7 and its Item 7A, and verifies the name on its financial section. A recovered MD&A identifies the registrant and any co-registrants sharing it.

Ordinary section records have a single `offsets` pair. A filing may stack several Item numbers in one table cell and their corresponding captions in another. When the exemption statement, row structure, order and captions verify the pairing, the record has `source_spans` in place of `offsets`. Its text joins the individual source parts with one space. For confirmed repeated page headers, `text` retains the printed source while `cleaned_text` removes the identified page furniture.

## Full-text validation

Version 0.3.3 was developed using a stratified sample of 30 sections left blank by the 0.3.2 corpus run. It recovered 13 source sections or explicit declarations and confirmed two genuine absences. It handles matching numbered headings with missing separators, line-wrapped references that resemble headings, and more variants of General Instruction J exemption lists. The sample includes the cases used to develop these rules. The release also preserved the recorded text and statuses on 1,843 previously annotated filing?item pairs. Run the 35 regression tests with `python -m unittest discover -s tests`. [0.3.3 industry checks](tenk_validation/v033_sector_results.json)

Version 0.3.2 was replayed from the original ZIP archives on 260 fiscal 2019–2026 filings sampled across seven rounds. There were 1,150 complete text-and-status matches and 150 confirmed absences. These counts include filings used to improve the rules. On the final group of 16 filings, the first pass yielded 79 correct decisions and one blank. The blank was an MD&A printed as Item 6. The revised parser recovered its full text and records its printed number. A separate replay of the pre-existing 543 annotated items matched all reference decisions. [0.3.2 regression](tenk_validation/v032_regression.json) · [Industry checks](tenk_validation/v032_sector_results.json)

On November 28, 2026, version 0.3.1 resolved the four outstanding decisions in the 543-pair reference manifest. Nevada Power FY2019 Item 7 matches the issuer-specific MD&A (33,510 normalized characters). Ford Credit Auto Owner Trust 2018-B FY2021 Item 1A and Volkswagen Auto Lease Trust 2024-A FY2024 Item 1C both explicitly appear in exemption lists. Corebridge Financial FY2025 Item 1C includes the governance discussion beyond a misprinted running header (9,145 normalized characters).

After the changes, a fresh extraction from the original annual archives matched all 489 present sections or filing declarations in full text and status, plus 54 genuine absences, across 146 filings. The replay also checked every returned text against its rendered source locations. These are regression results; the four cases had been examined during development. The paused 0.2.4 batch output was preserved separately. [0.3.1 results, source locations and excerpts for the four cases](tenk_validation/v031_validation.json)

Version 0.3.0 was re-run on 146 distinct fiscal 2019–2026 filings with 543 reviewed filing–Item pairs. On this set, 485 full texts and their statuses matched the references, 54 absences were correctly identified and four items went to review. The 0.2.4 hybrid on the same set had 472 text-and-status matches, 54 correct absences, 11 reviews and six accepted errors. The set includes cases used to develop the rules and deliberately oversamples ambiguous sections.

The final seven filings were held out from rule changes. One difficult Item was drawn per fiscal year from 2020 to 2026. The native release recovered four whole sections with the correct status and flagged three for review. The former hybrid recovered three and flagged four. The other outstanding historical item is a joint filing with multiple issuer-specific MD&As. These counts describe the audited sample. [Validation results](tenk_validation/v030_validation.json) · [Reproducible reference manifest](tenk_validation/v030_references.json)

To check every audited pair against its original ZIP member, run `python tenk_validation/replay_v030.py path/to/10-k-archives` from the repository root. Add `--group second_blind_7` to check only the original 0.3.0 holdout. The checker validates source and full-text hashes. It returns status 1 for unresolved blanks and status 2 for a text or filing-state mismatch. [Replay script](tenk_validation/replay_v030.py)

The 0.2.4 readiness check processed 40 additional HTML filings drawn from fiscal years 2019–2026 using the default fallback engines. Of these, 24 filings had all five items checked against independently reviewed source ranges. There were 107 complete text-and-status matches and 13 verified absences. The last eight filings were drawn after the final code change and accounted for 35 matches and five absences. The report also preserves three errors exposed during testing of versions 0.2.2 and 0.2.3. [Sample manifests and item-level results](tenk_validation/v024_readiness.json)

We audited 64 randomly sampled HTML filings from fiscal years **2019–2026**, eight per year, and replayed the sample on versions 0.2.0 and 0.2.1. Reference boundaries and filing states were established by reviewing the source. Scoring compared the entire section after whitespace and encoding normalization. Both HTML text renderers use lxml, so the audit measures agreement with the reference rendering. Separate regression fixtures specify the expected characters and text directly.

| Evaluation | Full text and state matched | Correctly marked absent |
| --- | ---: | ---: |
| All 64 sampled filings, including samples used for fixes | 191 narrative sections and 93 filing statements | 36 |
| 8 new filings drawn after the final fix | 36 of 36 | 4 of 4 |
| 22 earlier filings (1994–2018), including 9 plain text | 64 of 64 | 46 of 46 |
| 13 further filings sampled after freezing 0.2.1, with 10 from before 2019 | 38 of 38 | 27 of 27 |
| 8 further HTML filings sampled after freezing 0.2.2, one per year from 2019 through 2026 | 36 of 36 | 4 of 4 |

The eight new filings were held out from the original fixes. The 22 earlier regression filings include development cases from the initial release. The 13 further filings were sampled separately for 0.2.1. A separate semiconductor check includes Intel's cross-reference index. See the [sample manifest](tenk_validation/random_content_sample.json), [0.2.1 new-sample results](tenk_validation/v021_results_post_fix.json), and [validation guide](tenk_validation/README.md).

Version 0.2.2 also re-extracted the earlier 99 filings, with 386 exact section-and-status matches and 109 correct absences. Targeted checks confirmed two table-of-contents declarations, 15 no-comment declarations, and both archive-member CIKs in a Duke Energy joint filing. [0.2.2 random results](tenk_validation/v022_results_v022_fresh.json) · [Targeted results](tenk_validation/v022_targeted_results.json)
