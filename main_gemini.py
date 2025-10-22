# main_gemini_agent.py — Gemini-driven MCP agent (Playwright/Fetch/Files) that ALWAYS appends source URLs
# Usage:
#   python main_gemini_agent.py "Find a great recipe for Banoffee Pie, then summarize it in markdown"
#
# Setup:
#   pip install google-generativeai mcp python-dotenv uv
#   Create .env with GEMINI_API_KEY=your_key
#
# Starts MCP servers:
#   - Playwright (JS): npx -y @playwright/mcp@latest
#   - Fetch (Py):      uvx mcp-server-fetch
#   - Files (Py):      uvx mcp-server-files  (best-effort; local save is guaranteed)

import asyncio
import json
import os
import re
import sys
import subprocess
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Set

from dotenv import load_dotenv
import google.generativeai as genai

# MCP SDK
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

MODEL_NAME = "gemini-2.5-pro"
MAX_STEPS = 8
MAX_RESULT_CHARS = 12000
SAVE_BASENAME = "agent_report"
PLAYWRIGHT_CMD = ("npx", ["-y", "@playwright/mcp@latest"])
FETCH_CMD      = ("uvx", ["mcp-server-fetch"])
FILES_CMD      = ("uvx", ["mcp-server-files"])

AGENT_INSTRUCTIONS = """You are a careful, persistent research/browsing agent.
You can call TOOLS to browse, fetch pages, extract data, and save files.
Plan step-by-step. Prefer using:
- fetch/http tools for direct HTTP GET of pages and assets;
- playwright tools for interactive navigation (clicking, waiting, dynamic sites);
- files tools to write files if needed.
When you have enough information, produce a clean Markdown FINAL answer (concise, cited if possible).
"""

FORMAT_INSTRUCTIONS = """OUTPUT FORMAT (MANDATORY):
Respond ONLY in JSON (no prose) with either:
1) {"action":"tool","tool":"<tool_name>","server":"playwright|fetch|files","args":{...}}
or
2) {"action":"final","markdown":"..."}
Do NOT include any other keys. Do NOT include code fences.
"""

# ---------- MCP helpers ----------
@asynccontextmanager
async def mcp_session(command: str, args: List[str]):
    params = StdioServerParameters(command=command, args=args, env=None)
    async with stdio_client(params) as (stdio, write):
        async with ClientSession(stdio, write) as session:
            await session.initialize()
            yield session

async def list_tools(session: ClientSession) -> List[Dict[str, Any]]:
    resp = await session.list_tools()
    tools = []
    for t in resp.tools:
        tools.append({
            "name": t.name,
            "description": t.description or "",
            "input_schema": getattr(t, "inputSchema", None)
        })
    return tools

async def call_tool_text(session: ClientSession, tool_name: str, arguments: Dict[str, Any]) -> str:
    result = await session.call_tool(tool_name, arguments)
    parts = []
    for c in result.content:
        if getattr(c, "type", None) == "text":
            parts.append(getattr(c, "text", ""))
    return "\n".join(p for p in parts if p).strip()

def cap(s: str, n: int = MAX_RESULT_CHARS) -> str:
    return s if len(s) <= n else s[:n] + "\n…[truncated]"

def slugify(text: str, max_len: int = 60) -> str:
    text = text.strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_-]+", "-", text).strip("-")
    return text[:max_len] if text else "report"

def json_only(s: str) -> Dict[str, Any]:
    s = s.strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    m = re.search(r"\{(?:[^{}]|(?R))*\}", s)
    if m:
        return json.loads(m.group(0))
    raise ValueError("Model did not return valid JSON.")

def tool_catalog_str(p_tools, fch_tools, fil_tools) -> str:
    def fmt(block, server_name):
        lines = [f"- SERVER: {server_name}"]
        for t in block:
            lines.append(f"  * {t['name']}: {t.get('description','')}")
        return "\n".join(lines)
    return "\n".join([fmt(p_tools,"playwright"), fmt(fch_tools,"fetch"), fmt(fil_tools,"files")])

# ---------- URL collection ----------
def collect_urls_from_args(args: Dict[str, Any]) -> List[str]:
    urls: List[str] = []
    def add(u):
        if isinstance(u, str) and (u.startswith("http://") or u.startswith("https://")):
            urls.append(u)
    for k, v in args.items():
        if k.lower() in {"url", "href", "target"}:
            add(v)
        elif isinstance(v, (list, tuple)):
            for item in v:
                add(item)
        elif isinstance(v, dict):
            # nested dicts
            for vv in v.values():
                add(vv)
    return urls

# ---------- Agent ----------
async def run_agent(user_task: str) -> str:
    playwright = fetch = files = None
    p_tools = fch_tools = fil_tools = []
    collected_urls: Set[str] = set()

    # Try Playwright (optional)
    try:
        async with mcp_session(*PLAYWRIGHT_CMD) as p:
            playwright = p
            p_tools = await list_tools(playwright)
            # Keep the session open by delegating to loop inside this context
            return await agent_loop(user_task, playwright, p_tools, collected_urls)
    except Exception:
        # If Playwright fails, still proceed (Fetch will be opened in loop as needed)
        return await agent_loop(user_task, None, [], collected_urls)

async def agent_loop(
    user_task: str,
    playwright: Optional[ClientSession],
    p_tools: List[Dict[str, Any]],
    collected_urls: Set[str],
) -> str:

    # Lazily open fetch/files when requested
    fetch = None
    fch_tools: List[Dict[str, Any]] = []
    files = None
    fil_tools: List[Dict[str, Any]] = []

    def ensure_fetch():
        nonlocal fetch, fch_tools
        return fetch is not None

    def ensure_files():
        nonlocal files, fil_tools
        return files is not None

    model = genai.GenerativeModel(MODEL_NAME)

    observation = ""
    step = 0

    while step < MAX_STEPS:
        step += 1

        # open fetch/files only when they’re about to be used
        catalog = tool_catalog_str(p_tools, fch_tools, fil_tools)

        system_prompt = (
            AGENT_INSTRUCTIONS + "\n\n" + FORMAT_INSTRUCTIONS +
            "\n\nAVAILABLE TOOLS:\n" + catalog +
            "\n\nIMPORTANT:\n"
            "- Use 'fetch' for HTTP GET of URLs (page HTML/text).\n"
            "- Use 'playwright' for interactive navigation on dynamic sites.\n"
            "- Use 'files' if you want to write files; FINAL must still be markdown here.\n"
            "- Prefer to include citations/links inline in FINAL.\n"
        )

        user_block = f"USER TASK:\n{user_task}\n\n"
        if observation:
            user_block += f"LAST OBSERVATION (truncated):\n{cap(observation)}\n\n"

        gen_kwargs = {"generation_config": {"response_mime_type": "application/json"}}
        resp = model.generate_content([{"text": system_prompt}, {"text": user_block}], **gen_kwargs)
        raw = resp.text or ""
        try:
            plan = json_only(raw)
        except Exception:
            resp = model.generate_content(
                [{"text": system_prompt + "\nReturn ONLY JSON."}, {"text": user_block}],
                **gen_kwargs
            )
            plan = json_only(resp.text or "")

        action = (plan.get("action") or "").lower()
        if action == "final":
            markdown = (plan.get("markdown") or "").strip()
            if not markdown:
                markdown = "# Result\n\n(No content produced.)"

            # Always append a Sources section from collected URLs (deduped)
            if collected_urls:
                markdown += "\n\n## Sources (captured)\n"
                for i, u in enumerate(sorted(collected_urls), 1):
                    markdown += f"{i}. {u}\n"

            out_path = await save_report(markdown, user_task)
            return f"[OK] Final report saved at: {out_path}"

        if action != "tool":
            observation = f"Invalid action. Expected 'tool' or 'final'. Got: {plan}"
            continue

        server = (plan.get("server") or "").lower()
        tool = plan.get("tool")
        args = plan.get("args") or {}

        # collect URLs from args before executing
        for u in collect_urls_from_args(args):
            collected_urls.add(u)

        # Ensure the right server is ready
        session: Optional[ClientSession] = None
        if server == "playwright":
            if playwright is None:
                observation = "playwright server is not available."
                continue
            session = playwright
        elif server == "fetch":
            if not ensure_fetch():
                try:
                    async with mcp_session(*FETCH_CMD) as fch:
                        # open once for tooling in this step only:
                        fch_tools = await list_tools(fch)
                        # execute inside this context and capture output
                        observation = await safe_tool_call(fch, tool, args)
                        # exit context closes fetch; that’s fine (stateless GET)
                        continue
                except Exception as e:
                    observation = f"fetch server failed to start: {e}"
                    continue
            session = fetch
        elif server == "files":
            if not ensure_files():
                try:
                    async with mcp_session(*FILES_CMD) as fil:
                        fil_tools = await list_tools(fil)
                        observation = await safe_tool_call(fil, tool, args)
                        continue
                except Exception as e:
                    observation = f"files server failed to start: {e}"
                    continue
            session = files
        else:
            observation = f"Unknown server '{server}'."
            continue

        try:
            observation = await call_tool_text(session, tool, args)
            if not observation:
                observation = "(tool returned no text content)"
        except Exception as e:
            observation = f"Tool call failed: {e}"

    # Step limit reached -> save partial
    fallback = "# Result\n\n(Reached step limit before finalizing.)"
    if collected_urls:
        fallback += "\n\n## Sources (captured)\n" + "\n".join(sorted(collected_urls))
    out_path = await save_report(fallback, user_task)
    return f"[WARN] Reached step limit. Partial report saved at: {out_path}"

async def safe_tool_call(session: ClientSession, tool: str, args: Dict[str, Any]) -> str:
    try:
        return await call_tool_text(session, tool, args)
    except Exception as e:
        return f"Tool call failed: {e}"

async def save_report(markdown: str, user_task: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = f"{SAVE_BASENAME}_{slugify(user_task)}_{stamp}.md"
    out_path = os.path.abspath(base)
    Path(out_path).write_text(markdown, encoding="utf-8")

    # Print and provide a clickable file:// URI; try to auto-open
    uri = Path(out_path).as_uri()
    print(f"[OK] Local copy saved at: {out_path}")
    print(f"[Open link] {uri}")
    try:
        if os.name == "nt":
            os.startfile(out_path)  # Windows
        elif sys.platform == "darwin":
            subprocess.run(["open", out_path], check=False)
        else:
            subprocess.run(["xdg-open", out_path], check=False)
    except Exception:
        pass
    return out_path

# ---------- entry ----------
async def main():
    load_dotenv(override=True)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is not set. Create a .env with GEMINI_API_KEY=your_key")

    genai.configure(api_key=api_key)
    task = " ".join(sys.argv[1:]).strip() or input("Enter your task: ").strip()
    if not task:
        raise SystemExit("No task provided.")
    result = await run_agent(task)
    print(result)

if __name__ == "__main__":
    asyncio.run(main())
