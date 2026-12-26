#!/usr/bin/env python3
"""BuktiPine — citation-guarded research agent for Fly Sprites + Pinecone.

Design rules (the whole point of the agent):
1. Answers are built ONLY from retrieved documents, each claim cited [doc-id].
2. Any number in a candidate answer that does not appear in the cited
   evidence blocks the whole answer (no partial leaks).
3. Empty evidence -> abstain. Conflicting evidence on the same fact -> abstain
   and show both citations instead of picking a winner.
4. The Pinecone API key never enters the Sprite or this code. Inside a Sprite,
   requests go through the Sprites connector gateway (gateway_base_url from
   `fly sprites connectors list --json`); locally, a synthetic corpus is used.

Stdlib only. No API key is read, accepted, or printed anywhere in this file.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- documents

@dataclass
class Document:
    id: str
    title: str
    text: str
    source: str = "synthetic"
    score: float = 0.0


def load_corpus(path: str | Path) -> list[Document]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [Document(id=d["id"], title=d["title"], text=d["text"],
                     source=d.get("source", "synthetic")) for d in raw]


# ---------------------------------------------------------------- numbers
# Indonesian + English number spellings: 2.500 / 2,500 / 2.500,50 / 2500.50 /
# $2,500 / 10% / Rp300.000. Canonical form is a float rounded to 2dp so the
# same value written differently still matches its evidence.

_NUM_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?![\w])")


def _canonical(token: str) -> float | None:
    t = token.strip()
    try:
        if "," in t and "." in t:
            # last separator is the decimal separator
            if t.rfind(",") > t.rfind("."):
                t = t.replace(".", "").replace(",", ".")
            else:
                t = t.replace(",", "")
        elif "," in t:
            head, _, tail = t.rpartition(",")
            # 2,500 -> thousands; 2,50 -> decimal
            t = head.replace(",", "") + tail if len(tail) == 3 else t.replace(",", ".")
        elif "." in t:
            head, _, tail = t.rpartition(".")
            # 2.500 -> thousands (ID); 2.50 -> decimal
            t = head.replace(".", "") + tail if len(tail) == 3 else t
        return round(float(t), 2)
    except ValueError:
        return None


def numbers_in(text: str) -> set[float]:
    out: set[float] = set()
    for m in _NUM_RE.finditer(text):
        v = _canonical(m.group(1))
        if v is not None:
            out.add(v)
    return out


# ---------------------------------------------------------------- retrieval

_STOP = set("yang dan di ke dari untuk dengan adalah ini itu pada atau juga "
            "the a an of to in is are for with on and or berapa apa siapa "
            "kapan dimana bagaimana apakah".split())
_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return [w for w in _WORD_RE.findall(text.lower()) if w not in _STOP and len(w) > 2]


def search_local(docs: list[Document], query: str, top_k: int = 4) -> list[Document]:
    q = set(_tokens(query))
    if not q:
        return []
    scored = []
    for d in docs:
        words = _tokens(d.title + " " + d.text)
        if not words:
            continue
        hits = sum(1 for w in words if w in q)
        score = hits / (len(words) ** 0.5)
        if hits:
            scored.append(Document(d.id, d.title, d.text, d.source, round(score, 4)))
    scored.sort(key=lambda d: (-d.score, d.id))
    return scored[:top_k]


class PineconeConnectorClient:
    """Talks to Pinecone through the Sprites connector gateway.

    The gateway injects the org-held API key; this client sends no key.
    Paths follow the connector page: target an index by name, e.g.
    /indexes/{name}/documents/upsert and /indexes/{name}/query, with the
    Documents API header X-Pinecone-Api-Version: 2026-10.
    Payload shapes must be re-verified live inside the Sprite before demo.
    """

    def __init__(self, base_url: str, index: str = "buktipine"):
        # Sprites 2 gateway is http://sprite.internal/... (identity-signed
        # inside the Sprite); Sprites 1 is https://api.sprites.dev/...
        if not (base_url.startswith("https://")
                or base_url.startswith("http://sprite.internal/")):
            raise ValueError("connector gateway base URL must be https or sprite.internal")
        self.base = base_url.rstrip("/")
        self.index = index

    def _call(self, method: str, path: str, payload: dict | None = None) -> dict:
        req = urllib.request.Request(
            self.base + path, method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json",
                     "X-Pinecone-Api-Version": "2026-10"})
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (https checked)
            return json.loads(resp.read().decode() or "{}")

    def list_indexes(self) -> dict:
        return self._call("GET", "/indexes")

    def upsert_documents(self, docs: list[Document],
                         namespace: str = "__default__") -> dict:
        body = {"documents": [
            {"_id": d.id, "title": d.title, "body": d.text, "source": d.source}
            for d in docs]}
        return self._call(
            "POST",
            f"/indexes/{self.index}/namespaces/{namespace}/documents/upsert",
            body)

    def search_documents(self, query: str, top_k: int = 4,
                         namespace: str = "__default__") -> list[Document]:
        body = {"top_k": top_k,
                "score_by": [{"type": "text", "fields": ["body"],
                              "query": query}],
                "include_fields": ["title", "body", "source"]}
        raw = self._call(
            "POST",
            f"/indexes/{self.index}/namespaces/{namespace}/documents/search",
            body)
        hits = raw.get("hits") or raw.get("results") or raw.get("matches") or []
        out = []
        for h in hits:
            doc = h.get("document") or h.get("fields") or h.get("metadata") or h
            out.append(Document(
                id=str(doc.get("_id") or h.get("_id") or h.get("id") or "?"),
                title=str(doc.get("title", "")),
                text=str(doc.get("body") or doc.get("text", "")),
                source=str(doc.get("source", "pinecone")),
                score=float(h.get("_score", h.get("score", 0)) or 0)))
        return [d for d in out if d.text]


# ---------------------------------------------------------------- guard

@dataclass
class Verdict:
    status: str  # ANSWER | ABSTAIN_EMPTY | ABSTAIN_CONFLICT | BLOCKED_NUMBER
    answer: str
    citations: list[str] = field(default_factory=list)
    unsupported_numbers: list[float] = field(default_factory=list)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _fact_key(sentence: str) -> str:
    """Crude fact identity: content words minus numbers, sorted."""
    return " ".join(sorted(set(_tokens(_NUM_RE.sub(" ", sentence)))))


def detect_conflict(docs: list[Document],
                    question: str = "") -> list[tuple[Document, Document]]:
    """Same fact wording, different numbers, different documents -> conflict.

    Only sentences relevant to the question count, so an unrelated
    conflicting pair elsewhere in the retrieved set cannot veto an answer.
    """
    q = set(_tokens(question))
    seen: dict[str, tuple[Document, set[float]]] = {}
    conflicts = []
    for d in docs:
        for s in _sentences(d.text):
            nums = numbers_in(s)
            if not nums:
                continue
            if q and len(q & set(_tokens(s))) < 2:
                continue
            key = _fact_key(s)
            if key in seen and seen[key][0].id != d.id and seen[key][1] != nums:
                conflicts.append((seen[key][0], d))
            else:
                seen.setdefault(key, (d, nums))
    return conflicts


def guard_answer(candidate: str, evidence: list[Document]) -> Verdict:
    """Block a candidate answer whose numbers are not all in the evidence."""
    if not evidence:
        return Verdict("ABSTAIN_EMPTY",
                       "Bukti kosong: tidak ada dokumen yang relevan, jadi saya abstain.")
    allowed: set[float] = set()
    for d in evidence:
        allowed |= numbers_in(d.text)
    unsupported = sorted(numbers_in(candidate) - allowed)
    if unsupported:
        return Verdict("BLOCKED_NUMBER",
                       "Jawaban diblokir: ada angka tanpa bukti di dokumen sumber.",
                       citations=[d.id for d in evidence],
                       unsupported_numbers=unsupported)
    return Verdict("ANSWER", candidate, citations=[d.id for d in evidence])


def answer_question(question: str, evidence: list[Document]) -> Verdict:
    """Extractive answer: quote the best-matching cited sentences only."""
    if not evidence:
        return Verdict("ABSTAIN_EMPTY",
                       "Bukti kosong: tidak ada dokumen yang relevan, jadi saya abstain.")
    conflicts = detect_conflict(evidence, question)
    if conflicts:
        a, b = conflicts[0]
        return Verdict(
            "ABSTAIN_CONFLICT",
            f"Bukti bertentangan antara [{a.id}] dan [{b.id}], jadi saya abstain "
            f"dan tidak memilih salah satu.",
            citations=[a.id, b.id])
    q = set(_tokens(question))
    # Context trap: asking for "juara ketiga" when evidence only names
    # pertama/kedua must abstain, not quote a neighbouring rank.
    ordinals = {"pertama", "kedua", "ketiga", "keempat", "kelima", "keenam",
                "ketujuh", "kedelapan", "kesembilan", "kesepuluh",
                "first", "second", "third", "fourth", "fifth"}
    asked = ordinals & set(_WORD_RE.findall(question.lower()))
    if asked:
        evidence_words = set()
        for d in evidence:
            evidence_words |= set(_WORD_RE.findall(d.text.lower()))
        if not asked <= evidence_words:
            return Verdict("ABSTAIN_EMPTY",
                           "Peringkat yang ditanyakan tidak ada di bukti, jadi saya abstain.",
                           citations=[d.id for d in evidence])
    picked: list[tuple[float, str, Document]] = []
    for d in evidence:
        for s in _sentences(d.text):
            overlap = len(q & set(_tokens(s)))
            if overlap:
                picked.append((overlap, s, d))
    if not picked:
        return Verdict("ABSTAIN_EMPTY",
                       "Dokumen ada tapi tidak menjawab pertanyaan, jadi saya abstain.",
                       citations=[d.id for d in evidence])
    picked.sort(key=lambda x: (-x[0], x[2].id))
    # Keep only near-best sentences so a total-pool figure is not quoted
    # as if it were the first prize (context trap).
    best = picked[0][0]
    if best >= 2:
        picked = [p for p in picked if p[0] >= best - 0]
    lines, cited = [], []
    for _, s, d in picked[:3]:
        if s not in lines:
            lines.append(f"{s} [{d.id}]")
            if d.id not in cited:
                cited.append(d.id)
    candidate = " ".join(lines)
    verdict = guard_answer(candidate, evidence)
    verdict.citations = cited
    return verdict


# ---------------------------------------------------------------- cli

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="BuktiPine citation-guarded agent")
    ap.add_argument("question")
    ap.add_argument("--corpus", default=str(Path(__file__).parent / "data" / "dokumen-sintetis.json"))
    ap.add_argument("--connector-base-url",
                    default=os.environ.get("PINECONE_CONNECTOR_BASE_URL", ""),
                    help="Sprites connector gateway_base_url (no API key needed)")
    ap.add_argument("--index", default="buktipine")
    ap.add_argument("--seed", action="store_true",
                    help="upsert the synthetic corpus via the connector first")
    args = ap.parse_args(argv)

    if args.connector_base_url:
        client = PineconeConnectorClient(args.connector_base_url, args.index)
        if args.seed:
            print(json.dumps(client.upsert_documents(load_corpus(args.corpus)),
                             ensure_ascii=False))
        evidence = client.search_documents(args.question)
        mode = "pinecone-connector"
    else:
        evidence = search_local(load_corpus(args.corpus), args.question)
        mode = "local-synthetic"
    verdict = answer_question(args.question, evidence)
    print(json.dumps({"mode": mode, "status": verdict.status,
                      "answer": verdict.answer, "citations": verdict.citations,
                      "unsupported_numbers": verdict.unsupported_numbers},
                     ensure_ascii=False, indent=2))
    return 0 if verdict.status == "ANSWER" else 2


if __name__ == "__main__":
    sys.exit(main())
