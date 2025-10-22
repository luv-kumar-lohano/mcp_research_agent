# main_openai_generic.py — minimal changes to make your OpenAI Agents + MCP script reusable for ANY topic
# Usage:
#   python main_openai_generic.py "Find a great recipe for Banoffee Pie, then summarize it in markdown"
#   python main_openai_generic.py "Research diffusion policy in robotics and summarize key papers"
#   # or run with no args and you'll be prompted
#
# Notes:
# - Keeps your original structure and MCP servers.
# - Adds a CLI/input task, auto filenames, and asks the agent to save to that file.
# - Prints the sandbox path to the saved file and makes a local copy in the CWD.

import asyncio
import os
import sys
import re
import shutil
from datetime import datetime

async def main():
    # The imports

    from dotenv import load_dotenv
    from agents import Agent, Runner, trace
    from agents.mcp import MCPServerStdio
    from IPython.display import Markdown, display

    load_dotenv(override=True)

    # ---- Helpers ----
    def slugify(text: str, max_len: int = 60) -> str:
        text = text.strip().lower()
        text = re.sub(r"[^\w\s-]", "", text)
        text = re.sub(r"[\s_-]+", "-", text).strip("-")
        return text[:max_len] if text else "report"

    # Grab the user task (from CLI args or prompt)
    user_task = " ".join(sys.argv[1:]).strip()
    if not user_task:
        user_task = input("Enter your task: ").strip()
    if not user_task:
        raise SystemExit("No task provided.")

    # Auto filename (agent will save to this inside the sandbox via Files MCP)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_name = f"report_{slugify(user_task)}_{ts}.md"

    # ---- Cell Separator ----

    # A python based MCP server
    fetch_params = {"command": "uvx", "args": ["mcp-server-fetch"]}

    async with MCPServerStdio(params=fetch_params, client_session_timeout_seconds=60) as server:
        fetch_tools = await server.list_tools()

    _ = fetch_tools  # keep original variable

    # ---- Cell Separator ----

    # A Javacript based MCP server
    playwright_params = {"command": "npx","args": [ "@playwright/mcp@latest"]}

    async with MCPServerStdio(params=playwright_params, client_session_timeout_seconds=60) as server:
        playwright_tools = await server.list_tools()

    _ = playwright_tools  # keep original variable

    # ---- Cell Separator ----

    # A JavaScript based MCP server (filesystem)
    sandbox_path = os.path.abspath(os.path.join(os.getcwd(), "sandbox"))
    os.makedirs(sandbox_path, exist_ok=True)  # ensure it exists
    files_params = {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", sandbox_path]}

    async with MCPServerStdio(params=files_params) as server:
        file_tools = await server.list_tools()

    _ = file_tools  # keep original variable

    # ---- Cell Separator ----

    instructions = f"""
    You browse the internet to accomplish your instructions.
    Be persistent until you have solved your assignment,
    trying different options and sites as needed.

    Requirements:
    - Prefer using Playwright for interactive navigation and the Files server to write files.
    - Produce a clean, well-structured Markdown report.
    - ALWAYS include a short "## Sources" section with the URLs you used (numbered list).
    - Save the final Markdown to the file name: {out_name}  (use the Files MCP server).
    """

    # Keep structure: just add fetch server into the agent for better crawling
    async with MCPServerStdio(params=fetch_params, client_session_timeout_seconds=60) as fetch_mcp_server:
        async with MCPServerStdio(params=playwright_params, client_session_timeout_seconds=60) as playwright_mcp_server:
            async with MCPServerStdio(params=files_params, client_session_timeout_seconds=10) as files_mcp_server:
                agent = Agent(
                    name="investigator",
                    instructions=instructions,
                    model="gpt-4o-mini",
                    mcp_servers=[fetch_mcp_server, playwright_mcp_server, files_mcp_server],
                )
                with trace("investigate"):
                    # Pass the user's task directly; filename is provided via `instructions` above
                    result = await Runner.run(agent, user_task)
                    # show in notebooks (harmless if run in terminal)
                    try:
                        display(Markdown(result.final_output))
                    except Exception:
                        pass

    # Print where the agent wrote the file inside the sandbox,
    # and make a local copy in the current working directory for convenience.
    sandbox_file = os.path.join(sandbox_path, out_name)
    print(f"[info] Sandbox path (Files MCP root): {sandbox_path}")
    print(f"[info] Expected sandbox file: {sandbox_file}")

    try:
        if os.path.exists(sandbox_file):
            local_copy = os.path.abspath(out_name)
            shutil.copyfile(sandbox_file, local_copy)
            print(f"[OK] Local copy saved at: {local_copy}")
        else:
            print("[warn] Could not find the file in sandbox (the agent may not have written it).")
    except Exception as e:
        print(f"[warn] Copy step failed: {e}")

    # ---- Cell Separator ----


if __name__ == '__main__':
    asyncio.run(main())
