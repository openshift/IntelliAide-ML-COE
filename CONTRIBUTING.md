# Contributing to IntelliAide-ML-COE

Thank you for contributing! This repository follows the
[openshift org](https://github.com/openshift) contribution conventions.

## Development setup

```bash
git clone git@github.com:openshift/IntelliAide-ML-COE.git
cd IntelliAide-ML-COE
make install-dev      # pip install -e ".[dev]" + pre-commit install
```

## Running the tests

```bash
make test             # offline unit suite (what openshift-ci runs)
```

`tests/integration/` contains real-LLM tests (marked `real_llm`, `slow`,
`expensive`); they are excluded from `make test` because they need live
credentials.

## Lint and format

```bash
make lint             # ruff check + format check
make format           # ruff format
pre-commit run --all-files
```

openshift-ci runs the unit suite and an optional pre-commit job against every
pull request; both must pass before merge.

## Pull requests

1. Branch from `main`.
2. Commit your changes. Adding a DCO sign-off is good practice, although
   the openshift org does not gate merges on it for this repository:

   ```bash
   git commit -s
   ```

   The `Signed-off-by: Your Name <you@example.com>` trailer certifies the
   [Developer Certificate of Origin](https://developercertificate.org/).

3. Open the PR against `main`. Reviews run through prow:

   - `/lgtm` — a reviewer approves,
   - `/approve` — an OWNERS approver approves,
   - tide merges PRs carrying both the `lgtm` and `approved` labels.

   The repository's reviewers and approvers are listed in [OWNERS](OWNERS).

## Building the wheel

```bash
make build            # dist/intelliaide-<version>-py3-none-any.whl
```
