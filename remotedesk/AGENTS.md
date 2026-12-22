# RemoteDesk (C# rewrite) — rules

Read `PLAN.md` first. It wins over older documents where they disagree.

## Rules
- Commit as Nishanth <nishanthkkj@gmail.com>. No Co-Authored-By or tool attribution lines.
- Never push. Never commit to `main` directly.
- Report exact commands and their last output lines. If a command fails, stop and report it.
- Never edit Python files (anything under `src/screenshare/`, `tests/`, `tools/`, `demo/`, `pyproject.toml`, or the repository root). The Python application stays untouched and runnable until the new app matches it.
- Add a package only with the student's approval. Packages that were added by the approved project templates are approved; anything beyond that needs the student's go-ahead first.
- Run `dotnet test` after each change.
- Work on a stage branch created from the previous stage branch; commit at the end of a stage and stop for review.
