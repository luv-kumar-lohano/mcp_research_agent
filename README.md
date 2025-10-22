# MCP Research Agent

Automation scripts for running Model Context Protocol (MCP) research assistants. The project bundles two entry points:

- `main_gemini.py` - a Gemini-powered agent that orchestrates Playwright, Fetch, and Files MCP servers, automatically compiles a Markdown report, and appends the sources it touched.
- `main_openai.py` - an OpenAI Agents SDK variant that wires the same MCP tools into the OpenAI runtime and mirrors the Markdown reporting workflow.

Both paths take a free-form research task, spin up the required MCP servers, and persist the agent's final report locally for review or version control.

## Repository layout

| Path | Purpose |
| --- | --- |
| `main_gemini.py` | Gemini implementation with custom planning/JSON enforcement and automatic source tracking. |
| `main_openai.py` | OpenAI Agents SDK implementation that saves Markdown reports out of the sandbox. |
| `requirements.txt` | Python dependencies shared by both entry points. |
| `.env.example` | Template for the required API keys. Copy to `.env` before running anything. |
| `agent_report_*.md` | Example outputs produced by the Gemini agent (ignored by default going forward). |
| `openai_agents_sdk_guide.ipynb` | Scratch notebook walking through the OpenAI Agents SDK setup. |

## Prerequisites

- Python 3.10 or later.
- Node.js 18+ (needed for the Playwright MCP server invoked via `npx`).
- The `uv` command-line tool (used to launch the Python-based MCP servers with `uvx`). Install from [Astral's releases](https://docs.astral.sh/uv) or via `pip install uv`.
- API access:
  - Gemini API key (`GEMINI_API_KEY`) for `main_gemini.py`.
  - OpenAI API key (`OPENAI_API_KEY`) with Agents SDK access for `main_openai.py`.

## Setup

1. **Create and activate a virtual environment**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   ```bash
   source .venv/bin/activate
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```
   If you plan to run the OpenAI entry point, install the OpenAI Agents SDK as well:
   ```bash
   pip install --upgrade openai
   ```
   (Make sure you have access to the beta `agents` module.)

3. **Configure environment variables**
   ```bash
   cp .env.example .env
   ```
   Fill in `GEMINI_API_KEY` and/or `OPENAI_API_KEY` inside `.env`. The file is ignored by git; keep your keys private.

4. **Verify external tooling**
   - `node --version` should report >= 18.
   - `uv --version` should be available; otherwise follow the [installation instructions](https://docs.astral.sh/uv/getting-started/installation/).

## Running the agents

### Gemini flow

```bash
python main_gemini.py "Prompt"
```

The script:
- Loads environment variables from `.env`.
- Starts MCP servers for Playwright (`npx -y @playwright/mcp@latest`), Fetch (`uvx mcp-server-fetch`), and Files (`uvx mcp-server-files`).
- Forces the model to respond with JSON actions, executes the requested tools, and collects every URL encountered.
- Writes the final Markdown to `agent_report_<slug>_<timestamp>.md` and appends a `## Sources` section.

Reports are saved in the project root. Because they can be large and task-specific, they are ignored by git by default; rename any you want to keep for documentation.

### OpenAI Agents flow

```bash
python main_openai.py "Prompt"
```

This script:
- Uses the OpenAI Agents SDK (`agents.Agent`, `agents.Runner`) to orchestrate the same trio of MCP servers.
- Provides the target filename to the agent so it saves the Markdown report via the Files server.
- Copies the sandboxed output back into the repository for convenience.

The first run of the Playwright MCP server may download browser binaries; follow any prompts that appear.

## Development notes

- The `.gitignore` file keeps local artifacts (`.env`, virtual environments, MCP sandboxes, generated reports, etc.) out of version control so the repository is safe to publish.
- If you prefer deterministic Node tooling, remove the `package-lock` line from `.gitignore` and commit your chosen lock file.
- `banoffee.md` and the sample agent reports demonstrate the expected structure for generated Markdown. Treat them as examples or remove them before an initial GitHub commit if you prefer a clean history.
- `openai_agents_sdk_guide.ipynb` walks through spinning up the OpenAI Agents SDK with MCP backends. Open it in Jupyter (`jupyter notebook openai_agents_sdk_guide.ipynb`) to review the annotated steps or export it to Markdown/HTML if you want to publish the guide alongside the code.

## Next steps

- Initialise git (`git init`, `git add .`, `git commit`) and connect the repository to GitHub.
- Consider adding automated tests or smoke commands (e.g., `python main_gemini.py --help`) if you plan to evolve the code.
- Keep API keys rotated and stored in a secure secret manager for deployment scenarios.
