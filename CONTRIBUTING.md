# Contributing

roster is a personal tool shared as is. Issues and pull requests are welcome, but there is no
promise of support or a release schedule.

- **Start here:** [README.md](README.md) for what roster does, then
  [docs/architecture.md](docs/architecture.md) for the modules and where each decision lives.
- **Python 3.13+, standard library only.** A change that needs a new package needs a strong reason.
- **Tests:** `./scripts/check` (the unittest suite at the repository root, one process per test
  class in parallel; `PYTHON=` picks the interpreter, arguments run just those tests) must pass. CI
  runs it on Python 3.13 and 3.15 for every push to `main` and every pull request.
  Set up once after cloning: `pre-commit install` ([pre-commit](https://pre-commit.com/), hooks in
  `.pre-commit-config.yaml`); it scans for secrets and checks whitespace and Python 3.13 syntax
  before each commit, Conventional Commits on the message, and runs `./scripts/check` (on Python
  3.13 when uv has it) before each push. CI runs the commit hooks on every file. The tests create
  throwaway git repositories with their own git config, not yours. A bug fix comes with a test that fails
  without it.
- **Style:** match the code around your change; keep diffs small and focused. Comments say why,
  not what.
- **Changelog:** a user-visible change adds its line under `## [Unreleased]` in
  [CHANGELOG.md](CHANGELOG.md) in the same pull request.
- **Release:** move `[Unreleased]` to a new version section, set `__version__` in
  `lib/roster/__init__.py` to match, commit, tag `vX.Y.Z`, and publish a GitHub release with that
  section as its notes.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/) (`feat(review): …`,
  `fix(runner): …`).
- **Docs:** docs, role prompts (`roles/`, `templates/`) and code are in English. Update the doc a
  behaviour change touches in the same pull request, and add an ADR under `docs/adr/` for a
  decision someone would later ask "why is it like this?" about ([ADR index](docs/adr/README.md)).
- **`docs/session-flow.md`** is the instruction file the main AI session follows, not only a doc:
  its wording changes agent behaviour, so change it only for a behaviour change and keep it in step
  with the code.
