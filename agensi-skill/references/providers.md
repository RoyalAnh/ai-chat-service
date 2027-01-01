# Providers

Set these in `.env`, then run `docker compose up -d`.

| `LLM_PROVIDER` | Key variable | Default model |
|---|---|---|
| `openai` | `OPENAI_API_KEY` | `gpt-6-luna` |
| `gemini` | `GEMINI_API_KEY` | `gemini-2.5-flash-lite` |
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` |
| `openrouter` | `OPENROUTER_API_KEY` | `liquid/lfm-3-1.7b:free` |
| `deepseek` | `DEEPSEEK_API_KEY` | Set `LLM_MODEL` |
| `custom` | `OPENAI_API_KEY` | Set `LLM_MODEL`; requires `OPENAI_BASE_URL` |

- `LLM_MODEL` overrides the default model for the selected provider.
- `OPENAI_BASE_URL` overrides the provider endpoint. For Ollama from Docker Compose use `http://host.docker.internal:11434/v1`; local Ollama needs no key.
- `OPENAI_API_MODE` optionally forces `responses` or `chat_completions`.
- `JWT_SECRET` must be a random string of at least 32 characters.
