# Guided Python repair

Select GitHub and Gemini in Studio, then enable **Targeted Python repair**. Provide a public repository, the issue and expected behavior, a Python path, and a function or range. Use only non-sensitive public code. Excerpts and issue text go to Google. Check provider terms, billing and quotas before use. The hosted walkthrough is scripted. Interactive hosted requests require authorized access and a configured provider.

For a local run, follow the [main setup](../README.md#quick-start) and start Gemini Studio from the backend with `uv run --locked --with jedi==0.19.2 python -m app.validation.gemini --only studio` after setting `REPOPILOT_PROVIDER=gemini` and `REPOPILOT_ALLOW_PAID=0`. The launcher requires a confirmed free-tier project with billing disabled. Optional ripgrep and ast-grep commands can supply reference matches. No full-repository embedding index is required.

Try https://github.com/pypa/sampleproject with src/sample/simple.py and add_one. Keep the original sample issue for independent sample checks. Enable local sandbox execution for this reviewed sample only. For a second exercise choose another implementation and describe a bug with actual and expected behavior.

Select a repository-relative Python file and one function (Class.method for ambiguity), inclusive range such as 24-38, or a unique block of complete lines including indentation. Select at most 6,000 UTF-8 bytes. Only valid Python is supported. The agent checks nearby code and searches a bounded subset of the snapshot (up to 120 Python files and 1.5 MB). It can miss relevant files. When a function is identified, Studio displays locator hits. An unavailable optional tool can yield zero hits or fallback. The Python checks still apply.

The model must quote existing evidence. If it suggests another excerpt, review the reason and quote, then explicitly confirm in a new form. A changed repository revision stops the retry. Uncertain evidence stops the workflow. Only unique exact matches in the selected excerpt may be replaced. A quote proves text exists, not that the diagnosis is correct. Review behavioral and security effects of the entire proposed diff. Nothing is applied to the source repository. Hosted Studio and general GitHub runs do not execute candidate code.

## What we measured

The local automated suite passed 475 tests without skips. A separate live Gemini run attempted five of ten synthetic, single-function exercises with the location provided. Three repairs (expiry, pagination and clamping) passed independent Docker tests that failed on the original. Two requests stopped with HTTP 503 before a patch was produced. Five exercises were unattempted. This small run does not establish a general repair success rate or measure automatic localization.

To reproduce one exercise with Docker and the local sandbox image `repopilot-sandbox:6` available, use the same environment settings and run `uv run --locked --with jedi==0.19.2 python -m app.validation.targeted 1` from backend. First attempts are retained under `storage/targeted`. The runner skips previously recorded attempts.
