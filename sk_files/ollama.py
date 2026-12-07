# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal REST client for the local Ollama: list the models, pick the one SKAI Manager chose (or the
chat model with the most parameters), stream one chat answer (inactivity timeout instead of a total
one: a 1-CPU PC writes about 13 tokens per second)."""

from __future__ import annotations

import json
import threading

import requests

from . import skai_settings
from .config import SKAI_APP_ID

LIST_TIMEOUT = 5
INACTIVITY_TIMEOUT = 600  # seconds without a new token before giving up


class OllamaError(Exception):
    """kind: disabled | unreachable | no_model | model_missing | timeout | server | invalid | cancelled"""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail


def list_models(host: str) -> list[dict]:
    try:
        r = requests.get(f"{host}/api/tags", timeout=LIST_TIMEOUT)
        r.raise_for_status()
        return list(r.json().get("models") or [])
    except requests.exceptions.Timeout as e:
        raise OllamaError("unreachable", "Ollama did not answer in 5 seconds") from e
    except requests.exceptions.RequestException as e:
        raise OllamaError("unreachable", str(e)) from e
    except ValueError as e:
        raise OllamaError("invalid", "Ollama sent a list that is not JSON") from e


def pick_model(host: str) -> tuple[str, float]:
    """(name, parameters) of the model to use. The SKAI settings are read now, so a change made in
    SKAI Manager counts at once: AI off -> OllamaError("disabled"); otherwise the chat model chosen
    there if it is installed, else the chat model with the most parameters (embedding models never)."""
    settings = skai_settings.read_settings()
    if not skai_settings.app_config(SKAI_APP_ID, settings)["enabled"]:
        raise OllamaError("disabled", "AI is turned off in SKAI Manager")
    models = list_models(host)
    name = skai_settings.pick_chat_model(SKAI_APP_ID, models, settings)
    if not name:
        raise OllamaError("no_model", "Ollama has no chat model installed")
    entry = next(m for m in models if (m.get("name") or m.get("model")) == name)
    return name, skai_settings.parameter_count(entry)


def chat(host: str, model: str, messages: list[dict], *, num_ctx: int, num_predict: int,
         cancel: threading.Event | None = None, json_mode: bool = True) -> str:
    """One streamed answer, returned whole. Raises OllamaError."""
    body = {
        "model": model, "messages": messages, "stream": True,
        "options": {"temperature": 0.2, "num_ctx": num_ctx, "num_predict": num_predict},
    }
    if json_mode:
        body["format"] = "json"
    try:
        r = requests.post(f"{host}/api/chat", json=body, stream=True, timeout=(10, INACTIVITY_TIMEOUT))
    except requests.exceptions.Timeout as e:
        raise OllamaError("timeout", "Ollama did not answer") from e
    except requests.exceptions.RequestException as e:
        raise OllamaError("unreachable", str(e)) from e
    if cancel is not None:
        cancel.response = r  # lets abort() close the socket while we wait
    with r:
        if r.status_code == 404:
            raise OllamaError("model_missing", model)
        if r.status_code >= 400:
            try:
                detail = r.json().get("error", r.text)
            except ValueError:
                detail = r.text
            raise OllamaError("server", str(detail)[:400])
        parts: list[str] = []
        try:
            for line in r.iter_lines():
                if cancel is not None and cancel.is_set():
                    raise OllamaError("cancelled")
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except ValueError as e:
                    raise OllamaError("invalid", "a streamed line is not JSON") from e
                if chunk.get("error"):
                    raise OllamaError("server", str(chunk["error"])[:400])
                parts.append((chunk.get("message") or {}).get("content", ""))
                if chunk.get("done"):
                    break
        except requests.exceptions.Timeout as e:
            raise OllamaError("timeout", f"no new text for {INACTIVITY_TIMEOUT} s") from e
        except requests.exceptions.RequestException as e:
            if cancel is not None and cancel.is_set():
                raise OllamaError("cancelled") from e
            raise OllamaError("server", f"the answer was interrupted: {e}") from e
    text = "".join(parts).strip()
    if not text:
        raise OllamaError("invalid", "the model sent an empty answer")
    return text


def abort(cancel: threading.Event) -> None:
    """Stop a running chat(): set the flag and close its connection."""
    cancel.set()
    r = getattr(cancel, "response", None)
    if r is not None:
        try:
            r.close()
        except Exception:
            pass
