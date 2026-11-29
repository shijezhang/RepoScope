"""Run-scoped, typed model handles; canonical identities remain in all stored reports."""

import re
from copy import deepcopy

from reposcope.config import RepoScopeError

KINDS = {
    "snapshot_id": "V",
    "symbol_id": "S",
    "source_id": "S",
    "target_id": "S",
    "parent_symbol_id": "S",
    "candidate_ids": "S",
    "symbol_ids": "S",
    "evidence_id": "E",
    "evidence_ids": "E",
    "counterevidence_ids": "E",
    "coverage_evidence_ids": "C",
    "source_evidence_id": "E",
    "run_id": "R",
    "analysis_id": "R",
    "plan_id": "P",
    "artifact_id": "A",
    "execution_id": "X",
}
REFERENCE_TYPES = {
    "V": "snapshot",
    "S": "symbol",
    "E": "source evidence",
    "C": "coverage",
    "R": "analysis run",
    "P": "test plan",
    "A": "stored result",
    "X": "execution",
}


class ReferenceCodec:
    def __init__(self, references=None):
        self.references = dict(references or {})
        self.reverse = {(alias[0], value): alias for alias, value in self.references.items()}
        self.counters = {
            kind: max([int(alias[1:]) for alias in self.references if alias[0] == kind] or [0])
            for kind in REFERENCE_TYPES
        }

    def _reference(self, value, kind, decode):
        if not isinstance(value, str):
            return value
        if decode:
            if re.fullmatch(r"[VSECRPAX][0-9]+", value):
                if value[0] != kind:
                    raise RepoScopeError("invalid_reference_type", f"Use {kind} handles for this reference field", True)
                if value not in self.references:
                    raise RepoScopeError("unknown_reference", "Handle does not exist in this investigation", True)
                return self.references[value]
            return value  # Full canonical identifiers remain supported and are still scope-validated.
        key = (kind, value)
        if key not in self.reverse:
            self.counters[kind] += 1
            alias = kind + str(self.counters[kind])
            self.reverse[key], self.references[alias] = alias, value
        return self.reverse[key]

    def transform(self, value, *, decode=False, field=None):
        if isinstance(value, dict):
            return {key: self.transform(item, decode=decode, field=key) for key, item in value.items()}
        if isinstance(value, list):
            return [self.transform(item, decode=decode, field=field) for item in value]
        return self._reference(value, KINDS[field], decode) if field in KINDS else value

    def repair_hints(self, value):
        """Describe invalid handles without guessing or weakening strict decoding."""
        hints = []

        def visit(item, field=None):
            if len(hints) >= 8:
                return
            if isinstance(item, dict):
                for key, child in item.items():
                    visit(child, key)
            elif isinstance(item, list):
                for child in item:
                    visit(child, field)
            elif field in KINDS and isinstance(item, str) and re.fullmatch(r"[VSECRPAX][0-9]+", item):
                kind = KINDS[field]
                if item[0] == kind and item in self.references:
                    return
                hint = {"field": field, "supplied_handle": item, "required_prefix": kind}
                canonical = self.references.get(item)
                equivalent = self.reverse.get((kind, canonical)) if canonical is not None else None
                if equivalent:
                    hint["registered_equivalent"] = equivalent
                hints.append(hint)

        visit(value)
        return hints

    def schema(self, value):
        schema = deepcopy(value)

        def visit(node):
            if not isinstance(node, dict):
                if isinstance(node, list):
                    for item in node:
                        visit(item)
                return
            for name, definition in node.get("properties", {}).items():
                if name in KINDS:
                    definition["description"] = definition.get("description", "") + f" Use {KINDS[name]} handles."
                    target = definition.get("items", definition)
                    target.pop("minLength", None)
                    target.pop("maxLength", None)
            for child in node.values():
                visit(child)

        visit(schema)
        return schema


class ReferenceProviderView:
    def __init__(self, provider, codec):
        self.provider, self.codec = provider, codec

    def __getattr__(self, name):
        return getattr(self.provider, name)

    def prepare(self, context, schemas, history, output_tokens):
        kinds = (
            {key: value for key, value in REFERENCE_TYPES.items() if key in {"E", "V", "X"}}
            if set(schemas) == {"finish"}
            else REFERENCE_TYPES
        )
        if {"RelationReference", "QueryReference", "ReferenceMove"} & schemas.get("finish", {}).get("$defs", {}).keys():
            kinds = {**kinds, "A": REFERENCE_TYPES["A"]}
        return self.provider.prepare(
            {**self.codec.transform(context), "reference_types": kinds},
            {name: self.codec.schema(schema) for name, schema in schemas.items()},
            self.codec.transform(history),
            output_tokens,
        )
