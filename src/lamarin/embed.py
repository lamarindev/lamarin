"""Semantic similarity between a posting and the profile.

Two backends: a hash embedding that runs offline and needs no package, and the
bound provider's /embeddings endpoint when the user asks for it. Vectors are cached
per job in SQLite. The result is one extra signal beside the readable rules, never a
replacement for them: rules still explain the score.
"""

from __future__ import annotations

import hashlib
import math
import re

from .config import Config, secret
from .models import Job

TOKEN = re.compile(r"[a-z0-9+#.]{2,}")
STOP = {
    "the", "and", "for", "with", "you", "are", "our", "your", "will", "have", "this",
    "that", "from", "yang", "dan", "untuk", "dengan", "kamu", "anda", "kami", "akan",
    "bisa", "dari", "pada", "atau", "juga", "dalam", "adalah", "sebagai", "tidak",
}  # fmt: skip


def tokens(text: str) -> list[str]:
    words = TOKEN.findall((text or "").lower())
    return [word for word in words if word not in STOP]


def hash_embed(text: str, dims: int = 256) -> list[float]:
    """Deterministic bag of tokens and bigrams. No model, no download, no drift."""
    vector = [0.0] * dims
    words = tokens(text)
    grams = words + [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]
    for gram in grams:
        digest = hashlib.sha1(gram.encode()).digest()
        index = int.from_bytes(digest[:4], "big") % dims
        sign = 1.0 if digest[4] % 2 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


def profile_text(cfg: Config) -> str:
    p = cfg.profile
    parts = [
        p.headline,
        " ".join(p.roles),
        " ".join(p.skills),
        " ".join(p.highlights),
        p.major,
        p.seniority,
    ]
    return " ".join(part for part in parts if part)


def job_text(job: Job) -> str:
    return " ".join(
        [job.title, job.company, job.industry, job.description[:3000], " ".join(job.skills)]
    )


def api_embed(text: str, cfg: Config, timeout: float = 20.0) -> list[float] | None:
    key = secret(cfg.llm.api_key_env)
    if not key:
        return None
    import httpx

    url = cfg.llm.base_url.rstrip("/") + "/embeddings"
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                url,
                headers={"Authorization": f"Bearer {key}"},
                json={"model": cfg.scoring.embed_model, "input": text[:6000]},
            )
            response.raise_for_status()
            data = response.json()
            return list(data["data"][0]["embedding"])
    except Exception:  # noqa: BLE001 - fall back to the local embedder
        return None


def semantic_score(job: Job, cfg: Config, store=None) -> tuple[int, str]:
    """0 to 100, or (0, '') when it cannot be computed."""
    if not cfg.scoring.semantic:
        return 0, ""
    text = job_text(job)
    mine = profile_text(cfg)
    if not tokens(text) or not tokens(mine):
        return 0, ""
    use_api = cfg.scoring.embed_provider == "api"
    model = cfg.scoring.embed_model if use_api else "hash-256"
    if use_api and store is not None:
        cached = store.get_embedding(job.id, model)
        if cached:
            job_vec = cached
        else:
            job_vec = api_embed(text, cfg)
            if job_vec:
                store.save_embedding(job.id, model, job_vec)
            else:
                model = "hash-256"
                job_vec = hash_embed(text)
    elif use_api:
        job_vec = api_embed(text, cfg) or hash_embed(text)
        if not job_vec:
            return 0, ""
    else:
        job_vec = hash_embed(text)
    if model.startswith("hash") or not use_api:
        mine_vec = hash_embed(mine)
    else:
        mine_vec = api_embed(mine, cfg) or hash_embed(mine)
    if len(job_vec) != len(mine_vec):
        mine_vec = hash_embed(mine)
        job_vec = hash_embed(text)
    similarity = max(0.0, cosine(job_vec, mine_vec))
    # hash similarity sits low for short postings; scale it into a usable band
    scaled = min(100, int(round((similarity**0.55) * 100)))
    return scaled, f"semantic match {scaled}/100 ({model})"
