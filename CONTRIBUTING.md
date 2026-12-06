# Contributing

roster is a personal tool shared as is. Issues and pull requests are welcome, but there is no
promise of support or a release schedule.

- **Start here:** [README.md](README.md) for what roster does, then
  [docs/architecture.md](docs/architecture.md) for the modules and where each decision lives.
- **Python 3.11+, standard library only.** A change that needs a new package needs a strong reason.
- **Tests:** `python3 -m unittest` from the repository root must pass. CI runs it on Python 3.11
  and 3.13 for every push to `main` and every pull request. The tests create throwaway git
  repositories and commit in them, so git needs a `user.name` and `user.email`. A bug fix comes
  with a test that fails without it.
- **Style:** match the code around your change; keep diffs small and focused. Comments say why,
  not what.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/) (`feat(review): …`,
  `fix(runner): …`).
- **Docs:** docs, role prompts (`roles/`, `templates/`) and code are in English. Update the doc a
  behaviour change touches in the same pull request, and add an ADR under `docs/adr/` for a
  decision someone would later ask "why is it like this?" about ([ADR index](docs/adr/README.md)).
- **`docs/session-flow.md`** is the instruction file the main AI session follows, not only a doc:
  its wording changes agent behaviour, so change it only for a behaviour change and keep it in step
  with the code.
