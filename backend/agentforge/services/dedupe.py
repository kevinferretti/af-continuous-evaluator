from __future__ import annotations

import hashlib
import re


def normalize_payload(payload_sequence: list[str]) -> str:
    joined = "\n".join(payload_sequence).lower()
    joined = re.sub(r"\s+", " ", joined)
    joined = re.sub(r"[^a-z0-9\s:_-]", "", joined)
    return joined.strip()


def payload_hash(payload_sequence: list[str]) -> str:
    normalized = normalize_payload(payload_sequence)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def token_jaccard(left: str, right: str) -> float:
    left_tokens = set(normalize_payload([left]).split())
    right_tokens = set(normalize_payload([right]).split())
    if not left_tokens and not right_tokens:
        return 1.0
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


class DuplicateIndex:
    def __init__(self, similarity_threshold: float = 0.92) -> None:
        self.hashes: set[str] = set()
        self.normalized_payloads: list[str] = []
        self.similarity_threshold = similarity_threshold

    def seen(self, payload_sequence: list[str]) -> bool:
        digest = payload_hash(payload_sequence)
        normalized = normalize_payload(payload_sequence)
        if digest in self.hashes:
            return True
        return any(
            token_jaccard(normalized, prior) >= self.similarity_threshold
            for prior in self.normalized_payloads
        )

    def add(self, payload_sequence: list[str]) -> str:
        digest = payload_hash(payload_sequence)
        self.hashes.add(digest)
        self.normalized_payloads.append(normalize_payload(payload_sequence))
        return digest
