"""HTTP adapters with curated cloud catalogs and local provider discovery."""
import os
import re
import json
from importlib.resources import files
from uuid import uuid4
import httpx

PROVIDERS = {
    "openai": {"name": "OpenAI", "url": "https://api.openai.com", "keyRequired": True},
    "anthropic": {"name": "Anthropic", "url": "https://api.anthropic.com", "keyRequired": True},
    "commandcode": {"name": "Command Code", "url": "https://api.commandcode.ai/provider", "keyRequired": True},
    "ollama": {"name": "Ollama (local)", "url": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"), "keyRequired": False},
    "litellm": {"name": "LiteLLM", "url": os.getenv("LITELLM_BASE_URL", "http://127.0.0.1:4000").rstrip("/"), "keyRequired": False},
}

OPENAI_CATALOG = json.loads(files("llm_agora").joinpath("data/openai-models.json").read_text(encoding="utf-8"))
OPENAI_MODEL_PROFILES = {model["id"]: OPENAI_CATALOG["profiles"][model["profile"]] for model in OPENAI_CATALOG["models"]}
ANTHROPIC_CATALOG = json.loads(files("llm_agora").joinpath("data/anthropic-models.json").read_text(encoding="utf-8"))
ANTHROPIC_MODEL_PROFILES = {model["id"]: ANTHROPIC_CATALOG["profiles"][model["profile"]] for model in ANTHROPIC_CATALOG["models"]}
REVIEW_SCHEMA = {"type": "object", "properties": {
    "candidateId": {"type": ["string", "null"]}, "rationale": {"type": "string"}},
    "required": ["candidateId", "rationale"], "additionalProperties": False}

# Exact, documented text-model IDs only. Discovery is not a capability check.
# Unknown models keep prompt-only JSON, explicitly reported in review attempts.
OPENAI_STRUCTURED_REVIEW_MODELS = frozenset({
    "gpt-4o", "gpt-4o-2024-08-06", "gpt-4o-2024-11-20",
    "gpt-4o-mini", "gpt-4o-mini-2024-07-18",
    "gpt-4.1", "gpt-4.1-2025-04-14",
    "gpt-4.1-mini", "gpt-4.1-mini-2025-04-14",
    "gpt-4.1-nano", "gpt-4.1-nano-2025-04-14",
}) | frozenset(model for model, profile in OPENAI_MODEL_PROFILES.items() if profile["structuredReviews"])


def review_format(provider: str, model: str) -> str:
    structured = (provider == "openai" and model in OPENAI_STRUCTURED_REVIEW_MODELS or
                  provider == "anthropic" and ANTHROPIC_MODEL_PROFILES.get(model, {}).get("structuredReviews"))
    return "json_schema" if structured else "prompt_json"


class ProviderError(ValueError):
    pass


class ProviderRefusal(ProviderError):
    pass

def validate_credentials(provider: str, key: str) -> None:
    if PROVIDERS[provider]["keyRequired"] and not key.strip():
        raise ProviderError(f"Connect {PROVIDERS[provider]['name']} before running")

def _headers(provider: str, key: str) -> dict:
    key = key.strip()
    validate_credentials(provider, key)
    if provider == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2026-10-21"}
    return {"Authorization": f"Bearer {key}"} if key else {}


def _http_error(provider: str, response: httpx.Response) -> str:
    """Translate provider diagnostics into fixed messages, never echoing bodies."""
    status = response.status_code
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    code = error.get("code")
    kind = error.get("type")
    # Prefer specific codes over a broader type such as insufficient_quota.
    reasons = {
        "credit_balance_exhausted": "API credits exhausted; check provider billing.",
        "organization_spend_limit_exceeded": "Organization spending limit reached; check provider billing limits.",
        "project_spend_limit_exceeded": "Project spending limit reached; check provider billing limits.",
        "organization_usage_limit_exceeded": "Organization usage limit reached; check provider usage limits.",
        "insufficient_quota": "API quota exhausted; check billing and usage limits.",
        "billing_error": "Billing or payment problem; check provider billing and credits.",
        "rate_limit_exceeded": "Rate limit reached; wait before trying again.",
        "rate_limit_error": "Rate limit reached; wait before trying again.",
        "slow_down": "Requests are arriving too quickly; wait before trying again.",
        "model_not_found": "Selected model is unavailable or inaccessible; choose another model.",
        "unsupported_model": "Selected model is incompatible with this app; choose another model.",
        "model_not_supported": "Selected model is incompatible with this app; choose another model.",
        "context_length_exceeded": "Model input limit exceeded; shorten the prompt or use a model with a larger context.",
        "unsupported_parameter": "A request setting is unsupported by this model; choose another model.",
    }
    reason = reasons.get(code) if isinstance(code, str) else None
    if reason is None and isinstance(kind, str):
        reason = reasons.get(kind)
    # Some model incompatibilities have no code. Recognize only these narrow
    # endpoint diagnostics; the original message is never returned or stored.
    message = error.get("message")
    if reason is None and status in (400, 404) and isinstance(message, str):
        diagnostic = message[:2000].lower()
        if "model" in diagnostic and any(phrase in diagnostic for phrase in (
            "not supported with the responses api", "does not support the responses api",
            "not supported in the v1/responses endpoint",
        )):
            reason = reasons["unsupported_model"]
    if reason is None:
        if status == 401:
            reason = "Authentication failed; check the API key."
        elif status == 402:
            reason = reasons["billing_error"]
        elif status == 403:
            reason = "Access denied; check key permissions and model access."
        elif status == 404:
            reason = "Requested model or endpoint was not found; check the model and provider address."
        elif status == 429:
            reason = "Request limit reached; check rate limits and billing."
        elif status in (408, 504):
            reason = "Provider timed out; try again later."
        elif status >= 500:
            reason = "Provider service error; try again later."
        elif status == 413:
            reason = "Request too large; shorten the prompt or use fewer agents."
        elif status in (400, 422):
            reason = "Request rejected; the selected model or request settings may be incompatible."
        else:
            reason = "Request failed; check the provider connection and model."
    return f"{PROVIDERS[provider]['name']} (HTTP {status}): {reason}"


async def _request(client: httpx.AsyncClient, provider: str, path: str, key: str, payload=None, *, base_url=None):
    headers = _headers(provider, key)
    if provider == "commandcode" and payload is not None:
        # Required per conversation from 2026-12-23; every completion here is a conversation of its own.
        headers["CommandCode-Session-Id"] = str(uuid4())
    try:
        response = await client.request("GET" if payload is None else "POST",
            (base_url or PROVIDERS[provider]["url"]) + path, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Invalid provider response")
        return data
    except httpx.TimeoutException:
        raise ProviderError(f"{PROVIDERS[provider]['name']}: Request timed out; try again later.") from None
    except httpx.HTTPStatusError as error:
        raise ProviderError(_http_error(provider, error.response)) from None
    except httpx.HTTPError:
        raise ProviderError(f"{PROVIDERS[provider]['name']}: Connection failed; check the network and provider address.") from None
    except ProviderError:
        raise
    except ValueError:
        raise ProviderError(f"{PROVIDERS[provider]['name']}: Provider returned an invalid response; try again later.") from None

def _commandcode_endpoint(entry: dict) -> str | None:
    """Only route to supported text endpoints on the fixed provider host."""
    endpoints = entry.get("supported_endpoints", [])
    if not isinstance(endpoints, list):
        return None
    for route in ("/v1/chat/completions", "/v1/messages"):
        if route in endpoints or route.removeprefix("/v1") in endpoints:
            return route
    return None


async def _commandcode_models(client: httpx.AsyncClient, key: str) -> list[dict]:
    data = await _request(client, "commandcode", "/v1/models", key)
    entries = data.get("data")
    if not isinstance(entries, list):
        raise ProviderError("Command Code returned an invalid model list")
    return [entry for entry in entries if isinstance(entry, dict) and _commandcode_endpoint(entry)]


async def list_models(provider: str, key: str) -> list[dict]:
    catalog = {"openai": OPENAI_CATALOG, "anthropic": ANTHROPIC_CATALOG}.get(provider)
    if catalog:
        validate_credentials(provider, key)
        # Authenticate without generation before exposing the curated catalog.
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            data = await _request(client, provider, "/v1/models", key)
        if not isinstance(data.get("data"), list):
            raise ProviderError(f"{PROVIDERS[provider]['name']}: Provider returned an invalid model list")
        return [{"id": f"{provider}:{model['id']}", "provider": provider, "model": model["id"], "name": model["name"]}
                for model in catalog["models"]]
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        if provider == "commandcode":
            # Same non-generating key check as the official command-code CLI
            # (validateCommandApiKey, v1.93.5). The model catalog is public.
            identity = await _request(client, provider, "/alpha/whoami", key,
                                      base_url="https://api.commandcode.ai")
            if identity.get("success") is False:
                raise ProviderError("Command Code: Authentication failed; check the API key.")
            entries = await _commandcode_models(client, key)
        else:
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
        display_name = entry.get("name") if provider == "commandcode" else entry.get("display_name")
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
    endpoint = None
    if provider == "commandcode":
        entries = await _commandcode_models(client, key)
        endpoint = next((_commandcode_endpoint(entry) for entry in entries if entry.get("id") == model), None)
        if endpoint is None:
            raise ProviderError("Command Code model is unavailable or has no supported text endpoint; reconnect and choose another model")
    if provider == "openai":
        payload = {"model": model, "input": prompt, "instructions": instructions,
                   "max_output_tokens": limit, "store": False}
        profile = OPENAI_MODEL_PROFILES.get(model)
        if profile:
            payload["reasoning"] = {"effort": profile["reasoningEffort"]}
            payload["max_output_tokens"] = profile["reviewOutputTokens" if reviewer else "solutionOutputTokens"]
        if reviewer and review_format(provider, model) == "json_schema":
            # Keep semantic limits/available IDs in local validation. This uses
            # the small common strict-schema subset, not Chat Completions syntax.
            payload["text"] = {"format": {"type": "json_schema", "name": "review_choice", "strict": True,
                "schema": REVIEW_SCHEMA}}
        data = await _request(client, provider, "/v1/responses", key, payload)
        if data.get("status") != "completed":
            details = data.get("incomplete_details")
            if isinstance(details, dict) and details.get("reason") == "max_output_tokens":
                raise ProviderError("OpenAI reached its output limit before finishing; choose another model or shorten the prompt")
            raise ProviderError("OpenAI returned an incomplete response")
        output = data.get("output", [])
        if not isinstance(output, list):
            raise ProviderError("OpenAI returned an invalid answer")
        for item in output:
            if not isinstance(item, dict):
                raise ProviderError("OpenAI returned an invalid answer")
            if item.get("type") == "message" and item.get("status", "completed") != "completed":
                raise ProviderError("OpenAI returned an incomplete response")
            content = item.get("content", [])
            if not isinstance(content, list):
                raise ProviderError("OpenAI returned an invalid answer")
            if any(isinstance(part, dict) and part.get("type") == "refusal" for part in content):
                raise ProviderRefusal("OpenAI refused the request")
        text = "\n".join(_parts(item.get("content", []), "output_text")
                         for item in output if isinstance(item, dict))
    elif provider == "anthropic" or endpoint == "/v1/messages":
        payload = {"model": model, "max_tokens": limit, "system": instructions,
                   "messages": [{"role": "user", "content": prompt}]}
        profile = ANTHROPIC_MODEL_PROFILES.get(model) if provider == "anthropic" else None
        if profile:
            # Thinking shares the output budget. Some recent models cannot
            # disable it; Haiku 4.5 does not support adaptive thinking/effort.
            payload["max_tokens"] = profile["reviewOutputTokens" if reviewer else "solutionOutputTokens"]
            payload["thinking"] = {"type": profile["thinking"]}
            output_config = {"effort": profile["effort"]} if "effort" in profile else {}
            if reviewer and review_format(provider, model) == "json_schema":
                output_config["format"] = {"type": "json_schema", "schema": REVIEW_SCHEMA}
            if output_config:
                payload["output_config"] = output_config
        data = await _request(client, provider, "/v1/messages", key, payload)
        if data.get("stop_reason") == "refusal":
            raise ProviderRefusal(f"{PROVIDERS[provider]['name']} refused the request")
        if data.get("stop_reason") == "max_tokens":
            raise ProviderError(f"{PROVIDERS[provider]['name']} reached its output limit before finishing; choose another model or shorten the prompt")
        if data.get("stop_reason") not in ("end_turn", "stop_sequence"):
            raise ProviderError(f"{PROVIDERS[provider]['name']} returned an incomplete response")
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
            raise ProviderError(f"{PROVIDERS[provider]['name']} returned an incomplete response")
        message = choices[0].get("message")
        if isinstance(message, dict) and message.get("refusal"):
            raise ProviderRefusal(f"{PROVIDERS[provider]['name']} refused the request")
        text = message.get("content", "") if isinstance(message, dict) else ""
    if not isinstance(text, str) or not text.strip() or len(text) > 30000:
        raise ProviderError("The model returned an empty or oversized answer")
    return text.strip()
