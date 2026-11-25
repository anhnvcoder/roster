# Contributing

roster is a personal tool shared as is. Issues and pull requests are welcome, but there is no
promise of support or a release schedule.

- **Python 3.11+, standard library only.** A change that needs a new package needs a strong reason.
- **Tests:** `python3 -m unittest` from the repository root must pass. A bug fix comes with a test
  that fails without it.
- **Style:** match the code around your change; keep diffs small and focused. Comments say why,
  not what.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/) (`feat(review): …`,
  `fix(runner): …`).
- **Docs:** the user docs (`README.md`, `docs/`) are written in Vietnamese; the role prompts
  (`roles/`, `templates/`) and code are in English. Update the doc a behaviour change touches in
  the same pull request, and add an ADR under `docs/adr/` for a decision someone would later ask
  "why is it like this?" about.
