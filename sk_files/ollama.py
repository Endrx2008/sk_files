# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal REST client for the local Ollama: list the models, pick the one with the most
parameters, stream one chat answer (inactivity timeout instead of a total one: a 1-CPU PC
writes about 13 tokens per second)."""

from __future__ import annotations

import json
import re
import threading

import requests

LIST_TIMEOUT = 5
INACTIVITY_TIMEOUT = 600  # seconds without a new token before giving up

_PARAMETERS = re.compile(r"([\d.]+)\s*([KMBT]?)", re.IGNORECASE)
_SCALE = {"": 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}


class OllamaError(Exception):
    """kind: unreachable | no_model | model_missing | timeout | server | invalid | cancelled"""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail


def parameter_count(model: dict) -> float:
    """Parameters of one entry of /api/tags ("14.8B", "494.03M"); 0 when unknown."""
    text = str((model.get("details") or {}).get("parameter_size") or "").strip()
    m = _PARAMETERS.match(text)
    if not m:
        return 0.0
    try:
        return float(m.group(1)) * _SCALE[m.group(2).upper()]
    except ValueError:
        return 0.0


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


def _is_chat_model(m: dict) -> bool:
    fam = " ".join([str((m.get("details") or {}).get("family") or "")]
                   + [str(f) for f in (m.get("details") or {}).get("families") or []]).lower()
    return "bert" not in fam and "embed" not in str(m.get("name", "")).lower()


def pick_model(host: str, wanted: str = "") -> tuple[str, float]:
    """(name, parameters) of the model to use: the configured one if it is installed, otherwise
    the chat model with the most parameters (size on disk only breaks ties)."""
    models = [m for m in list_models(host) if _is_chat_model(m)]
    if not models:
        raise OllamaError("no_model", "Ollama has no chat model installed")
    for m in models:
        if wanted and m.get("name") in (wanted, f"{wanted}:latest"):
            return m["name"], parameter_count(m)
    best = max(models, key=lambda m: (parameter_count(m), m.get("size", 0) or 0))
    return best["name"], parameter_count(best)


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
