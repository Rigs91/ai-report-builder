# AI-First Report Builder MVP

Structured-first, unstructured-assisted AI reporting platform built as a local-first web app.

## Current scope

This repo now implements the approved foundation plus the first real report flow:

- target architecture and folder structure
- shared engine contracts and JSON schemas
- report template and visual-lint definitions
- golden dataset pack and eval strategy docs
- guided workflow: `upload -> profile -> repair proposal -> working layer -> report contract -> report -> refine -> export`
- one-click Windows launcher with preflight checks and startup logs
- report refinement, HTML export, PDF export, and fixture-pack evaluation

## Repo layout

- `frontend/`: Next.js guided workflow UI and Playwright smoke coverage
- `backend/`: FastAPI services, contract models, persistence, and tests
- `packages/contracts/`: exported JSON Schemas and generated TypeScript types
- `fixtures/golden-datasets/`: seeded datasets and manifests used for evals and tests
- `docs/`: architecture, contracts, template, QC, eval, and positioning docs
- `scripts/`: bootstrap, launcher, dev, and verification scripts
- `ai report builder files/`: original briefing packet preserved as source-of-truth input

## Local setup

Preferred launch path on Windows:

1. Double-click `Run Me.bat`
2. Choose a launcher preset:
   - `Recommended quality/cost`
   - `Lower cost`
   - `Local Ollama`
   - `Advanced`
3. Wait for the launcher to finish preflight and start the app
4. Open the app in the browser window the launcher opens, or use the printed frontend URL

The launcher now applies one run-scoped AI selection across Modules 2, 3, and 4. It does not rewrite your saved Windows environment during a normal launch.
It also prepares the local Ollama backup path on every launch. The app is not considered ready until `phi4:14b` is installed, reachable, and smoke-tested for Modules 2, 3, and 4.

The launcher is Windows-first and does the following for you:

- prompts for a simple preset first, with optional advanced per-module overrides
- shows a benchmark-based OpenAI cost note before startup for the OpenAI-backed presets
- makes Module 4 OpenAI by default in the recommended preset
- verifies the mandatory Ollama backup path and offers `ollama pull phi4:14b` when the model is missing
- resolves desired OpenAI models to the effective compatible model before startup and logs any downgrade explicitly
- resolves the repo root and creates timestamped startup logs
- verifies `python` and `npm.cmd`
- auto-runs bootstrap if the venv, node modules, Playwright CLI, or generated contracts are missing
- runs quick backend import and contract-pipeline sanity checks
- reuses an already compatible backend when it finds one on the supported local ports
- restarts the frontend so its API base always matches the selected backend
- falls back from the windowed launch path to direct background startup if the child launch windows exit immediately
- falls back to alternate local ports when `8000` or `3000` are occupied by unrelated processes
- uses JSON-safe PowerShell probes so the old `Script Execution Risk` prompt does not appear
- writes launcher and per-service logs under `data/logs/launcher/<timestamp>/`
- refuses to open the browser only if the app still fails health checks after startup

Manual fallback:

1. Run `powershell -ExecutionPolicy Bypass -File scripts/bootstrap.ps1`
2. Launch with `powershell -ExecutionPolicy Bypass -File scripts/run-me.ps1`
3. Or start services with `powershell -ExecutionPolicy Bypass -File scripts/start-dev.ps1`

## Module 2 LLM setup

Module 2 defaults to `OpenAI` as the live repair strategist provider.

Recommended one-time setup:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-openai.ps1
```

The setup script prompts locally for your API key, validates the strategist before saving anything, and then writes the working provider settings to your Windows User environment.
If the requested OpenAI model is not accessible to the current project, the setup script saves the resolved compatible model instead of persisting a broken default.

Manual shell-only setup still works:

```powershell
$env:OPENAI_API_KEY = "YOUR_REAL_API_KEY"
```

Optional overrides:

```powershell
$env:MODULE2_LLM_PROVIDER = "openai"
$env:OPENAI_MODEL = "gpt-5.4-mini"
```

If `MODULE2_LLM_PROVIDER` is not set, the launcher and backend default to `openai`.
If `OPENAI_MODEL` is not set, the strategist targets `gpt-5.4-mini` and then auto-downgrades to `gpt-5.1` when the current OpenAI project cannot access the requested model.
The launcher presets expose only `gpt-5.4` and `gpt-5.4-mini` on the OpenAI side, but they now resolve to the effective compatible model before startup.
If the key is missing during launcher startup, the runtime uses the mandatory Ollama backup path when it is ready; the workflow blocks only when neither OpenAI nor the local backup path is usable.
If a selected OpenAI model is unavailable, the runtime tries a compatible OpenAI fallback first and then the local Ollama backup path. If Module 2 is pinned to Ollama but the configured local model is unavailable, the launcher and backend still fall back to OpenAI automatically when `OPENAI_API_KEY` is configured. Desired versus effective provider/model are shown later in Trust.

Preflight the live strategist before launch:

```powershell
. .\scripts\module2-llm-preflight.ps1
Invoke-Module2LlmPreflight -RepoRoot (Get-Location).Path
```

Ollama remains supported as a secondary path:

```powershell
$env:MODULE2_LLM_PROVIDER = "ollama"
$env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
$env:OLLAMA_MODEL = "phi4:14b"
```

The current local fallback benchmark baseline is `phi4:14b`. Re-run the workbook benchmark before changing it:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\benchmark-module2-ollama.ps1
```

Prepare or re-verify the mandatory local backup path directly:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-ollama-backup.ps1
```

## Module 3 LLM setup

Module 3 now uses a separate report-contract planner path. In the launcher, the recommended preset uses `OpenAI / gpt-5.4-mini`. Direct shell-only runs now default to OpenAI and resolve to a compatible model when the requested one is not available.

Default local baseline:

```powershell
$env:MODULE3_LLM_PROVIDER = "ollama"
$env:MODULE3_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
$env:MODULE3_OLLAMA_MODEL = "phi4:14b"
$env:MODULE3_LLM_TIMEOUT_SECONDS = "180"
```

The current local benchmark winner for Module 3 is still `phi4:14b`. It matched the stronger challengers on the real SQL-style healthcare workbook after the deterministic planner fixes, but did so much faster. Re-run the Module 3 benchmark before changing it:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\benchmark-module3-ollama.ps1
```

## Launcher presets

Current launcher presets:

- `Recommended quality/cost`
  - Module 2: `OpenAI / gpt-5.4-mini`
  - Module 3: `OpenAI / gpt-5.4-mini`
  - Module 4: `OpenAI / gpt-5.4`
- `Lower cost`
  - Module 2: `OpenAI / gpt-5.4-mini`
  - Module 3: `OpenAI / gpt-5.4-mini`
  - Module 4: `OpenAI / gpt-5.4-mini`
- `Local Ollama`
  - Module 2: `Ollama / phi4:14b`
  - Module 3: `Ollama / phi4:14b`
  - Module 4: `Ollama / phi4:14b`
- `Advanced`
  - Per-module provider/model overrides for the current run only

The launcher benchmark note is based on `C:\Users\Owner\Downloads\clinical_ed_surgery_dataset_1000.xlsx`:

- recommended preset: about `$0.018` without one Module 4 revision or about `$0.029` with one revision for the ED wait-time flow
- recommended preset: about `$0.028` without one Module 4 revision or about `$0.049` with one revision for the compound executive flow
- lower-cost preset: about `$0.014` and `$0.021` respectively with one Module 4 revision

Actual usage and estimated OpenAI spend are shown later in Module 4 Trust when the provider returns usage metadata.
Trust also shows desired versus effective provider/model by module, plus any downgrade or fallback reason.

## How to test

Fastest happy path:

1. Use the `messy operations` demo card on the upload step
2. Approve the recommended repairs
3. Build the report contract
4. Confirm the drafted report contract
5. Generate the report
6. Refine the summary or full report if needed
7. Export HTML or PDF from the same renderer-owned surface
8. Run the fixture eval suite from the report step when you want a trust/runtime check

The report surface renders:

- KPI cards
- a primary ECharts visual
- narrative summary and caveats
- report-first narrative with evidence behind drilldown
- methodology, QC, provider/runtime metadata, and formula drilldown inside Trust

## Verification

- Backend tests: `backend\\.venv\\Scripts\\python.exe -m pytest backend/tests -q`
- Shared contracts: `npm.cmd run contracts:generate`
- Frontend lint/typecheck/build: `npm.cmd --prefix frontend run lint`, `npm.cmd --prefix frontend run typecheck`, `npm.cmd --prefix frontend run build`
- Full local verification: `powershell -ExecutionPolicy Bypass -File scripts/run-tests.ps1`

`Run Me.bat` is intentionally lighter than `scripts/run-tests.ps1`; it is for launch and user testing, not full QC.

## Key product rules

- AI may infer, plan, and narrate, but deterministic code owns numerical truth.
- Raw data is immutable; cleaned outputs and transformation logs are separate and inspectable.
- The UI is guided and outcome-first, not a blank-canvas BI builder.
- Methodology and caveats stay visible throughout the flow.
