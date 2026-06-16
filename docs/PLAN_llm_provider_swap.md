# Plan: Switch LLM provider to VNG Cloud AI Platform + add model selector

## Context

The backend orchestrator currently calls Anthropic's hosted API directly via the
`anthropic` SDK (`anthropic.Anthropic()` with no args, reading `ANTHROPIC_API_KEY`).
The user wants to use VNG Cloud's MaaS endpoint instead, authenticated with
`AI_PLATFORM_API_KEY`, and to let the user pick among three open models from the UI:

- `minimax/minimax-m2.5`
- `qwen/qwen3-5-27b`
- `google/gemma-4-31b-it`

The provider exposes an **Anthropic-compatible `/v1/messages` endpoint** (the second
curl the user supplied). Because the orchestrator already speaks the Anthropic
Messages format (system blocks, `tools`, `tool_use`/`tool_result`), we keep the
`anthropic` SDK and just repoint its `base_url` + `api_key`. This is the smallest,
lowest-risk change — no rewrite to OpenAI `/v1/chat/completions` format needed.

## Approach

### 1. Environment file — `backend/.env.example`
Replace the Anthropic-only vars with the new provider config:
```
# VNG Cloud AI Platform (MaaS) — Anthropic-compatible /v1/messages endpoint
AI_PLATFORM_API_KEY=...
AI_PLATFORM_BASE_URL=https://maas-llm-aiplatform-hcm.api.vngcloud.vn
# Default model when the UI doesn't specify one
BLOCK_CHAT_MODEL=minimax/minimax-m2.5
```

### 2. Client wrapper — `backend/app/orchestrator/claude.py`
- Change default `MODEL_ID` to `minimax/minimax-m2.5`.
- Add an allow-list of the three valid models (`AVAILABLE_MODELS`) so the API can
  validate/normalize a model sent from the frontend.
- Point the SDK at the new endpoint. The SDK appends `/v1/messages` to `base_url`,
  so `base_url` is the bare host:
```python
def get_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key=os.environ.get("AI_PLATFORM_API_KEY"),
        base_url=os.environ.get("AI_PLATFORM_BASE_URL", "https://maas-llm-aiplatform-hcm.api.vngcloud.vn"),
    )
```

### 3. Orchestration loop — `backend/app/orchestrator/loop.py`
- Thread an optional `model: str | None` param through `orchestrate(...)`; fall back
  to `MODEL_ID`.
- **Remove the Anthropic-proprietary params** `thinking={"type": "adaptive"}` and
  `output_config={"effort": "medium"}` from the `messages.create(...)` call — these
  are bleeding-edge Anthropic-only fields and the MaaS endpoint serving
  minimax/qwen/gemma will reject or ignore them. Resulting call:
```python
response = client.messages.create(
    model=model or MODEL_ID,
    max_tokens=2048,
    system=system,
    tools=TOOLS,
    messages=messages,
)
```

### 4. Chat API — `backend/app/api/chat.py`
- Add `model: str | None = None` to `ChatRequest`.
- Change the offline gate from `ANTHROPIC_API_KEY` to `AI_PLATFORM_API_KEY` (update
  the error string too).
- Validate the requested model against `AVAILABLE_MODELS`; ignore/fallback if unknown.
- Pass `model=` into `orchestrate(...)`. Keep the existing
  `anthropic.AuthenticationError` / `APIStatusError` handlers (same SDK, still valid).

### 5. Frontend API client — `frontend/lib/api.ts`
- Add `model?: string` to the `chat({...})` args type. It is already serialized via
  `JSON.stringify(args)`, so no other change needed there.

### 6. Frontend state + selector — `frontend/app/page.tsx` and `frontend/components/ChatPanel.tsx`
- In `page.tsx`: add `const [model, setModel] = useState("minimax/minimax-m2.5")`,
  include `model` in the `chat({...})` call, and pass `model` + `onModelChange={setModel}`
  to `<ChatPanel>`.
- In `ChatPanel.tsx`: add `model` and `onModelChange` props and render a `<select>`
  near the composer (attach/send row). Reuse the existing select styling from
  `BlockInspector.tsx`:
  ```
  rounded-md border border-black/10 dark:border-white/15 bg-transparent px-2 py-1.5
  text-xs outline-none focus:border-black/40 dark:focus:border-white/40 disabled:opacity-60
  ```
  Options: the three model ids above (disable while `busy`).

### Optional polish
- `backend/.env` (gitignored) — user creates their own with the real
  `AI_PLATFORM_API_KEY`.
- Update `docs/TESTING.md` references from `ANTHROPIC_API_KEY` → `AI_PLATFORM_API_KEY`.

## Risk / caveat to verify
The orchestrator depends entirely on **tool use** (`search_blocks`,
`generate_block`, `propose_workflow`). Whether minimax/qwen/gemma served through this
MaaS `/v1/messages` endpoint correctly support Anthropic-format tool calling is the
main unknown. If a model doesn't emit `tool_use` blocks, the diagram never populates.
This should be verified per-model during testing; gemma in particular may not support
tools. No code can guarantee this — it's a provider/model capability question.

## Verification
1. Create `backend/.env` with a real `AI_PLATFORM_API_KEY`.
2. Start backend (`uvicorn app.main:app --port 8000 --reload`) and frontend (`npm run dev`).
3. Quick raw check that the endpoint/key/SDK path works:
   ```bash
   cd backend && .venv/bin/python -c "
   from app.orchestrator.claude import get_client
   c = get_client()
   r = c.messages.create(model='minimax/minimax-m2.5', max_tokens=100,
       messages=[{'role':'user','content':'say hi'}])
   print(r.content)"
   ```
4. In the browser: pick each model in the new dropdown, attach `backend/samples/sales.csv`,
   send "Load the CSV and export it to xlsx" — confirm a workflow diagram appears
   (proves tool calling works for that model).
5. `cd frontend && npx tsc --noEmit` — clean.
6. `cd backend && .venv/bin/pytest tests/ -v` — note: orchestrator tests mock the
   client, so they should still pass; confirm the removed `thinking`/`output_config`
   params didn't break any test assertions.
