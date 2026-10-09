"""HTTP adapters with model discovery from actual provider connections."""
import os
import re
import httpx

PROVIDERS = {
    "openai": {"name": "OpenAI", "url": "https://api.openai.com", "keyRequired": True},
    "anthropic": {"name": "Anthropic", "url": "https://api.anthropic.com", "keyRequired": True},
    "ollama": {"name": "Ollama (local)", "url": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"), "keyRequired": False},
    "litellm": {"name": "LiteLLM", "url": os.getenv("LITELLM_BASE_URL", "http://127.0.0.1:4000").rstrip("/"), "keyRequired": False},
}

class ProviderError(ValueError):
    pass

def validate_credentials(provider: str, key: str) -> None:
    if PROVIDERS[provider]["keyRequired"] and not key.strip():
        raise ProviderError(f"Connect {PROVIDERS[provider]['name']} before running")

def _headers(provider: str, key: str) -> dict:
    key = key.strip()
    validate_credentials(provider, key)
    if provider == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {key}"} if key else {}

async def _request(client: httpx.AsyncClient, provider: str, path: str, key: str, payload=None):
    try:
        response = await client.request("GET" if payload is None else "POST",
            PROVIDERS[provider]["url"] + path, headers=_headers(provider, key), json=payload)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Invalid provider response")
        return data
    except httpx.TimeoutException:
        raise ProviderError(f"{PROVIDERS[provider]['name']} timed out") from None
    except (httpx.HTTPError, ValueError) as error:
        if isinstance(error, ProviderError):
            raise
        # Provider response bodies and credentials never enter user-facing errors.
        raise ProviderError(f"Could not complete the {PROVIDERS[provider]['name']} request; check the connection and model") from None

async def list_models(provider: str, key: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        data = await _request(client, provider, "/api/tags" if provider == "ollama" else "/v1/models", key)
    entries = data.get("models", []) if provider == "ollama" else data.get("data", [])
    if not isinstance(entries, list):
        raise ProviderError("The provider returned an invalid model list")
    models = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        model_id = entry.get("name") if provider == "ollama" else entry.get("id")
        if not isinstance(model_id, str) or len(model_id) > 150 or not re.fullmatch(r"[A-Za-z0-9_.:/-]+", model_id):
            continue
        if provider == "openai" and (not model_id.startswith(("gpt-", "o1", "o3", "o4"))
                or any(kind in model_id for kind in ("audio", "realtime", "image", "transcribe", "tts", "search", "instruct", "gpt-3.5"))):
            continue
        display_name = entry.get("display_name")
        models.append({"id": f"{provider}:{model_id}", "provider": provider,
                       "model": model_id, "name": display_name if isinstance(display_name, str) and display_name else model_id})
    return sorted(models, key=lambda model: model["name"])

def _parts(parts, kind: str) -> str:
    if not isinstance(parts, list):
        raise ProviderError("The model returned an invalid answer")
    return "\n".join(part["text"] for part in parts if isinstance(part, dict)
                     and part.get("type") == kind and isinstance(part.get("text"), str))

async def complete(client: httpx.AsyncClient, provider: str, model: str, key: str,
                   prompt: str, instructions: str, *, reviewer: bool = False) -> str:
    limit = 1000 if reviewer else 2400
    if provider == "openai":
        data = await _request(client, provider, "/v1/responses", key,
            {"model": model, "input": prompt, "instructions": instructions,
             "max_output_tokens": limit, "store": False})
        if data.get("status") != "completed":
            raise ProviderError("OpenAI returned an incomplete response")
        output = data.get("output", [])
        if not isinstance(output, list):
            raise ProviderError("OpenAI returned an invalid answer")
        text = "\n".join(_parts(item.get("content", []), "output_text")
                         for item in output if isinstance(item, dict))
    elif provider == "anthropic":
        data = await _request(client, provider, "/v1/messages", key,
            {"model": model, "max_tokens": limit, "system": instructions,
             "messages": [{"role": "user", "content": prompt}]})
        if data.get("stop_reason") not in ("end_turn", "stop_sequence"):
            raise ProviderError("Anthropic returned an incomplete response")
        text = _parts(data.get("content", []), "text")
    elif provider == "ollama":
        data = await _request(client, provider, "/api/chat", key,
            {"model": model, "stream": False, "options": {"num_predict": limit},
             "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": prompt}]})
        if data.get("done") is not True or data.get("done_reason") == "length":
            raise ProviderError("Ollama returned an incomplete response")
        message = data.get("message")
        text = message.get("content", "") if isinstance(message, dict) else ""
    else:
        data = await _request(client, provider, "/v1/chat/completions", key,
            {"model": model, "max_tokens": limit,
             "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": prompt}]})
        choices = data.get("choices", [])
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict) or choices[0].get("finish_reason") != "stop":
            raise ProviderError("LiteLLM returned an incomplete response")
        message = choices[0].get("message")
        text = message.get("content", "") if isinstance(message, dict) else ""
    if not isinstance(text, str) or not text.strip() or len(text) > 30000:
        raise ProviderError("The model returned an empty or oversized answer")
    return text.strip()
