# Contributing

Thanks for your interest in improving AI Chat Service.

## Setup

```bash
git clone https://github.com/RoyalAnh/ai-chat-service.git
cd ai-chat-service
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Tests use SQLite and mocked model responses, so they need neither PostgreSQL nor an API key:

```bash
python -m pytest -q
```

## Pull requests

1. Open an issue first for larger changes.
2. Create a branch from `master`.
3. Keep changes focused and add or update tests.
4. Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `ci:`, `chore:`).
5. Make sure `python -m pytest -q` passes and update `CHANGELOG.md` when behavior changes.

By contributing, you agree that your contributions are licensed under the MIT License.
