# Keeping CI short

All projects share the free plan of GitHub Actions: 20 jobs at a time for the whole organization, 5 of them on macOS. A waiting job in one project delays every other project. These rules keep the queue short without testing less before a merge.

## Rules

1. **Open a pull request as a draft.** A draft runs only the quick checks. Mark it *ready for review* when the work is done: that runs the full set once, right before the merge.
2. **Bundle small fixes** in one pull request. Every pull request costs a full run, and another one on `main`.
3. **A new push stops the previous run** of that pull request. So does closing or merging it.
4. **Runs on `main` and releases are never stopped.** GitHub keeps one running and one waiting run per group, and the waiting one is always the newest commit. A series of merges therefore ends with a full test of the result.
5. **Security and release checks stay on.** Leak scans, CodeQL, Semgrep and Trivy run on pull requests and on `main`. OpenSSF Scorecard rates the repository, not a change: once a week is enough.
6. **Every job has a time limit** (`timeout-minutes`), about twice its normal duration. The default is six hours.
7. **Few jobs that do something** beat many jobs that only decide to skip. Each job waits for its own runner.

## Workflow template

```yaml
on:
  push: {branches: [main]}
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review, closed]

# Use the number, not github.ref: the ref of a closed pull request can differ.
concurrency:
  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  quick:            # lint, types, unit tests, leak scan
    if: github.event.action != 'closed'
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps: [...]

  heavy:            # browser tests, images, installation, several versions
    if: github.event.action != 'closed' && !github.event.pull_request.draft
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps: [...]
```

- The `closed` event starts no job. Its run only takes the place of the older one in the group, which stops it.
- On `main` there is no pull request, so both conditions are true and everything runs.
- Every job needs one of the two conditions, except a job whose `needs` is always skipped with it. A job with its own `if` keeps it, combined with `&&`.

## Only what changed

Leave out a whole workflow when a change cannot affect it. This costs no runner:

```yaml
on:
  pull_request:
    paths: ["docs/**", "mkdocs.yml", ".github/workflows/docs.yml"]
```

For parts of one workflow, use one job that looks at the changed files, and let the other jobs depend on it. Do not start one job per part that looks for itself.

```yaml
  changes:
    if: github.event.action != 'closed'
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions: {contents: read, pull-requests: read}
    outputs:
      api: ${{ steps.filter.outputs.api }}
    steps:
      - uses: actions/checkout@v5
      - id: filter
        uses: dorny/paths-filter@v3
        with:
          filters: |
            api: ["api/**", ".github/workflows/ci.yml"]

  api-tests:
    needs: changes
    if: github.event_name != 'pull_request' || needs.changes.outputs.api == 'true'
```

Always include the workflow file itself in the filter, and run everything on `main`.

## Required checks

- A **job** skipped by `if` counts as passed. It never blocks a merge.
- A **workflow** skipped by `paths` never reports. If its check is required, the pull request waits forever. Do not make such a check required.
- To require one check, add a job at the end and require only that one:

```yaml
  ci-ok:
    needs: [quick, heavy]
    if: always() && github.event.action != 'closed'
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - if: contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled')
        run: exit 1
```

A skipped heavy job also passes on a draft. GitHub does not merge drafts, so the full set has always run before a merge.
