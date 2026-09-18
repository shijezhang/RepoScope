"""Optional pinned local tokenizer; unknown models retain the UTF-8 admission bound."""

import hashlib
import json
import os
from pathlib import Path

from reposcope.config import RepoScopeError
from reposcope.llm.messages import compact_json


class TokenBudget:
    def __init__(self, model):
        self.tokenizer = None
        self.binding = {"mode": "utf8-conservative-upper-bound"}
        source = os.getenv("REPOSCOPE_LLM_TOKENIZER_CONFIG")
        if not source:
            return
        try:
            config_path = Path(source).expanduser()
            config = json.loads(config_path.read_text())
            if config["model"] != model or not config.get("revision"):
                raise ValueError("Tokenizer manifest must bind the exact served model and revision")
            path = (config_path.parent / config["tokenizer_file"]).resolve()
            with path.open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != config["sha256"]:
                raise ValueError("Tokenizer bytes differ from the pinned manifest")
            from tokenizers import Tokenizer

            self.tokenizer = Tokenizer.from_file(str(path))
            self.binding = {
                "mode": "pinned-text-tokenizer-with-protocol-reserve",
                "model": model,
                "revision": config["revision"],
                "sha256": actual,
                "scope": "Exact local text tokenization; provider framing/native schema serialization remains reserved",
            }
        except (OSError, KeyError, ValueError, ImportError) as exc:
            raise RepoScopeError(
                "tokenizer_configuration_error", "Cannot use the pinned local tokenizer manifest"
            ) from exc

    def bound(self, wire):
        from reposcope.llm.investigation import conservative_tokens

        if self.tokenizer is None:
            return conservative_tokens(wire)
        count = sum(
            len(self.tokenizer.encode(message.get("content") or "", add_special_tokens=False).ids)
            for message in wire["messages"]
        )
        # Native tool schemas are serialized by the provider, so keep their byte bound.
        count += len(compact_json(wire.get("tools", [])).encode())
        count += sum(
            len(compact_json(message["tool_calls"]).encode())
            for message in wire["messages"]
            if message.get("tool_calls")
        )
        return count + wire["max_tokens"] + 512 + 32 * len(wire["messages"])
