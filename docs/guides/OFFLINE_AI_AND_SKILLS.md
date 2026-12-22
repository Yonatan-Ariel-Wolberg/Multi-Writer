# Multi-Writer v1.3.0 — Air-Gapped Offline AI & Modular Skill Engine Guide

> **Navigation:** [Documentation Index](../DOCUMENTATION_INDEX.md) · [User Guide](USER_GUIDE.md) · [Architecture & API](ARCHITECTURE_AND_API.md) · [Security, CI & Licensing](SECURITY_CI_AND_LICENSING.md)

Multi-Writer ships with a **100% air-gapped, rootless, thermal-safe local AI studio** implemented in `multi_writer/ai/offline_ai.py` and `multi_writer/ai/skills.py`. It pairs compact, pure **Apache-2.0** US/European open-weight models (`smollm2:1.7b` default) with a **Hybrid Python + Ollama Skill Engine** so writers, doctoral researchers, and data scientists get grounded, whole-project editorial feedback with **zero outbound telemetry**, **zero cloud lock-in**, and **zero GPU overheating**.

---

## 1. Pure Apache-2.0 US/European Model Catalog & Data Sovereignty

Official Multi-Writer **All-in-One Offline-AI Bundles** (`Multi-Writer-Windows-OfflineAI.zip`, `Multi-Writer-macOS-OfflineAI.zip`, `Multi-Writer-Linux-OfflineAI.tar.gz`) pre-pack portable MIT-licensed **Ollama** together with `smollm2:1.7b` ready to run completely offline on first launch.

All models in `SAFE_OFFLINE_MODELS` (`multi_writer/ai/offline_ai.py`) are strictly audited for **Apache-2.0 commercial cleanliness** and **US/European provenance** (zero gated weights, zero non-commercial clauses, zero phone-home APIs):

| Model Identifier | Provider & Origin | Disk Footprint | Runtime RAM | License | Recommended Hardware & Role |
|---|---|---:|---:|---|---|
| **`smollm2:1.7b`** *(Default Pre-Bundled)* | Hugging Face (USA / France) | ~1,050 MB | ~1.5 GB | **Apache-2.0** | Default all-around academic, technical, and creative editing on standard laptops |
| **`smollm2:360m`** | Hugging Face (USA / France) | ~270 MB | ~500 MB | **Apache-2.0** | Ultra-lightweight inference for older laptops, thin-and-lights, or constrained VMs |
| **`granite3.1-dense:2b`** | IBM Research (USA) | ~1,500 MB | ~1.9 GB | **Apache-2.0** | Enterprise & formal scholarly prose synthesis on machines with ≥8 GB RAM |

### Data-Sovereignty & Zero-Telemetry Guarantees
1. **No Unsolicited Network Calls:** At inference time, Multi-Writer's `ManagedOllamaRuntime` binds strictly to `127.0.0.1` loopback and routes any accidental external HTTP/HTTPS request to the loopback discard proxy (`http://127.0.0.1:9`, RFC 863 Discard port).
2. **SSRF & Scheme Guard:** `OfflineAIEngine.validate_endpoint_url()` rejects non-`http`/`https` schemes (blocking `file://`, `ftp://`, `data://`, `gopher://`) and blocks all non-loopback hostnames unless `LocalAIConfig.allow_remote=True` is explicitly set by the caller.
3. **Zero Telemetry & Zero Prompt History:** `DO_NOT_TRACK=1` and `OLLAMA_NOHISTORY=1` are injected into every managed `ollama serve` environment. Your unpublished manuscripts, clinical cohorts, and student theses never leave your local disk.
4. **Opt-In Cloud Isolation:** Optional Cloud Gemini integration in the AI Assistant pane is strictly disabled by default and never stores keys in `os.environ`; if enabled, API keys are persisted only via the OS keychain (`keyring` under service `"Multi-Writer"`, account `"gemini_api_key"`) or kept in volatile session memory.
5. **Zero-RAM Pure-Python Fallback:** If Ollama is stopped, unloaded, or omitted (e.g., Lean Installer users), every review action and every built-in skill seamlessly degrades to Multi-Writer's deterministic Python pre-check and heuristic engine — consuming **0 MB of extra model RAM**.

---

## 2. Air-Gap Isolation, Thermal Protection & RAM Reclamation

Compact local LLMs can still spin up laptop fans or exhaust RAM if run unconstrained. `ManagedOllamaRuntime` and `LocalAIConfig` enforce hard hardware guardrails out of the box:

| Guardrail Layer | Parameter / Environment Variable | Default Value | Hard Clamp / Enforcement Mechanism | Purpose |
|---|---|---|---|---|
| **Loopback-Only Binding** | `OLLAMA_HOST` | `127.0.0.1:11434` | Validated via `validate_endpoint_url(..., allow_remote=False)` | Prevents LAN exposure or remote SSRF |
| **Loopback Discard Proxy** | `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` (+ lowercase) | `http://127.0.0.1:9` | Paired with `NO_PROXY=127.0.0.1,localhost,::1` during `ollama serve` | Drops any accidental outbound network request |
| **Telemetry & History Lock** | `DO_NOT_TRACK`, `OLLAMA_NOHISTORY` | `1`, `1` | Always injected in `build_airgapped_serve_env()` | Disables telemetry and local shell prompt history |
| **CORS Origin Restriction** | `OLLAMA_ORIGINS` | `http://127.0.0.1,http://localhost` | Hardcoded in serve environment | Prevents cross-origin browser access to loopback port |
| **GPU Thermal Bypass** | `LocalAIConfig.cpu_eco_mode` → `num_gpu` | `True` (`num_gpu=0`) | Forces CPU-only Eco inference when `cpu_eco_mode=True` | Prevents discrete/integrated laptop GPU overheating |
| **CPU Thread Cap** | `LocalAIConfig.max_threads` → `num_thread` | `2` | Clamped to `1..4` via `effective_num_threads()` | Keeps CPU cool and desktop UI responsive |
| **BLAS / GGML Thread Lock** | `OMP_NUM_THREADS`, `GGML_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, `OLLAMA_NUM_THREAD` | `2` (from `max_threads`) | Injected in `build_airgapped_serve_env(..., max_threads=2)` | Prevents `llama-server` / BLAS thread explosions (e.g. 40+ threads on 2-vCPU boxes) |
| **OS Scheduler Priority** | Windows `creationflags` / POSIX `preexec_fn` | `BELOW_NORMAL_PRIORITY_CLASS \| CREATE_NO_WINDOW` / `nice +10` | Applied when spawning managed `ollama serve` | Ensures typing latency stays instant during generation |
| **Context Window Cap** | `LocalAIConfig.num_ctx` | `2048` | Clamped to `512..4096` via `effective_num_ctx()` | Caps KV-cache memory overhead |
| **Output Token Cap** | `LocalAIConfig.num_predict` | `512` | Clamped to `64..2048` via `effective_num_predict()` | Bounds inference latency per request |
| **Concurrency Cap** | `OLLAMA_NUM_PARALLEL`, `OLLAMA_MAX_LOADED_MODELS` | `1`, `1` | Hardcoded in serve environment | Never loads two models simultaneously into RAM |
| **Idle Auto-Unload** | `OLLAMA_KEEP_ALIVE` / `LocalAIConfig.keep_alive` | `"2m"` | Passed to both serve env and `/api/generate` | Automatically frees ~1.5 GB RAM after 2 minutes idle |
| **Inference Timeout** | `LocalAIConfig.timeout_seconds` | `180.0` s | Used by `urllib.request.urlopen()` | Prevents premature timeouts on cold CPU-Eco loads |
| **Instant RAM Reclamation** | `OfflineAIEngine.unload_active_model()` / UI **Unload & Cool Down** | `keep_alive: 0` | POSTs `{"model": ..., "prompt": "", "keep_alive": 0, "stream": false}` to `/api/generate` + stops managed child process | Immediately reclaims model RAM on demand and on app exit (`atexit`) |

> **Child-Process Safety Rule:** `ManagedOllamaRuntime.stop_managed_daemon()` only terminates the `ollama serve` child process spawned by Multi-Writer itself. If you already run your own external `ollama` daemon on `127.0.0.1:11434`, Multi-Writer connects to it without spawning a duplicate and will never kill your external service on exit.

### One-Time Model Pull (Lean Installer Users)
If you installed the Lean distribution and later want to download one of the Apache-2.0 models (such as `smollm2:360m` or `granite3.1-dense:2b`), `ManagedOllamaRuntime.pull_model_once(model_name)` is **strictly user-initiated** (never called automatically). It temporarily spawns a rootless `ollama serve` on a free loopback port without the discard proxy, pulls weights into the user-space directory below, immediately terminates the temporary daemon, and returns to air-gapped serve mode:
- **Windows:** `%LOCALAPPDATA%\Multi-Writer\ollama_models`
- **macOS:** `~/Library/Application Support/Multi-Writer/ollama_models`
- **Linux:** `${XDG_DATA_HOME:-~/.local/share}/multi-writer/ollama_models`

---

## 3. Whole-Project Context Engine (`ProjectContextBuilder`)

Instead of seeing only a single pasted paragraph, `ProjectContextBuilder.build_full_project_context()` aggregates structured context across **all seven Multi-Writer project modules** and fits them cleanly within `num_ctx=2048` using **pure-Python Okapi BM25 ranking** (`k1=1.5`, `b=0.75`) and **dynamic proportional budget redistribution** (so populated modules automatically absorb unused character budget from empty modules):

```mermaid
flowchart LR
    B["Binder and Research Notes (non-trash chapters, synopses, notes)"] --> PCB["ProjectContextBuilder (Okapi BM25 + Dynamic Budget)"]
    EB["Character and World Bible (dossiers, entities)"] --> PCB
    PL["Plottr Timeline (plotlines, beats, scene cards)"] --> PCB
    RF["Reference Library (citekeys, authors, years, DOIs)"] --> PCB
    DS["Data Studio Workspace (dataset schema, stats, math report)"] --> PCB
    AS["Figures and Tables Asset Shelf (labels, captions, paths)"] --> PCB
    PCB --> PRE["Deterministic Python Skill Pre-Check"]
    PRE --> LLM["Air-Gapped Local Ollama (127.0.0.1, smollm2:1.7b)"]
    PRE --> FB["Zero-RAM Heuristic Fallback Report"]
```

### Module Allocation Weights (`include_modules`)
When invoking `build_full_project_context()` or running a skill with a custom `modules` list, the context builder selects from seven canonical module keys:

| Module Key | Default Budget Share | Indexed Project Data |
|---|---:|---|
| `overview` | 20% | Project title, author, total words vs. target, module counts, hierarchical Binder outline (up to 35 items) |
| `prose` | 32% | Active chapter excerpt + BM25 query-ranked paragraphs from other non-trash chapters & research notes |
| `bible` | 12% | Character, Location, and Organization dossiers from Binder / Entity Bible |
| `plottr` | 10% | Plotlines, Story Beat columns, scene cards (status, act, characters, places) from `plottr.json` |
| `refs` | 10% | Query-prioritized Reference Library entries (`@citekey`, authors, year, title, journal) from `references.json` |
| `data` | 10% | Active Data Studio dataset schema, min/max/mean numeric stats, sample rows, active chart, and latest math report from `data_studio/workspace.json` |
| `assets` | 6% | Labelled figures and tables (`fig:*`, `tab:*`, captions) from `figures/assets_shelf.json` |

---

## 4. Complete Reference: All 7 Built-In Hybrid Python + Ollama Skills

Small 360M–2B models excel when they do **not** have to count words, verify citekeys, or parse LaTeX environments in their head. Every built-in skill in `multi_writer/ai/skills.py` executes a **two-stage hybrid pipeline**:

1. **Stage 1 — Deterministic Python Pre-Check:** Computes exact counts, regex/AST diagnostics, cross-module diffs, and structured severity findings (`ERROR`, `WARN`, `INFO`) with zero hallucination.
2. **Stage 2 — Compact (<220-token) 1B-Optimized Ollama Synthesis:** Feeds the verified pre-check summary plus a targeted module slice (`max_chars=3600`) to `smollm2:1.7b` using skill-calibrated `temperature` and `max_predict`. If Ollama is unavailable, Stage 1's Markdown report is returned cleanly on its own.

| # | Exact Skill ID | Display Name | Scope | Modules Sliced | Temp / `max_predict` | Deterministic Python Pre-Check Diagnostics | Ideal Use Case |
|---:|---|---|---|---|---:|---|---|
| 1 | `academic_rigor_style` | **Academic Rigor & British/Plain-English Style** | `active_chapter` | `overview`, `prose`, `refs` | `0.20` / `420` | Consecutive passive-voice chains, dense sentences (`>30` words), dense paragraphs (`>150` words), acronyms used without `Full Term (ACR)` first-use expansion, hedging qualifiers, UK vs. US spelling consistency | Polishing PhD thesis chapters, grant proposals, and peer-reviewed journal drafts |
| 2 | `latex_biblatex_auditor` | **LaTeX & BibLaTeX Auditor** | `entire_project` | `overview`, `prose`, `refs`, `assets` | `0.15` / `420` | Extracts `\cite`, `\parencite`, `\parencites`, `\textcites`, `\autocite`, and `[@key]` against Reference Library; checks duplicate `\label{}` and unresolved `\ref{}`/`\eqref{}`/`\cref{}`; audits `booktabs` (`\toprule`/`\bottomrule` vs. `\hline`, vertical `|` rules); validates `\begin`/`\end`, `\[`/`\]`, and `$$` balance | Pre-compilation Overleaf & thesis hygiene audits before dual PDF/DOCX export |
| 3 | `cross_chapter_continuity` | **Cross-Chapter Continuity & Consistency** | `entire_project` | `overview`, `prose`, `bible`, `plottr` | `0.20` / `450` | Flags Bible dossiers absent from prose, Plottr characters/places missing from Bible, Levenshtein-distance-1 proper-name spelling variants across chapters, mixed hyphenation (`multi-caller` vs. `multicaller`), and conflicting counts paired with the same unit noun across chapters (e.g., `505 samples` vs. `490 samples`) | Whole-book continuity sweeps for novels, multi-chapter monographs, and dissertations |
| 4 | `data_figures_citations` | **Data, Figures & Citations Alignment** | `entire_project` | `overview`, `prose`, `refs`, `data`, `assets` | `0.15` / `450` | Cross-checks prose citations vs. Reference Library, unreferenced Asset Shelf figures/tables, dangling `fig:`/`tab:` `\ref{}` targets, Data Studio column coverage in prose, and explicit `n = X` prose counts vs. active dataset row count | Scientific reproducibility verification across prose, tables, figures, and statistics |
| 5 | `conciseness_bloat_trimmer` | **Conciseness & Bloat Trimmer** | `active_chapter` | `overview`, `prose` | `0.30` / `450` | Flags sentences `>35` words, 15 wordy filler phrases (`due to the fact that` → `because`, `in order to` → `to`), nominalisations (`utilisation` → `use`, `conduct an evaluation` → `evaluate`), immediate word duplicates (`the the`), repeated content words, and computes estimated trimmable word savings | Cutting word count to meet strict journal abstract/body quotas |
| 6 | `creative_scene_craft` | **Creative Scene Craft** | `active_chapter` | `overview`, `prose`, `bible`, `plottr` | `0.35` / `450` | Audits yWriter Goal/Conflict/Outcome and POV metadata completeness, spoken dialogue ratio (%), mixed 1st/3rd-person narrative pronoun shifts outside quotes, distancing filter phrases (`he saw`, `she noticed`), `-ly` adverb density (`>3%`), and sentence-length standard deviation (pacing rhythm) | Developmental editing for fiction chapters, short stories, and screenplays |
| 7 | `executive_summarizer` | **Executive & Chapter Summarizer** | `entire_project` | `overview`, `prose`, `bible`, `plottr`, `refs`, `data`, `assets` | `0.25` / `450` | Calculates total words vs. target (% complete), draft status breakdown, Plottr completed/total beat cards, chapters missing Corkboard synopses, and extracts per-chapter lead-sentence digests | Supervisor progress briefs, executive abstracts, and auto-filling Corkboard synopses |

### Running Skills from the Desktop UI & Python API
- **In Desktop Studio:** Open the **AI Assistant** right dock, select any built-in or custom skill from the **Skill Picker** dropdown, optionally enter a specific focus question, and click **Run Skill**. Click **+ Custom Skill** to create or delete project-specific skills directly from the UI.
- **From Python:**
  ```python
  from multi_writer.ai.offline_ai import LocalAIConfig, OfflineAIEngine
  from multi_writer.core.project import MultiWriterProject

  project = MultiWriterProject("/path/to/My_Thesis")
  project.load()

  engine = OfflineAIEngine(LocalAIConfig(model="smollm2:1.7b", cpu_eco_mode=True, max_threads=2))
  result = engine.run_skill(
      "latex_biblatex_auditor",
      project,
      user_question="Check Chapter 4 citations and table booktabs compliance.",
  )
  print(result.data["feedback"])
  engine.unload_active_model()  # Immediately reclaim RAM
  ```

---

## 5. Authoring Custom Per-Project Skills (`<project>/ai_skills/*.md`)

You can create unlimited domain-specific skills — such as clinical genomics reporting checklists, legal contract reviewers, fantasy magic-system validators, or journal-specific style editors — by placing Markdown files in `<project_root>/ai_skills/*.md`.

`SkillRegistry` discovers all non-hidden `.md` files in `<project_root>/ai_skills/` (rejecting symlinks and path-traversal attempts via `PathSecurity.safe_join`), preserves built-in skill IDs against accidental overwrite, and writes edits atomically via `atomic_write()`.

### Frontmatter Schema
| Field | Allowed Values | Default | Description |
|---|---|---|---|
| `name` | String | Title-cased filename | Human-readable name displayed in the Skill Picker |
| `description` | String | `"Custom per-project offline AI skill."` | Short summary shown in tooltips and fallback output |
| `scope` | `entire_project` \| `active_chapter` | `entire_project` | Whether the skill focuses on the whole project or active document |
| `temperature` | `0.0` – `2.0` | `0.25` | Sampling temperature (lower `0.1–0.2` for technical audits; `0.35–0.6` for brainstorming) |
| `max_predict` | `64` – `2048` | `420` | Maximum tokens generated per invocation |
| `modules` | Comma-separated or YAML list from `{overview, prose, bible, plottr, refs, data, assets}` | `overview, prose` | Which project modules `ProjectContextBuilder` slices into the prompt |

### Ready-to-Use Template (`<project>/ai_skills/clinical_stard_check.md`)
Save the following file inside your project's `ai_skills/` directory (or create it through the **+ Custom Skill** dialog):

```markdown
---
name: Clinical Methods & STARD/TRIPOD Check
description: Audits diagnostic accuracy methods for sample-size reporting, confidence intervals, and anonymisation hygiene.
scope: active_chapter
temperature: 0.15
max_predict: 420
modules: overview, prose, data, refs, assets
---

You are an offline clinical biostatistics reviewer checking an academic manuscript
against STARD and TRIPOD reporting standards. Rely strictly on the verified project
snapshot and excerpt provided; never invent numbers, p-values, or citations.
Provide concise Markdown bullet points covering:
1. Missing sample sizes (n), denominators, or 95% confidence intervals alongside point estimates.
2. Any mismatch between reported metrics in prose and the active Data Studio workspace.
3. Missing ethics approval, consent, or de-identification statements.
4. Unreferenced figures or tables that should be cited explicitly in the Results narrative.
```

> **Tip for 1B-Class Models:** Keep the Markdown instruction body concise (**under ~200 tokens**; you can verify with `multi_writer.ai.skills.estimate_token_count()`) and enumerate 3–4 concrete numbered checks. Compact, structured instructions dramatically improve signal-to-noise ratio on `smollm2:1.7b` and `smollm2:360m`.

### Programmatic Custom Skill CRUD
```python
from multi_writer.ai.skills import OfflineAISkill, save_custom_skill, list_skills, delete_custom_skill

custom = OfflineAISkill(
    skill_id="journal_abstract_tightener",
    name="Journal Abstract Tightener (250-Word Cap)",
    description="Checks abstract structure (Background, Methods, Results, Conclusion) and trims to 250 words.",
    system_prompt=(
        "Audit the abstract for Background, Methods, Results, and Conclusion clarity. "
        "Suggest concrete cuts to stay strictly under 250 words without dropping empirical numbers."
    ),
    scope="active_chapter",
    modules=("overview", "prose", "data"),
    temperature=0.2,
    max_predict=380,
    builtin=False,
)
saved_path = save_custom_skill("/path/to/My_Thesis", custom)
print("Saved custom skill:", saved_path)
print("Total available skills:", [s.skill_id for s in list_skills("/path/to/My_Thesis")])
# delete_custom_skill("/path/to/My_Thesis", "journal_abstract_tightener")
```

---

## 6. Building Portable Air-Gapped Bundles Locally (`scripts/bundle_offline_ollama.py`)

Anyone — including enterprise IT teams, university HPC clusters, and air-gapped clinical labs — can reproducibly build a self-contained `ollama_bundle/` directory using **Python 3 standard library only** (zero third-party dependencies, zero Administrator/`sudo` permissions):

### CLI Flags
```bash
python3 scripts/bundle_offline_ollama.py \
  --out-dir ollama_bundle \
  --model smollm2:1.7b \
  --platform linux \
  --cpu-only-eco
```

| Flag | Default | Description |
|---|---|---|
| `--out-dir <dir>` | `ollama_bundle` | Destination directory (`bin/`, optional `lib/ollama/`, `models/`, `BUNDLE_MANIFEST.json`) |
| `--model <tag>` | `smollm2:1.7b` | Ollama model tag to pre-pack (`smollm2:1.7b`, `smollm2:360m`, `granite3.1-dense:2b`, etc.) |
| `--platform <os>` | Auto-detected | Target OS archive: `windows` (`ollama-windows-amd64.zip`), `macos` (`ollama-darwin.tgz`), or `linux` (`ollama-linux-amd64.tar.zst` / `.tgz`) |
| `--cpu-only-eco` / `--no-cpu-only-eco` | Enabled (`True`) | Strips multi-GB GPU libraries (`cuda`, `cublas`, `cudart`, `cudnn`, `nvrtc`, `nvjitlink`, `rocm`, `hipblas`, `rocblas`, `hiprtc`, `amdhip`, `vulkan`) while keeping CPU runners (`ggml-base`, `ggml-cpu-*`) intact |
| `--dry-run` | Off (`False`) | Prints the full JSON build plan (candidate URLs, stripped GPU tokens, license map, paths) without performing any network download |

### What the Builder Produces & Verifies
1. **Archive Security:** Validates every archive member and symlink target against Zip-Slip and Tar path-traversal (`validate_safe_archive_member()`) before extracting. Supports `.zip`, `.tgz`/`.tar.gz`, and `.tar.zst` (streaming via `zstd`, Python `compression.zstd` / `zstandard`, or validated `tar --zstd`).
2. **Loopback Pre-Packing:** Launches the extracted portable `ollama serve` on an ephemeral `127.0.0.1:<free_port>` with `OLLAMA_MODELS=<out-dir>/models`, pulls `--model`, verifies presence via `ollama list` and `manifests/` + `blobs/`, and cleanly terminates the temporary server.
3. **Manifest Output:** Writes `<out-dir>/BUNDLE_MANIFEST.json` recording `ollama_release_tag`, `model`, `model_origin`, `commercial_safe`, `cpu_only_eco`, `bundle_size_mb`, `stripped_gpu_files`, `licenses` (`Ollama: MIT`, `SmolLM2: Apache-2.0`), and `airgapped_ready: true`.

Place the generated `ollama_bundle/` directory directly alongside the `Multi-Writer` executable (or inside `Multi-Writer.app/Contents/MacOS/ollama_bundle` on macOS). `ManagedOllamaRuntime.find_ollama_binary()` and `find_models_dir()` auto-detect it on startup for instant air-gapped operation.
