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

The final extractor's `core.py` SHA-256 is `8c7d4373f3b33cd00ddaa9257351b3df183b3ac9c0f0159aab330f57b1cb38b5`.
