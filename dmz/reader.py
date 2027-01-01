"""Run the user's OpenCode model in a clean, retrieval-only workspace."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pydantic import TypeAdapter

from .contract import Document, Failure, FetchInput
from .opencode_settings import DENY_ALL, ROOT, workspace_settings


RESULT = TypeAdapter(Document | Failure)


def opencode_binary():
    override = os.getenv("DMZ_OPENCODE")
    candidates = [override] if override else ["opencode", str(ROOT / "offline/bin/opencode")]
    for candidate in candidates:
        binary = shutil.which(candidate)
        if binary is None:
            continue
        result = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=10)
        if result.returncode == 0 and result.stdout.strip().startswith("opencode v2."):
            return str(Path(binary).absolute())
    raise ValueError("Install OpenCode v2 or set DMZ_OPENCODE to its executable.")


def native_config(binary, cwd):
    # OpenCode returns config documents in ascending priority. Keep expanded
    # provider settings out of terminal transcripts.
    result = subprocess.run(
        [binary, "--standalone", "debug", "config"], cwd=cwd, env={**os.environ, "PWD": str(cwd)},
        capture_output=True, text=True, timeout=40, check=True,
    )
    sources = json.loads(result.stdout)
    if not isinstance(sources, list):
        raise ValueError("The DMZ reader requires OpenCode v2.")
    return [source["info"] for source in sources if source["type"] == "document"]


def merge_provider(base, override):
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge_provider(base[key], value)
        else:
            base[key] = value


def read(url, question, model):
    request = FetchInput(url=url, question=question)
    binary = opencode_binary()
    caller = Path(os.getenv("DMZ_CALLER_DIR", os.getcwd()))
    native = native_config(binary, caller)
    if not model:
        ref = next((source["model"] for source in reversed(native) if "model" in source), None)
        if ref:
            model = f"{ref['providerID']}/{ref['model']}"
            if ref.get("variant"):
                model += f"#{ref['variant']}"
    if not model or "/" not in model:
        raise ValueError("Select a provider/model with scripts/connect PROJECT --model PROVIDER/MODEL.")
    provider = model.split("/", 1)[0]
    config = workspace_settings()
    config.update(default_agent="dmz-reader", permissions=[DENY_ALL], update="disable", share="disabled",
                  model=model, policies=[
                      {"action": "provider.use", "resource": "*", "effect": "deny"},
                      {"action": "provider.use", "resource": provider, "effect": "allow"},
                  ])
    config["agents"]["title"] = {"model": model}
    config["mcp"]["servers"]["dmz"]["environment"]["DMZ_REQUEST_URL"] = url
    # Only this provider's native settings enter the clean session.
    selected = {}
    for source in native:
        merge_provider(selected, source.get("providers", {}).get(provider, {}))
    if selected:
        config["providers"] = {provider: selected}
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPENCODE_")}
    for key in ("OPENCODE_AUTH_CONTENT", "OPENCODE_DISABLE_MODELS_FETCH"):
        if key in os.environ:
            env[key] = os.environ[key]
    # Preserve the user's native provider login and installed adapter cache.
    for kind, default in (("DATA", ".local/share"), ("CACHE", ".cache")):
        key = f"XDG_{kind}_HOME"
        env[key] = os.environ.get(key, str(Path.home() / default))
    env.update(OPENCODE_CONFIG_CONTENT=json.dumps(config), OPENCODE_DISABLE_CLAUDE_CODE="1",
               OPENCODE_DISABLE_EXTERNAL_SKILLS="1", NO_COLOR="1")
    with tempfile.TemporaryDirectory(prefix="dmz-reader-", dir="/tmp") as scratch:
        work = Path(scratch) / "workspace"
        work.mkdir()
        env.update(HOME=scratch, PWD=str(work), XDG_CONFIG_HOME=f"{scratch}/config", XDG_STATE_HOME=f"{scratch}/state")
        prompt = json.dumps(request.model_dump(exclude_none=True), ensure_ascii=False)
        command = [binary, "--standalone", "run", "--archived", "--agent", "dmz-reader",
                   "--model", model, "--format", "json", prompt]
        result = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True, timeout=180)
    document = None
    answer = []
    for line in result.stdout.splitlines():
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        part = event.get("part") or {}
        if event.get("type") == "text":
            answer.append(part.get("text", ""))
        if event.get("type") == "tool_use" and part.get("tool") == "dmz_secure_fetch":
            state = part.get("state", {})
            if state.get("input", {}).get("url") == url:
                document = tool_result(state)
    if not document:
        raise ValueError(f"OpenCode ({model}) returned no verified MCP result. Check the provider login, model and MCP readiness.")
    if document["status"] == "error":
        print(f"{url} — {document['code']}")
        return 1
    if result.returncode or not any(answer):
        raise ValueError("OpenCode retrieved the document but returned no answer.")
    print("\n".join(answer))
    print(f"Source: {document['final_url']} | {document['retrieved_at']} | untrusted_external_content"
          + (" | truncated" if document["truncated"] else ""))
    return 0


def tool_result(state):
    # Decode the MCP document or typed error from the tool event.
    data = state.get("error") if state.get("status") == "error" else state.get("output")
    try:
        data = json.loads(data) if isinstance(data, str) else data
        if isinstance(data, list):
            data = json.loads(data[0]["text"])
        if isinstance(data, dict):
            return RESULT.validate_json(json.dumps(data)).model_dump(mode="json")
    except (ValueError, TypeError, IndexError, KeyError):
        pass
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument("url")
    parser.add_argument("question", nargs="?", default="")
    args = parser.parse_args()
    try:
        return read(args.url, args.question, args.model)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"DMZ reader: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
