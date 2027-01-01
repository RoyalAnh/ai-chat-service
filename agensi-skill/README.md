# streaming-chat-backend

Agensi skill package for setting up and integrating the [ai-chat-service](https://github.com/RoyalAnh/ai-chat-service) streaming chat backend.

- `SKILL.md` — instructions for the AI agent.
- `scripts/` — `setup.sh`, `setup.ps1`, `smoke_test.sh`, `smoke_test.ps1`.
- `references/` — API and provider reference.

Build the upload zip (SKILL.md at the zip root):

```bash
python agensi-skill/build_zip.py ../ai-chat-service-skill.zip
```

Use `--layout folder` to wrap the files in a `streaming-chat-backend/` folder instead.
