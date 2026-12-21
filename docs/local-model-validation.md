# Genuine local-model validation (Windows or Linux)

This run is intentionally **not** part of the ordinary offline CI suite. It
requires a resident local model server offering the compatible chat completions
endpoint and returning positive `usage.total_tokens` on each response.

## Windows PowerShell

1. Extract the RC2 archive and open PowerShell in its `faultgraft` directory.
2. Start your installed local model server (for example Ollama or LM Studio).
   Keep the server on loopback; do not expose it on your network. Load or select
   a locally stored model. Choose its exact model identifier, not a cloud-model
   alias. To check Ollama's installed model identifiers, run `ollama list`.
3. Configure the endpoint and model. This example uses the standard Ollama
   loopback endpoint. LM Studio commonly uses port 1234 instead.

```powershell
$env:FAULTGRAFT_MODEL_BASE_URL = "http://127.0.0.1:11434/v1"
$env:FAULTGRAFT_MODEL = "<exact installed local model identifier>"
Remove-Item Env:FAULTGRAFT_API_KEY -ErrorAction SilentlyContinue
$env:FAULTGRAFT_MODEL_TIMEOUT_SECONDS = "180"
```

If your local server requires authentication, configure it in the local
environment. Do not send or commit the credential.

4. Run the controlled incident using a separate local database:

```powershell
New-Item -ItemType Directory -Force .faultgraft | Out-Null
python -m faultgraft core --db .faultgraft/local-model-validation.sqlite3 start --case merge --provider openai-compatible --max-proposals 3 --max-model-calls 3 --max-trials 3 --completion-tokens 500 --max-reported-tokens 12000 --max-age-seconds 900 | Tee-Object -FilePath .faultgraft/local-model-validation.json
```

The captured JSON is local, ignored by Git, and may contain model-generated text. Review it before sharing.

5. In another terminal, to inspect the incident in the monitor:

```powershell
python -m faultgraft core --db .faultgraft/local-model-validation.sqlite3 serve
```

Open http://127.0.0.1:8765 locally.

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
data. Share only inspected, sanitized synthetic incident evidence. A genuine
successful trace is not a claim that the system can debug arbitrary software.

Provider reference: [Ollama OpenAI-compatible chat completions](https://docs.ollama.com/api/openai-chat-completions)
and [LM Studio OpenAI-compatible endpoints](https://lmstudio.ai/docs/developer/openai-compat).
