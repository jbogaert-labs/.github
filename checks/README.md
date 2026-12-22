# Repository checks

One reusable workflow for all projects. It finds:

- **Dutch text in the English version**: locale files, `README.md`, `CHANGELOG.md`, `SECURITY.md` and every docs page that has a `.nl.md` translation. Optionally also the text of the rendered screens.
- **Dead links** in Markdown files: missing files, missing headings and external pages that answer 404 or 410.
- **Own names and private addresses** that do not belong in a public repository.

How to keep the shared CI queue short: [ci.md](ci.md).

## Use it in a project

```yaml
# .github/workflows/repo-checks.yml
name: Repository checks
on:
  pull_request:
    types: [opened, synchronize, reopened, closed]
  push: {branches: [main]}
concurrency:
  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
permissions:
  contents: read
jobs:
  checks:
    if: github.event.action != 'closed'
    uses: jbogaert-labs/.github/.github/workflows/repo-checks.yml@main
    secrets:
      OWN_NAMES: ${{ secrets.OWN_NAMES }}
```

`OWN_NAMES` is an optional secret with one regular expression per line. Findings of this check show only the file and line, because the log is public.

Each part can be turned off with `language: false`, `links: false`, `external_links: false` or `names: false`.

### Rendered screens

Text that never went through the translation files only shows up on the screen. Let the browser test write the visible text of each English screen to a `.txt` file, upload the folder as an artifact, and pass its name:

```yaml
  checks:
    needs: browser-tests
    uses: jbogaert-labs/.github/.github/workflows/repo-checks.yml@main
    with:
      screen_texts: english-screens
```

## Exceptions

One regular expression per line, matched against `path:line:text`. Keep them narrow.

| Check | File |
|---|---|
| Language | `.language-allow` |
| Links | `.links-allow` |
| Names and addresses | `.release-allow` |

## Run it locally

```bash
python3 checks/repo_checks.py language   # from the root of the project, with the path to this script
python3 checks/repo_checks.py links --external
OWN_NAMES='some-host' python3 checks/repo_checks.py names
```
