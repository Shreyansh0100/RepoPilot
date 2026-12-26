# Guided Python repair

From the extracted kit, run `bash install.sh` then `bash check.sh` on macOS with Git, uv, Node/npm and Docker Desktop running. Requires clean main at 99414aa in ~/Documents/Repo_Pilot. Leave the separate Repo_Pilot-targeted checkout staged. The kit uses Jedi via uv. For optional text and structural matches install ripgrep and ast-grep with Homebrew. Existing retrieval stays available. No GrepAI index, Serena server or local embedding model is needed here.

## Exercise the feature

Run `bash studio.sh` in the kit. Use only public non-sensitive data and a confirmed free-tier, billing-disabled Gemini project. The script cannot verify billing. Enter the key at the hidden prompt only. Source excerpts and issue text go to Google. Use GitHub, Gemini, then Targeted Python repair.

Try https://github.com/pypa/sampleproject with src/sample/simple.py and add_one. Keep the original sample issue for independent sample checks. Enable local sandbox execution for this reviewed sample only. For a second exercise choose another implementation and describe a bug with actual and expected behavior.

Select a repository-relative Python file and one function (Class.method for ambiguity), inclusive range such as 24-38, or a unique block of complete lines including indentation. Select at most 6,000 UTF-8 bytes. Only valid Python is supported. The agent checks nearby code and searches a bounded subset of the snapshot (up to 120 Python files and 1.5 MB). It can miss relevant files. When a function is identified, Studio displays locator hits. An unavailable optional tool can yield zero hits or fallback. The Python checks still apply.

The model must quote existing evidence. If it suggests another excerpt, review the reason and quote, then explicitly confirm in a new form. A changed repository revision stops the retry. Uncertain evidence stops the workflow. Only unique exact matches in the selected excerpt may be replaced. A quote proves text exists, not that the diagnosis is correct. Review behavioral and security effects of the entire proposed diff. Nothing is applied to the source repository. Hosted Studio and general GitHub runs do not execute candidate code.

## Score repairs

With Docker running, use `bash live.sh 1` then `bash live.sh 2 3 4 5 6 7 8 9 10`. Up to ten structured calls per case. Each case uses a tiny synthetic function with a known location. A pass requires a ready proposal and an independently written test failing on the original and passing on the candidate in Docker. Results are specific to these cases. Review diffs for hardcoding. These are different from the earlier repository Q&A challenges. First attempts including interruptions are retained under backend/storage/targeted in the worktree. Already recorded cases are skipped. Check the recorded count and inspect errors before interpreting the score.

## Local integration

Run `bash merge.sh` after reviewing results. It requires the check.sh receipt and matching Git tree. Live accuracy is a separate manual decision. A local backup/pre-targeted-repair branch preserves the original commit. No push or deployment. To undo after merging, verify the latest commit is the targeted repair on clean main, then use git revert with that specific commit ID. Keep the kit and worktree until satisfied.
