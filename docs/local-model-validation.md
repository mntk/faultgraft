# Genuine local-model validation (Windows or Linux)

This run is intentionally **not** part of the ordinary offline CI suite. It
requires a resident local model server offering the compatible chat completions
endpoint and returning positive `usage.total_tokens` on each response.

## Windows PowerShell

1. Clone the current `main` branch (including local-only hardening) and open PowerShell in its `faultgraft` directory. The original RC2 tag predates this guard.
2. In LM Studio, download the model while online, then load the local model in
   the Developer tab. Turn **Serve on Local Network** off. Do not select a
   cloud model or enable remote MCP tools. For a strict offline validation,
   disconnect the computer from the internet after the model is downloaded.
   LM Studio's local server works offline once model files are present.
3. Start the server bound to localhost. In LM Studio's Developer settings,
   confirm the server URL is `http://127.0.0.1:1234`; or use the CLI:

```powershell
lms server start --bind 127.0.0.1 --port 1234
```

4. Configure FaultGraft for local-only requests. The local-only guard rejects
   any endpoint that is not loopback before sending a request. Use the exact
   model identifier shown in LM Studio's Developer page.

```powershell
$env:FAULTGRAFT_MODEL_BASE_URL = "http://127.0.0.1:1234/v1"
$env:FAULTGRAFT_MODEL = "<exact installed local model identifier>"
$env:FAULTGRAFT_LOCAL_ONLY = "1"
Remove-Item Env:FAULTGRAFT_API_KEY -ErrorAction SilentlyContinue
$env:FAULTGRAFT_MODEL_TIMEOUT_SECONDS = "300"
# Optional: explicitly disable reasoning on compatible servers such as LM Studio.
$env:FAULTGRAFT_MODEL_REASONING_EFFORT = "none"
```

The reasoning setting is opt-in and forwarded as `reasoning_effort: none` in the chat-completions request. Unset it for servers that do not support this parameter (`Remove-Item Env:FAULTGRAFT_MODEL_REASONING_EFFORT -ErrorAction SilentlyContinue`). A server can ignore or reject the parameter; the provider never relaxes proposal validation.

If LM Studio authentication is enabled, its token is sent only to the loopback
endpoint. Do not send or commit the token. FaultGraft's local-only switch
constrains the configured inference destination; it does not firewall other
software running on the computer.

5. Run the controlled incident using a separate local database. For Qwen3.5-4B, disable thinking if the installed model exposes that option; this keeps the response focused on the required final JSON. The observed successful run used a completion limit of 1400 tokens. Other models may require different limits.

```powershell
New-Item -ItemType Directory -Force .faultgraft | Out-Null
python -m faultgraft core --db .faultgraft/local-model-validation.sqlite3 start --case merge --provider openai-compatible --max-proposals 3 --max-model-calls 3 --max-trials 3 --completion-tokens 1400 --max-reported-tokens 12000 --max-age-seconds 1200 | Tee-Object -FilePath .faultgraft/local-model-validation.json
```

The captured JSON is local, ignored by Git, and may contain model-generated text. Review it before sharing.

6. In another terminal, to inspect the incident in the monitor:

```powershell
python -m faultgraft core --db .faultgraft/local-model-validation.sqlite3 serve
```

Open http://127.0.0.1:8765 locally.

## Repeatable aggregate-only validation

After configuring the same local-only environment variables above, use a fresh database and run the validation command. It exits 0 **only** when at least one real model call, positive reported tokens, 6/6 independent checks, local-only mode and awaiting approval are recorded. It does not silently substitute the scripted provider.

```powershell
$db = ".faultgraft/revalidation-" + [guid]::NewGuid().ToString('N') + ".sqlite3"
python evals/run_local.py --db $db
if ($LASTEXITCODE -ne 0) { Write-Warning "Validation did not pass; keep the local evidence." }
git rev-parse HEAD
```

Use the printed aggregate and revision for review; do not share the database. The result counts policy rejections from the actual event journal (not inferred from token usage). To inspect the state, run `python -m faultgraft core --db $db serve` in the same shell after validation. If capturing the monitor, verify that the screenshot contains only synthetic fixture data and no private prompts or credentials.

## Recorded maintainer validation

On 2026-12-22, a Windows/LM Studio run with `unsloth/qwen3.5-4b`, local-only mode and non-thinking generation recorded one call, 457 reported tokens, successful independent verification (6/6 checks) and `awaiting_approval`. The maintainer confirmed the tested checkout as the [PR #1](https://github.com/mntk/faultgraft/pull/1) head `1d298ca4a3ebc90e8a72ff69640162e697d7c984`. Initial thinking-mode attempts with 500 completion tokens reached their length limit without final JSON; retain such unresolved incidents rather than replacing them with scripted evidence. The successful run was not independently replayed and is specific to the synthetic fixture.

## Pass criteria

- Provider is explicitly `openai-compatible` and the model identifier is
  correct.
- At least one real model call and positive reported tokens are recorded.
- Any invalid proposal, duplicate or unverified candidate is rejected.
- Successful fresh-clone verification shows six passing checks and the incident
  reaches `awaiting_approval`, not automatic patch approval.
- A failed or unresolved run is retained honestly; it is not replaced with a
  scripted run. If no candidate verifies, inspect the evidence and model
  compatibility before deciding whether to rerun.

The request timeout is per socket I/O; no hard inference wall-clock guarantee
is made. The local model may take time to load or may return unsupported
format/usage fields.

Do not upload the database, raw credentials, local paths or private prompt
data. Share only inspected, sanitized synthetic incident evidence. The model
download is an internet transfer, but prompts and inference remain local when
using the loopback endpoint. For a stronger no-network guarantee during the
validation itself, disconnect from the internet after downloading the model.
A genuine successful trace is not a claim that the system can debug arbitrary
software.

Provider reference: [Ollama OpenAI-compatible chat completions](https://docs.ollama.com/api/openai-chat-completions)
and [LM Studio OpenAI-compatible endpoints](https://lmstudio.ai/docs/developer/openai-compat).
