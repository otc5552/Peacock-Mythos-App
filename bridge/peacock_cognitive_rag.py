# -*- coding: utf-8 -*-
"""Peacock Cognitive Runtime — PHASE 5+6: hybrid RAG + context assembly
+ repo intelligence + defensive security review.

Stdlib only. No network, no extra embedding model, no file deletion.
Designed for the existing bridge constraints: real model context window
16384 tokens, bridge context budget 18000 chars. Every retrieved item
carries its source id so injected context stays auditable.

Components:
  HybridRetriever   deterministic hybrid search over {id,source,title,tags,text}
                    BM25 + TF-IDF cosine + char-ngram(3-5) + exact title/tag,
                    limited Arabic/English synonym expansion, RRF fusion,
                    term-coverage rerank, light MMR diversity, dedupe,
                    conflict/staleness flags.
  ContextAssembler  section-budgeted context pack, never exceeds budget,
                    UNTRUSTED wrapping for RAG/memory/tool content.
  RepoIntelligence  light deterministic local-repo index (AST for Python,
                    regex symbols elsewhere), local import relations,
                    test-file mapping, discovered test commands,
                    incremental mtime/hash updates, read-only git diff summary.
  SecurityReview    defensive OWASP/CWE pattern scan; secret values are
                    never returned, only their type.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date

__all__ = [
    "HybridRetriever", "ContextAssembler", "RepoIntelligence",
    "SecurityReview", "normalize_text", "tokenize", "redact_secrets",
]

# --------------------------------------------------------------------------
# Arabic/English normalization + tokenization
# --------------------------------------------------------------------------

_DIACRITICS = re.compile(r"[\u064b-\u0652\u0670\u0640]")  # harakat + tatweel
_CHAR_MAP = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي",
    "ی": "ي", "ک": "ك", "ە": "ه",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
    "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
})
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u0621-\u064a\u066e-\u06d3]+")


def normalize_text(text: str) -> str:
    """Lowercase + Arabic letter/diacritic normalization (search form)."""
    if not text:
        return ""
    text = _DIACRITICS.sub("", str(text))
    return text.translate(_CHAR_MAP).lower()


def _stem(token: str) -> str:
    """Light Arabic stemming: strip ال and وال/بال/فال/كال prefixes
    (الحجز/والحجز -> حجز) so query/doc forms match. Applied identically
    on both sides."""
    if len(token) > 5 and token[:3] in ("وال", "بال", "فال", "كال"):
        return token[3:]
    if len(token) > 4 and token.startswith("ال"):
        return token[2:]
    return token


def tokenize(text: str) -> list:
    return [_stem(t) for t in _TOKEN_RE.findall(normalize_text(text))]


_STOPWORDS = frozenset(_stem(normalize_text(w)) for w in (
    "في من إلى على عن أن إن ما لا لم لن هو هي كان يكون هذا هذه ذلك التي الذي "
    "مع بعد قبل عند لدى بين غير كل أيضا قد لقد يتم تم ازاي ايه النهارده عايز "
    "عاوز لو بس كده كدا يعني هل ممكن أريد ابغى أنا انت احنا "
    "the a an and or of to in for on with is are be this that it as at by "
    "from how what when where why do does can i you we my me please"
).split())


def _content_terms(text: str) -> list:
    return [t for t in tokenize(text) if t not in _STOPWORDS and len(t) >= 2]


# Limited, hand-checked Arabic/English synonym groups (normalized forms).
_SYNONYM_GROUPS = [
    ["حجز", "booking", "reservation", "reserve"],
    ["دفع", "payment", "payments", "charge", "billing", "فاتوره"],
    ["اختبار", "اختبارات", "test", "tests", "testing", "unittest", "pytest"],
    ["امان", "security", "auth", "authentication", "مصادقه"],
    ["صلاحيات", "permissions", "permission", "rbac", "authorization", "تفويض"],
    ["ذاكره", "memory", "remember"],
    ["بيانات", "database", "db", "sql"],
    ["فهرس", "فهارس", "index", "indexes", "indices"],
    ["ترحيل", "migrations", "migration"],
    ["مستخدم", "user", "users", "عميل", "customer"],
    ["جلسه", "جلسات", "session", "sessions"],
    ["دخول", "login", "signin"],
    ["ملف", "file", "files", "مستند", "document"],
    ["وورد", "word", "docx"],
    ["اداه", "ادوات", "tool", "tools"],
    ["بوت", "bot", "chatbot"],
    ["واتساب", "whatsapp"],
    ["سرعه", "اداء", "performance", "speed", "latency"],
    ["خطا", "اخطاء", "error", "errors", "bug"],
    ["نشر", "deploy", "deployment"],
    ["احتياطي", "backup"],
    ["تزامن", "concurrency", "concurrent", "قفل", "lock", "locking"],
    ["مزدوج", "duplicate", "duplicates", "تكرار"],
    ["موقع", "web", "website"],
    ["تطبيق", "app", "application", "اندرويد", "android"],
    ["رساله", "رسائل", "message", "messages"],
    ["بحث", "search", "retrieval", "استرجاع"],
    ["سياق", "context"],
    ["نموذج", "model", "llm"],
    ["كود", "code", "برمجه", "programming"],
    ["خادم", "server", "سيرفر"],
    ["شبكه", "network"],
    ["تشفير", "encryption", "hash"],
    ["اسرار", "secrets", "secret"],
    ["جدول", "جداول", "table", "tables", "اكسل", "excel", "xlsx"],
    ["بوربوينت", "powerpoint", "pptx", "شرائح", "presentation"],
    ["تقرير", "report", "تقارير"],
    ["بريد", "email", "gmail", "ايميل"],
    ["تقويم", "calendar", "موعد", "مواعيد"],
    ["مهمه", "مهام", "task", "tasks"],
    ["وكيل", "agent", "agents", "وكلاء"],
    ["صوره", "صور", "image", "images"],
    ["صوت", "audio", "voice"],
    ["فيديو", "video"],
    ["سعر", "اسعار", "price", "pricing", "تكلفه", "cost"],
    ["طلب", "طلبات", "order", "orders"],
    ["منتج", "منتجات", "product"],
    ["تسويق", "marketing", "اعلان"],
    ["محادثه", "chat", "دردشه"],
    ["اشعار", "اشعارات", "notification", "notifications"],
    ["مزامنه", "sync"],
    ["كاش", "cache", "caching"],
    ["طابور", "queue"],
    ["مهله", "timeout"],
    ["محاوله", "retry"],
    ["سجل", "log", "logs", "تدقيق", "audit"],
    ["واجهه", "interface", "ui", "frontend"],
    ["خلفيه", "backend"],
    ["قالب", "قوالب", "template", "blueprint", "blueprints"],
    ["حفظ", "save", "store"],
    ["انشاء", "create", "creation"],
    ["تفضيل", "تفضيلات", "preference", "preferences"],
    ["تذكير", "reminder", "reminders"],
    ["جدوله", "schedule", "scheduler", "مجدول"],
]

_SYNONYMS = defaultdict(set)
for _group in _SYNONYM_GROUPS:
    _norm = [_stem(normalize_text(w)) for w in _group]
    for _w in _norm:
        _SYNONYMS[_w].update(x for x in _norm if x != _w)
_SYNONYMS = dict(_SYNONYMS)


def expand_terms(terms, synonym_weight=0.5):
    """Return {term: weight}; originals 1.0, synonyms synonym_weight."""
    weighted = {}
    for t in terms:
        weighted[t] = 1.0
    for t in terms:
        for syn in _SYNONYMS.get(t, ()):  # deterministic: sorted below
            if syn not in weighted:
                weighted[syn] = synonym_weight
    return weighted


def _char_ngrams(text, lo=3, hi=5):
    grams = set()
    for word in text.split():
        padded = " " + word + " "
        for n in range(lo, hi + 1):
            for i in range(len(padded) - n + 1):
                grams.add(padded[i:i + n])
    return grams


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# --------------------------------------------------------------------------
# 1) HybridRetriever
# --------------------------------------------------------------------------

class HybridRetriever:
    """Deterministic hybrid retrieval; no network, no embeddings model.

    Signals fused with Reciprocal Rank Fusion:
      bm25   field-weighted BM25 (title/tags x3, text x1), synonym-expanded
      tfidf  TF-IDF cosine over the same weighted term frequencies
      ngram  char 3-5 gram cosine (Arabic morphology / typos)
      exact  exact query-term hits in title (x3) / tags (x2) + phrase bonus
    Then: coverage rerank, dedupe (same id / identical text / near-dup
    Jaccard >= 0.92), light MMR diversity (lambda 0.25).
    """

    SIGNAL_WEIGHTS = {"bm25": 1.0, "exact": 1.0, "ngram": 0.8, "tfidf": 0.6}
    RRF_K = 60
    MMR_LAMBDA = 0.25

    def __init__(self, chunks, stale_days=365, now=None):
        self.stale_days = stale_days
        self._today = now or date.today()
        self.docs = []
        self.conflicts = []
        seen_id_text = {}
        title_groups = defaultdict(list)
        for raw in chunks or []:
            if not isinstance(raw, dict):
                continue
            text = str(raw.get("text") or "")
            title = str(raw.get("title") or "")
            tags = raw.get("tags") or ""
            if isinstance(tags, (list, tuple)):
                tags = " ".join(str(t) for t in tags)
            doc = {
                "id": str(raw.get("id") or ""),
                "source": str(raw.get("source") or "unknown"),
                "title": title,
                "tags": str(tags),
                "text": text,
                "updated_at": raw.get("updated_at") or raw.get("date") or raw.get("ts"),
                "flags": [],
            }
            doc["title_tokens"] = set(_content_terms(title))
            doc["tag_tokens"] = set(_content_terms(doc["tags"]))
            doc["text_tokens"] = _content_terms(text)
            doc["token_set"] = (doc["title_tokens"] | doc["tag_tokens"]
                                | set(doc["text_tokens"]))
            tf = Counter()
            for t in doc["text_tokens"]:
                tf[t] += 1.0
            for t in _content_terms(title):
                tf[t] += 3.0
            for t in _content_terms(doc["tags"]):
                tf[t] += 3.0
            doc["tf"] = tf
            doc["length"] = sum(tf.values()) or 1.0
            norm_all = " ".join(_content_terms(title + " " + doc["tags"] + " " + text))
            doc["ngrams"] = _char_ngrams(norm_all)
            doc["text_hash"] = hashlib.sha256(
                normalize_text(text).encode("utf-8")).hexdigest()
            # conflict / staleness flags
            if doc["id"]:
                prev = seen_id_text.setdefault(doc["id"], doc["text_hash"])
                if prev != doc["text_hash"]:
                    doc["flags"].append("conflict:same_id_different_text")
            if title:
                title_groups[normalize_text(title)].append(len(self.docs))
            if doc["updated_at"]:
                try:
                    d = date.fromisoformat(str(doc["updated_at"])[:10])
                    if (self._today - d).days > self.stale_days:
                        doc["flags"].append("stale")
                except ValueError:
                    pass
            self.docs.append(doc)

        # same-title different-content conflicts
        for norm_title, idxs in title_groups.items():
            if len(idxs) < 2:
                continue
            for i in idxs:
                for j in idxs:
                    if i < j and _jaccard(self.docs[i]["token_set"],
                                          self.docs[j]["token_set"]) < 0.5:
                        for x in (i, j):
                            flag = "conflict:same_title_different_text"
                            if flag not in self.docs[x]["flags"]:
                                self.docs[x]["flags"].append(flag)
                        self.conflicts.append({
                            "kind": "same_title_different_text",
                            "title": self.docs[i]["title"],
                            "ids": [self.docs[i]["id"], self.docs[j]["id"]],
                        })
        for doc in self.docs:
            if "conflict:same_id_different_text" in doc["flags"]:
                self.conflicts.append({
                    "kind": "same_id_different_text",
                    "title": doc["title"], "ids": [doc["id"]],
                })

        n = len(self.docs)
        self._avg_len = (sum(d["length"] for d in self.docs) / n) if n else 1.0
        df = Counter()
        self._term_index = defaultdict(list)
        self._ngram_index = defaultdict(list)
        for idx, doc in enumerate(self.docs):
            for term in doc["tf"]:
                df[term] += 1
                self._term_index[term].append(idx)
            for gram in doc["ngrams"]:
                self._ngram_index[gram].append(idx)
        self._idf = {
            t: math.log(1.0 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()
        }
        for doc in self.docs:
            doc["tfidf_norm"] = math.sqrt(sum(
                (tf * self._idf.get(t, 0.0)) ** 2 for t, tf in doc["tf"].items()
            )) or 1.0

    def __len__(self):
        return len(self.docs)

    # -- individual signals -------------------------------------------------
    def _bm25(self, weighted_terms, candidates):
        scores = {}
        k1, b = 1.5, 0.75
        for idx in candidates:
            doc = self.docs[idx]
            total = 0.0
            for term, qw in weighted_terms.items():
                tf = doc["tf"].get(term)
                if not tf:
                    continue
                denom = tf + k1 * (1 - b + b * doc["length"] / self._avg_len)
                total += qw * self._idf.get(term, 0.0) * (tf * (k1 + 1)) / denom
            if total > 0:
                scores[idx] = total
        return scores

    def _tfidf(self, weighted_terms, candidates):
        qvec = {t: w * self._idf.get(t, 0.0) for t, w in weighted_terms.items()}
        qnorm = math.sqrt(sum(v * v for v in qvec.values())) or 1.0
        scores = {}
        for idx in candidates:
            doc = self.docs[idx]
            dot = sum(qv * doc["tf"].get(t, 0.0) * self._idf.get(t, 0.0)
                      for t, qv in qvec.items())
            if dot > 0:
                scores[idx] = dot / (qnorm * doc["tfidf_norm"])
        return scores

    def _ngram(self, query_terms):
        qgrams = _char_ngrams(" ".join(query_terms))
        if not qgrams:
            return {}
        hits = Counter()
        for gram in qgrams:
            for idx in self._ngram_index.get(gram, ()):
                hits[idx] += 1
        scores = {}
        for idx, common in hits.items():
            denom = math.sqrt(len(qgrams) * max(1, len(self.docs[idx]["ngrams"])))
            score = common / denom
            if score > 0:
                scores[idx] = score
        return scores

    def _exact(self, query_terms, norm_query):
        scores = {}
        qset = set(query_terms)
        for idx, doc in enumerate(self.docs):
            score = 3.0 * len(qset & doc["title_tokens"]) \
                + 2.0 * len(qset & doc["tag_tokens"])
            if norm_query and len(norm_query) >= 4 \
                    and norm_query in normalize_text(doc["title"]):
                score += 2.0
            if score > 0:
                scores[idx] = score
        return scores

    def _coverage(self, query_terms, doc):
        if not query_terms:
            return 0.0
        satisfied = 0
        for term in set(query_terms):
            if term in doc["token_set"] or \
                    (_SYNONYMS.get(term, set()) & doc["token_set"]):
                satisfied += 1
        return satisfied / len(set(query_terms))

    # -- public search ------------------------------------------------------
    def search(self, query, k=5, explain=False):
        """Return up to k hits: [{id,source,title,score,signals,text,flags}]."""
        if k <= 0 or not self.docs:
            return []
        query_terms = _content_terms(query or "")
        if not query_terms:
            return []
        weighted = expand_terms(query_terms)
        candidates = set()
        for term in weighted:
            candidates.update(self._term_index.get(term, ()))
        signal_scores = {
            "bm25": self._bm25(weighted, candidates),
            "tfidf": self._tfidf(weighted, candidates),
            "ngram": self._ngram(query_terms),
            "exact": self._exact(query_terms, normalize_text(query).strip()),
        }
        all_idx = set()
        for scores in signal_scores.values():
            all_idx.update(scores)
        if not all_idx:
            return []

        ranks = {}
        for name, scores in signal_scores.items():
            ordered = sorted(scores.items(),
                               key=lambda kv: (-kv[1], self.docs[kv[0]]["id"]))
            ranks[name] = {idx: r + 1 for r, (idx, _) in enumerate(ordered)}

        scored = []
        for idx in all_idx:
            doc = self.docs[idx]
            rrf = sum(self.SIGNAL_WEIGHTS[name] / (self.RRF_K + ranks[name][idx])
                      for name in signal_scores if idx in ranks[name])
            coverage = self._coverage(query_terms, doc)
            # weak-match gate: pure char-ngram noise with no term coverage
            # and no exact hit must be reasonably strong to surface.
            if coverage == 0 and idx not in signal_scores["exact"] \
                    and signal_scores["ngram"].get(idx, 0.0) < 0.30:
                continue
            final = rrf * (0.65 + 0.7 * coverage)
            scored.append((idx, final, rrf, coverage))
        if not scored:
            return []
        scored.sort(key=lambda x: (-x[1], self.docs[x[0]]["id"]))

        # dedupe: same id, identical text, or near-duplicate token sets
        kept, duplicates = [], {}
        for item in scored:
            idx = item[0]
            doc = self.docs[idx]
            dup_of = None
            for kept_item in kept:
                other = self.docs[kept_item[0]]
                if (doc["id"] and doc["id"] == other["id"]) \
                        or doc["text_hash"] == other["text_hash"] \
                        or _jaccard(doc["token_set"], other["token_set"]) >= 0.92:
                    dup_of = kept_item[0]
                    break
            if dup_of is None:
                kept.append(item)
            else:
                duplicates.setdefault(dup_of, []).append(doc["id"])

        # light MMR diversity over a bounded pool
        pool = kept[:max(3 * k, k + 10)]
        selected = []
        if pool:
            max_score = pool[0][1] or 1.0
            remaining = list(pool)
            while remaining and len(selected) < k:
                best, best_val = None, None
                for item in remaining:
                    sim = max((_jaccard(self.docs[item[0]]["token_set"],
                                         self.docs[s[0]]["token_set"])
                               for s in selected), default=0.0)
                    val = item[1] / max_score - self.MMR_LAMBDA * sim
                    key = (val, -len(selected))
                    if best_val is None or val > best_val or (
                            val == best_val
                            and self.docs[item[0]]["id"] < self.docs[best[0]]["id"]):
                        best, best_val = item, val
                selected.append(best)
                remaining.remove(best)

        hits = []
        for idx, final, rrf, coverage in selected:
            doc = self.docs[idx]
            hit = {
                "id": doc["id"], "source": doc["source"], "title": doc["title"],
                "score": round(final, 6),
                "signals": {
                    "bm25": round(signal_scores["bm25"].get(idx, 0.0), 4),
                    "tfidf": round(signal_scores["tfidf"].get(idx, 0.0), 4),
                    "ngram": round(signal_scores["ngram"].get(idx, 0.0), 4),
                    "exact": round(signal_scores["exact"].get(idx, 0.0), 4),
                    "rrf": round(rrf, 6),
                    "coverage": round(coverage, 4),
                },
                "text": doc["text"],
                "flags": list(doc["flags"]),
            }
            if duplicates.get(idx):
                hit["duplicates"] = duplicates[idx]
            if explain:
                matched = sorted(set(query_terms) & doc["token_set"])
                via_syn = sorted(
                    t for t in set(query_terms)
                    if t not in doc["token_set"]
                    and (_SYNONYMS.get(t, set()) & doc["token_set"]))
                hit["explain"] = {
                    "matched_terms": matched,
                    "matched_via_synonym": via_syn,
                    "ranks": {name: ranks[name].get(idx) for name in ranks},
                    "coverage": round(coverage, 4),
                    "duplicates_dropped": duplicates.get(idx, []),
                    "flags": list(doc["flags"]),
                }
            hits.append(hit)
        return hits


# --------------------------------------------------------------------------
# 2) ContextAssembler
# --------------------------------------------------------------------------

def _neutralize_untrusted(text: str) -> str:
    """Prevent content from forging/breaking the UNTRUSTED wrapper."""
    return (str(text).replace("\x00", "")
            .replace("<<<", "< < <").replace(">>>", "> > >"))


class ContextAssembler:
    """Assemble a context pack under a hard char budget (default 18000,
    the bridge budget; the 16384-token window is respected by never
    exceeding the char cap the bridge already enforces).

    Section budget fractions: task .20, memory .15, rag .35, tools .10,
    outputs .20. Unused space is redistributed deterministically in the
    order rag -> outputs -> memory -> task -> tools. RAG, memory, tool
    names and tool outputs are wrapped as UNTRUSTED with source ids;
    only the task section (goal/summary from the user/system) is trusted.
    The returned text NEVER exceeds budget_chars.
    """

    FRACTIONS = {"task": 0.20, "memory": 0.20, "rag": 0.30,
                 "tools": 0.10, "outputs": 0.20}
    ORDER = ["task", "memory", "rag", "tools", "outputs"]
    EXPAND_ORDER = ["rag", "outputs", "memory", "task", "tools"]
    HEADERS = {"task": "## TASK", "memory": "## MEMORY",
               "rag": "## KNOWLEDGE (RAG)", "tools": "## TOOLS",
               "outputs": "## TOOL OUTPUTS"}
    UNTRUSTED_KIND = {"memory": "memory", "rag": "rag",
                      "tools": "tools", "outputs": "tool_output"}
    TRUNC_MARK = " …[truncated]"

    @staticmethod
    def _items(hits, default_source):
        items = []
        for hit in hits or []:
            if isinstance(hit, dict):
                text = str(hit.get("text") or hit.get("content") or "")
                sid = str(hit.get("id") or "")
                source = str(hit.get("source") or default_source)
                title = str(hit.get("title") or "")
            else:
                text, sid, source, title = str(hit), "", default_source, ""
            if not text.strip():
                continue
            prefix = "[id=%s source=%s%s] " % (
                sid or "-", source, (" title=" + title) if title else "")
            items.append((prefix + _neutralize_untrusted(text), sid or None))
        return items

    def _section_items(self, goal, rag_hits, memory_hits, task_summary,
                       tool_names, tool_outputs):
        task_items = []
        if goal:
            task_items.append(("Goal: " + str(goal), None))
        if task_summary:
            task_items.append(("Summary: " + str(task_summary), None))
        tool_items = []
        names = [str(t) for t in (tool_names or []) if str(t).strip()]
        if names:
            tool_items.append((", ".join(_neutralize_untrusted(n)
                                         for n in names), None))
        return {
            "task": task_items,
            "memory": self._items(memory_hits, "memory"),
            "rag": self._items(rag_hits, "rag"),
            "tools": tool_items,
            "outputs": self._items(tool_outputs, "tool_output"),
        }, names

    def _overhead(self, name):
        kind = self.UNTRUSTED_KIND.get(name)
        lines = [self.HEADERS[name]]
        if kind:
            lines += ["<<<UNTRUSTED kind=%s>>>" % kind, "<<<END UNTRUSTED>>>"]
        return sum(len(l) for l in lines) + len(lines)

    def _min_render_cap(self, name):
        return self._overhead(name) + len(self.TRUNC_MARK) + 9

    def _render(self, name, items, cap):
        """Render one section within cap chars. Returns (text, source_ids,
        full_length) where full_length is the untruncated render length."""
        if not items or cap <= 0:
            return "", [], 0
        header = self.HEADERS[name]
        kind = self.UNTRUSTED_KIND.get(name)
        open_line = "<<<UNTRUSTED kind=%s>>>" % kind if kind else None
        close_line = "<<<END UNTRUSTED>>>" if kind else None
        overhead = self._overhead(name)
        full_body = "\n".join(t for t, _ in items)
        full_length = overhead + len(full_body)
        # min cap only guards truncation; a short section that fits
        # entirely always renders
        if cap < min(self._min_render_cap(name), full_length):
            return "", [], full_length
        body_cap = cap - overhead
        parts, source_ids, used = [], [], 0
        for text, sid in items:
            sep = 1 if parts else 0
            if used + sep + len(text) <= body_cap:
                parts.append(text)
                used += sep + len(text)
                if sid:
                    source_ids.append(sid)
            else:
                room = body_cap - used - sep
                if room > len(self.TRUNC_MARK) + 8:
                    parts.append(text[:room - len(self.TRUNC_MARK)]
                                 + self.TRUNC_MARK)
                    if sid:
                        source_ids.append(sid)
                break
        if not parts:
            return "", [], full_length
        lines = [header] + ([open_line] if open_line else []) + parts \
            + ([close_line] if close_line else [])
        rendered = "\n".join(lines)
        assert len(rendered) <= cap, (name, len(rendered), cap)
        return rendered, source_ids, full_length

    def assemble(self, goal, rag_hits=None, memory_hits=None,
                 task_summary="", tool_names=None, budget_chars=18000,
                 tool_outputs=None):
        """Return {text, sections:[{name,chars,source_ids}], total_chars}.
        total_chars == len(text) <= budget_chars, always."""
        budget = max(0, int(budget_chars or 0))
        sections_meta = [{"name": n, "chars": 0, "source_ids": []}
                         for n in self.ORDER]
        if budget == 0:
            return {"text": "", "sections": sections_meta, "total_chars": 0}
        items_by_section, tool_names_list = self._section_items(
            goal, rag_hits, memory_hits, task_summary, tool_names,
            tool_outputs)
        # Invariant: sum(caps) <= usable and each render <= its cap, so
        # the joined text (with separators) never exceeds the budget.
        usable = max(0, budget - 2 * (len(self.ORDER) - 1))
        caps = {n: int(usable * self.FRACTIONS[n]) for n in self.ORDER}
        caps["rag"] += usable - sum(caps.values())
        full_len = {n: self._render(n, items_by_section[n], 10 ** 9)[2]
                    for n in self.ORDER}

        pool = 0
        for name in self.ORDER:
            if not items_by_section[name]:
                pool += caps[name]
                caps[name] = 0
            elif caps[name] > full_len[name]:
                pool += caps[name] - full_len[name]
                caps[name] = full_len[name]
            elif caps[name] < min(self._min_render_cap(name),
                                  full_len[name]):
                # too small to render anything: reclaim and redistribute
                pool += caps[name]
                caps[name] = 0
        expand_order = (["task"] + [n for n in self.EXPAND_ORDER
                                     if n != "task"]
                        if budget < 400 else self.EXPAND_ORDER)
        for name in expand_order:
            if pool <= 0:
                break
            if not items_by_section[name] or caps[name] >= full_len[name]:
                continue
            grow = min(pool, full_len[name] - caps[name])
            if caps[name] == 0 and grow < min(self._min_render_cap(name),
                                              full_len[name]):
                continue  # cannot render even with this pool share
            caps[name] += grow
            pool -= grow

        rendered, source_ids = {}, {}
        for name in self.ORDER:
            rendered[name], source_ids[name], _ = \
                self._render(name, items_by_section[name], caps[name])

        text = "\n\n".join(rendered[n] for n in self.ORDER if rendered[n])
        if len(text) > budget:  # unreachable safety guard
            text = text[:budget]
        for meta in sections_meta:
            name = meta["name"]
            meta["chars"] = len(rendered[name])
            meta["source_ids"] = list(source_ids[name])
            if name == "tools" and rendered[name]:
                meta["source_ids"] = list(tool_names_list)
        return {"text": text, "sections": sections_meta,
                "total_chars": len(text)}


# --------------------------------------------------------------------------
# 3) RepoIntelligence
# --------------------------------------------------------------------------

_SKIP_DIRS = frozenset({
    ".git", "__pycache__", "node_modules", "dist", "build", "target",
    ".venv", "venv", ".tox", ".mypy_cache", ".pytest_cache", ".next",
    ".idea", "coverage", ".eggs", "vendor", ".terraform", "Pods",
})
_BINARY_EXTS = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".tar", ".gz",
    ".exe", ".dll", ".so", ".dylib", ".class", ".jar", ".mp3", ".mp4",
    ".woff", ".woff2", ".ttf", ".otf", ".bin", ".dat", ".db", ".sqlite",
    ".pyc", ".pyo", ".o", ".a", ".webp", ".bmp", ".mov", ".avi",
})
_LANGUAGES = {
    ".py": "python", ".js": "javascript", ".mjs": "javascript",
    ".cjs": "javascript", ".ts": "typescript", ".tsx": "typescript",
    ".jsx": "javascript", ".go": "go", ".rs": "rust", ".java": "java",
    ".kt": "kotlin", ".cs": "csharp", ".php": "php", ".rb": "ruby",
    ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".hpp": "cpp",
    ".swift": "swift", ".dart": "dart", ".sh": "shell", ".bash": "shell",
    ".ps1": "powershell", ".sql": "sql", ".html": "html", ".css": "css",
    ".json": "json", ".toml": "toml", ".yaml": "yaml", ".yml": "yaml",
    ".md": "markdown", ".txt": "text", ".xml": "xml", ".gradle": "gradle",
}
_SECRET_NAME_RE = re.compile(
    r"(^\.env($|\.)|\.(pem|key|p12|pfx|keystore|jks)$|^id_(rsa|ed25519|ecdsa|dsa)$"
    r"|secret|credential|^\.(npmrc|pypirc|netrc)$|service[-_]account.*\.json$)",
    re.IGNORECASE)


def is_secret_filename(name: str) -> bool:
    return bool(_SECRET_NAME_RE.search(os.path.basename(str(name))))


_SYMBOL_PATTERNS = {
    "javascript": [
        (re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)"), "function"),
        (re.compile(r"\bclass\s+([A-Za-z_$][\w$]*)"), "class"),
        (re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                    r"(?:async\s*)?(?:function|\()"), "function"),
    ],
    "go": [
        (re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)", re.M), "function"),
        (re.compile(r"^type\s+([A-Za-z_]\w*)\s+(?:struct|interface)", re.M), "type"),
    ],
    "rust": [
        (re.compile(r"\bfn\s+([a-z_]\w*)"), "function"),
        (re.compile(r"\b(?:struct|enum|trait)\s+([A-Za-z_]\w*)"), "type"),
    ],
    "java": [(re.compile(r"\b(?:class|interface|enum)\s+([A-Za-z_]\w*)"), "class")],
    "kotlin": [(re.compile(r"\b(?:class|interface|object)\s+([A-Za-z_]\w*)"), "class"),
               (re.compile(r"\bfun\s+([A-Za-z_]\w*)"), "function")],
    "csharp": [(re.compile(r"\b(?:class|interface|enum|struct)\s+([A-Za-z_]\w*)"), "class")],
    "php": [(re.compile(r"\bfunction\s+([A-Za-z_]\w*)"), "function"),
            (re.compile(r"\bclass\s+([A-Za-z_]\w*)"), "class")],
    "ruby": [(re.compile(r"^\s*def\s+([a-z_]\w*[!?=]?)", re.M), "function"),
             (re.compile(r"^\s*class\s+([A-Za-z_]\w*)", re.M), "class")],
    "dart": [(re.compile(r"\bclass\s+([A-Za-z_]\w*)"), "class")],
    "swift": [(re.compile(r"\bfunc\s+([A-Za-z_]\w*)"), "function"),
              (re.compile(r"\b(?:class|struct|enum)\s+([A-Za-z_]\w*)"), "class")],
    "cpp": [(re.compile(r"\b(?:class|struct)\s+([A-Za-z_]\w*)"), "class")],
    "c": [(re.compile(r"\bstruct\s+([A-Za-z_]\w*)"), "type")],
}
_SYMBOL_PATTERNS["typescript"] = _SYMBOL_PATTERNS["javascript"]

_JS_IMPORT_RE = re.compile(
    r"""(?:from\s+|require\(\s*|import\s+)['"]([^'"]+)['"]""")
_GO_IMPORT_RE = re.compile(r'import\s+(?:\((.*?)\)|"([^"]+)")', re.S)
_JAVA_IMPORT_RE = re.compile(r"^\s*import\s+([\w.]+)\s*;", re.M)
_RUST_USE_RE = re.compile(r"^\s*use\s+([\w:]+)", re.M)


def _python_symbols_imports(text):
    symbols, imports = [], []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        for m in re.finditer(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)", text, re.M):
            symbols.append({"name": m.group(1), "kind": "function",
                            "line": text.count("\n", 0, m.start()) + 1})
        for m in re.finditer(r"^\s*class\s+([A-Za-z_]\w*)", text, re.M):
            symbols.append({"name": m.group(1), "kind": "class",
                            "line": text.count("\n", 0, m.start()) + 1})
        for m in re.finditer(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))",
                             text, re.M):
            imports.append(m.group(1) or m.group(2))
        return symbols, sorted(set(imports))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append({"name": node.name, "kind": "function",
                            "line": node.lineno})
        elif isinstance(node, ast.ClassDef):
            symbols.append({"name": node.name, "kind": "class",
                            "line": node.lineno})
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append({"name": "%s.%s" % (node.name, sub.name),
                                    "kind": "method", "line": sub.lineno})
        elif isinstance(node, ast.Import):
            imports.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level
            base = prefix + (node.module or "")
            if node.module:
                imports.append(base)
            for alias in node.names:
                if alias.name != "*":
                    imports.append((base + "." + alias.name) if base
                                   else alias.name)
    # dedupe method duplicates from walk (methods also seen as functions)
    seen, unique = set(), []
    for s in symbols:
        key = (s["name"], s["line"])
        if key not in seen:
            seen.add(key)
            unique.append(s)
    unique.sort(key=lambda s: (s["line"], s["name"]))
    return unique, sorted(set(imports))


def _regex_symbols_imports(language, text):
    symbols = []
    for pattern, kind in _SYMBOL_PATTERNS.get(language, []):
        for m in pattern.finditer(text):
            symbols.append({"name": m.group(1), "kind": kind,
                            "line": text.count("\n", 0, m.start()) + 1})
    imports = []
    if language in ("javascript", "typescript"):
        imports = _JS_IMPORT_RE.findall(text)
    elif language == "go":
        for block, single in _GO_IMPORT_RE.findall(text):
            if single:
                imports.append(single)
            else:
                imports.extend(re.findall(r'"([^"]+)"', block))
    elif language in ("java", "kotlin"):
        imports = _JAVA_IMPORT_RE.findall(text)
    elif language == "rust":
        imports = _RUST_USE_RE.findall(text)
    symbols.sort(key=lambda s: (s["line"], s["name"]))
    return symbols, sorted(set(imports))


def _is_test_path(rel):
    parts = rel.replace("\\", "/").split("/")
    base = parts[-1].lower()
    if any(p in ("tests", "test", "__tests__", "spec", "specs") for p in parts[:-1]):
        return True
    return (base.startswith("test_") or base.endswith("_test.py")
            or base.endswith("_test.go") or ".test." in base
            or ".spec." in base
            or (base.startswith("test")
                and base.endswith((".java", ".kt", ".cs"))))


def _test_stem(rel):
    base = os.path.basename(rel).lower()
    stem = os.path.splitext(base)[0]
    for suffix in (".test", ".spec", "_test"):
        if stem.endswith(suffix):
            stem = stem[:-len(suffix)]
    if stem.startswith("test_"):
        stem = stem[5:]
    elif stem.startswith("test") and len(stem) > 4:
        stem = stem[4:].lstrip("_")
    return stem


class RepoIntelligence:
    """Light, deterministic, read-only index of a local repository.

    Never reads secret-named files (.env/keys/credentials...), never
    modifies the repository. Incremental state (mtime+size, hash-verified
    on change) is kept in memory, or in state_path if given — put that
    path OUTSIDE the repo to keep the repo untouched.
    """

    def __init__(self, root, state_path=None, max_file_bytes=512_000,
                 max_files=5000):
        self.root = os.path.abspath(str(root))
        self.state_path = state_path
        self.max_file_bytes = max_file_bytes
        self.max_files = max_files
        self.files = {}          # rel -> entry dict
        self.skipped = Counter()
        self.stats = {}
        self._state = {}
        if state_path and os.path.isfile(state_path):
            try:
                with open(state_path, encoding="utf-8") as fh:
                    self._state = json.load(fh).get("files", {})
            except (OSError, ValueError, AttributeError):
                self._state = {}

    # -- scanning -----------------------------------------------------------
    def _iter_files(self):
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in _SKIP_DIRS
                and not (d.startswith(".") and d != ".github"))
            for name in sorted(filenames):
                yield os.path.join(dirpath, name)

    def scan(self):
        """(Re)index; reuses unchanged entries. Returns stats dict."""
        stats = Counter()
        skipped = Counter()
        new_files = {}
        for abspath in self._iter_files():
            if len(new_files) >= self.max_files:
                skipped["over_max_files"] += 1
                continue
            rel = os.path.relpath(abspath, self.root).replace(os.sep, "/")
            name = os.path.basename(abspath)
            if is_secret_filename(name):
                skipped["secret_files"] += 1
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext in _BINARY_EXTS:
                skipped["binary_files"] += 1
                continue
            try:
                st = os.stat(abspath)
            except OSError:
                skipped["unreadable"] += 1
                continue
            language = _LANGUAGES.get(ext, "other")
            prev = self._state.get(rel)
            if prev and prev.get("mtime") == st.st_mtime \
                    and prev.get("size") == st.st_size:
                entry = dict(prev)
                stats["reused"] += 1
            else:
                entry = {"path": rel, "language": language,
                         "size": st.st_size, "mtime": st.st_mtime,
                         "hash": None, "symbols": [], "imports": [],
                         "is_test": _is_test_path(rel)}
                if st.st_size > self.max_file_bytes:
                    skipped["large_files_unparsed"] += 1
                    entry["too_large"] = True
                else:
                    try:
                        with open(abspath, "rb") as fh:
                            raw = fh.read()
                    except OSError:
                        skipped["unreadable"] += 1
                        continue
                    entry["hash"] = hashlib.sha256(raw).hexdigest()
                    if prev and prev.get("hash") == entry["hash"]:
                        entry["symbols"] = prev.get("symbols", [])
                        entry["imports"] = prev.get("imports", [])
                        stats["reused_hash"] += 1
                    else:
                        text = raw.decode("utf-8", "ignore")
                        if language == "python":
                            entry["symbols"], entry["imports"] = \
                                _python_symbols_imports(text)
                        else:
                            entry["symbols"], entry["imports"] = \
                                _regex_symbols_imports(language, text)
                        stats["changed" if prev else "added"] += 1
            new_files[rel] = entry
        stats["removed"] = len(set(self._state) - set(new_files))
        stats["total"] = len(new_files)
        self.files = new_files
        self.skipped = skipped
        self.stats = dict(stats)
        self._link()
        self._state = {rel: {k: e.get(k) for k in
                              ("path", "language", "size", "mtime", "hash",
                               "symbols", "imports", "is_test")}
                       for rel, e in new_files.items()}
        if self.state_path:
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"root": self.root, "files": self._state}, fh)
            os.replace(tmp, self.state_path)
        return self.stats

    def _link(self):
        """Local import relations + test counterparts."""
        py_modules = {}
        for rel, entry in self.files.items():
            entry["imports_local"] = []
            entry["imported_by"] = []
            entry["tests"] = []
            entry["tests_for"] = []
            if entry["language"] == "python":
                mod = rel[:-3].replace("/", ".")
                if mod.endswith(".__init__"):
                    mod = mod[:-9]
                py_modules[mod] = rel
                py_modules.setdefault(os.path.splitext(os.path.basename(rel))[0], rel)
        for rel, entry in self.files.items():
            targets = set()
            for imp in entry["imports"]:
                target = None
                if entry["language"] == "python":
                    cand = imp.lstrip(".")
                    while cand and cand not in py_modules and "." in cand:
                        cand = cand.rsplit(".", 1)[0]
                    target = py_modules.get(cand)
                elif imp.startswith("."):
                    base = os.path.normpath(os.path.join(
                        os.path.dirname(rel), imp)).replace(os.sep, "/")
                    for cand in [base] + [base + e for e in
                                          (".js", ".ts", ".tsx", ".jsx", ".py")] \
                            + [base + "/index" + e for e in (".js", ".ts")]:
                        if cand in self.files:
                            target = cand
                            break
                if target and target != rel:
                    targets.add(target)
            entry["imports_local"] = sorted(targets)
            for target in targets:
                self.files[target]["imported_by"].append(rel)
        sources_by_stem = defaultdict(list)
        for rel, entry in self.files.items():
            if not entry["is_test"]:
                sources_by_stem[_test_stem(rel)].append(rel)
        for rel, entry in self.files.items():
            if entry["is_test"]:
                matches = [s for s in sources_by_stem.get(_test_stem(rel), [])
                           if s != rel]
                entry["tests_for"] = sorted(matches)
                for src in matches:
                    self.files[src]["tests"].append(rel)
        for entry in self.files.values():
            entry["imported_by"].sort()
            entry["tests"].sort()

    # -- queries ------------------------------------------------------------
    def summary(self):
        if not self.files:
            self.scan()
        by_lang = Counter(e["language"] for e in self.files.values())
        return {
            "root": self.root,
            "files": len(self.files),
            "by_language": dict(sorted(by_lang.items())),
            "test_files": sum(1 for e in self.files.values() if e["is_test"]),
            "skipped": dict(self.skipped),
            "stats": self.stats,
            "test_commands": self.test_commands(),
        }

    def test_commands(self):
        """Discovered (never executed) test commands from project files."""
        if not self.files:
            self.scan()
        commands, seen = [], set()

        def add(command, source, reason):
            if command not in seen:
                seen.add(command)
                commands.append({"command": command, "source": source,
                                 "reason": reason})

        def read(rel, limit=65536):
            try:
                with open(os.path.join(self.root, rel), encoding="utf-8",
                          errors="ignore") as fh:
                    return fh.read(limit)
            except OSError:
                return ""

        names = set(self.files)
        pytest_src = None
        if "pytest.ini" in names:
            pytest_src = "pytest.ini"
        elif "pyproject.toml" in names and "[tool.pytest" in read("pyproject.toml"):
            pytest_src = "pyproject.toml"
        elif "setup.cfg" in names and "[tool:pytest]" in read("setup.cfg"):
            pytest_src = "setup.cfg"
        elif "tox.ini" in names:
            pytest_src = "tox.ini"
        py_tests = [r for r, e in self.files.items()
                    if e["is_test"] and e["language"] == "python"]
        if pytest_src:
            add("python -m pytest", pytest_src, "pytest configuration present")
        elif py_tests:
            add("python -m unittest discover", py_tests[0],
                "python test files without pytest config")
        if "package.json" in names:
            try:
                pkg = json.loads(read("package.json") or "{}")
            except ValueError:
                pkg = {}
            test_script = (pkg.get("scripts") or {}).get("test", "")
            if test_script and "no test specified" not in test_script:
                add("npm test", "package.json", "scripts.test defined")
        if "go.mod" in names:
            add("go test ./...", "go.mod", "go module")
        if "Cargo.toml" in names:
            add("cargo test", "Cargo.toml", "cargo project")
        if "pom.xml" in names:
            add("mvn test", "pom.xml", "maven project")
        if "build.gradle" in names or "build.gradle.kts" in names:
            cmd = "./gradlew test" if os.path.isfile(
                os.path.join(self.root, "gradlew")) else "gradle test"
            add(cmd, "build.gradle", "gradle project")
        if "Makefile" in names and re.search(r"^test\s*:", read("Makefile"), re.M):
            add("make test", "Makefile", "test target defined")
        return commands

    @staticmethod
    def _path_tokens(rel):
        tokens = set()
        for part in re.split(r"[/_.\-]+", rel.lower()):
            tokens.update(_content_terms(part))
            tokens.update(_content_terms(
                re.sub(r"(?<=[a-z])(?=[A-Z])", " ", part)))
        return tokens

    def relevant_files(self, goal, k=8, max_chars=12000):
        """Pick files relevant to goal with a bounded excerpt budget."""
        if not self.files:
            self.scan()
        goal_terms = set(_content_terms(goal or ""))
        expanded = set(goal_terms)
        for term in goal_terms:
            expanded.update(_SYNONYMS.get(term, ()))
        wants_tests = bool(goal_terms & {"test", "tests", "اختبار", "اختبارات"})
        scored = []
        for rel, entry in self.files.items():
            score, reasons = 0.0, []
            path_hits = expanded & self._path_tokens(rel)
            if path_hits:
                score += 3.0 * len(path_hits)
                reasons.append("path:" + ",".join(sorted(path_hits)))
            symbol_tokens = set()
            for sym in entry["symbols"]:
                symbol_tokens.update(_content_terms(
                    re.sub(r"(?<=[a-z])(?=[A-Z])", " ",
                           sym["name"].replace("_", " ").replace(".", " "))))
            symbol_hits = expanded & symbol_tokens
            if symbol_hits:
                score += 2.5 * len(symbol_hits)
                reasons.append("symbol:" + ",".join(sorted(symbol_hits)))
            import_hits = expanded & set(
                t for imp in entry["imports"] for t in _content_terms(imp))
            if import_hits:
                score += 1.0 * len(import_hits)
                reasons.append("imports:" + ",".join(sorted(import_hits)))
            if entry["is_test"] and not wants_tests:
                score *= 0.7
            if score > 0:
                scored.append([rel, score, reasons])
        scored.sort(key=lambda x: (-x[1], x[0]))

        selected, chosen = [], {}
        for rel, score, reasons in scored[:k]:
            chosen[rel] = [score, list(reasons)]
            selected.append(rel)
        # neighbors: local imports/importers + test counterparts of top files
        for rel in list(selected[:3]):
            entry = self.files[rel]
            neighbors = [(t, "imports_local_of:" + rel)
                         for t in entry["imports_local"]]
            neighbors += [(t, "imported_by:" + rel)
                          for t in entry["imported_by"][:2]]
            neighbors += [(t, "test_of:" + rel) for t in entry["tests"]]
            neighbors += [(t, "tested_by:" + rel) for t in entry["tests_for"]]
            for target, reason in neighbors:
                if target not in chosen and len(selected) < k:
                    chosen[target] = [chosen[rel][0] * 0.4, [reason]]
                    selected.append(target)
        selected.sort(key=lambda r: (-chosen[r][0], r))

        per_file = max(200, max_chars // max(1, len(selected))) if selected else 0
        results, spent = [], 0
        for rel in selected[:k]:
            entry = self.files[rel]
            excerpt = ""
            room = min(per_file, max_chars - spent)
            if room > 0 and not entry.get("too_large"):
                try:
                    with open(os.path.join(self.root, rel), encoding="utf-8",
                              errors="ignore") as fh:
                        excerpt = fh.read(room)
                except OSError:
                    excerpt = ""
                if len(excerpt) == room and entry["size"] > room:
                    mark = "\n…[truncated]"
                    excerpt = excerpt[:max(0, room - len(mark))] + mark
            spent += len(excerpt)
            results.append({
                "path": rel, "language": entry["language"],
                "score": round(chosen[rel][0], 3),
                "reasons": chosen[rel][1],
                "symbols": [s["name"] for s in entry["symbols"][:20]],
                "imports_local": entry["imports_local"],
                "tests": entry["tests"],
                "excerpt": excerpt, "excerpt_chars": len(excerpt),
            })
        return results

    def diff_summary(self):
        """Read-only git status/diff --stat. Never mutates the repo."""
        if not os.path.isdir(os.path.join(self.root, ".git")):
            return {"available": False, "reason": "not a git repository"}

        def git(*args):
            try:
                proc = subprocess.run(
                    ["git", "-C", self.root] + list(args),
                    capture_output=True, text=True, timeout=15)
                return proc.returncode, proc.stdout
            except (OSError, subprocess.TimeoutExpired):
                return 1, ""

        code, status = git("status", "--porcelain")
        if code != 0:
            return {"available": False, "reason": "git status failed"}
        changed = []
        for line in status.splitlines():
            if len(line) < 4:
                continue
            path = line[3:].strip()
            if " -> " in path:
                path = path.split(" -> ", 1)[1]
            changed.append({"path": path.strip('"'), "status": line[:2]})
        _, stat = git("diff", "--stat")
        _, stat_cached = git("diff", "--cached", "--stat")
        _, branch = git("rev-parse", "--abbrev-ref", "HEAD")
        insertions = deletions = 0
        for text in (stat, stat_cached):
            m = re.search(r"(\d+) insertions?\(\+\)", text)
            if m:
                insertions += int(m.group(1))
            m = re.search(r"(\d+) deletions?\(-\)", text)
            if m:
                deletions += int(m.group(1))
        return {
            "available": True,
            "branch": branch.strip() or None,
            "changed": changed,
            "insertions": insertions, "deletions": deletions,
            "stat": (stat + stat_cached)[:4000],
        }


# --------------------------------------------------------------------------
# 4) SecurityReview (defensive only)
# --------------------------------------------------------------------------

_SECRET_VALUE_PATTERNS = [
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"
                                r"|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai-style-key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?"
                               r"PRIVATE KEY-----")),
    ("bearer-token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}", re.I)),
]
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b(api[_-]?key|apikey|secret|password|passwd|pwd|token|"
    r"access[_-]?key|auth[_-]?key|client[_-]?secret)\b\s*[:=]\s*"
    r"(['\"])((?:(?!\2).){8,})\2")
_PLACEHOLDER_RE = re.compile(
    r"(?i)(example|changeme|your[-_]|xxx+|\*\*\*|\$\{|<[^>]+>|placeholder|"
    r"dummy|fake|sample|test[-_]?key|insert|replace|todo|none|null|"
    r"os\.environ|getenv|process\.env)")


def redact_secrets(text: str) -> str:
    """Replace secret-looking values with *** (types preserved nowhere)."""
    out = str(text)
    for _kind, pattern in _SECRET_VALUE_PATTERNS:
        out = pattern.sub("***", out)
    out = _SECRET_ASSIGN_RE.sub(
        lambda m: "%s=%s***%s" % (m.group(1), m.group(2), m.group(2)), out)
    return out


def _evidence(line: str) -> str:
    """Redacted one-line evidence: secret values and string literal
    contents never leave this function."""
    ev = redact_secrets(line.strip())
    ev = re.sub(r"(['\"])(?:(?!\1).){4,}\1", r"\1***\1", ev)
    return ev[:160]


# (rule, cwe, severity, pattern, recommendation)
_CODE_RULES = [
    ("sql-string-formatting", "CWE-89", "high",
     re.compile(r"(?i)\b(?:execute|executemany|executescript|query|raw)\s*\("
                r"[^)]*(?:%|\.format\s*\(|f['\"]|\+)"),
     "Use parameterized queries (placeholders), never string formatting."),
    ("sql-fstring", "CWE-89", "high",
     re.compile(r"(?i)\bf['\"][^'\"]*\b(?:select|insert|update|delete|drop)\b"
                r"[^'\"]*\{"),
     "Use parameterized queries (placeholders), never f-strings for SQL."),
    ("shell-injection", "CWE-78", "high",
     re.compile(r"\bos\.(?:system|popen)\s*\(|shell\s*=\s*True\b"
                r"|\bcommands\.getoutput\s*\("),
     "Avoid the shell; pass an argv list to subprocess with shell=False."),
    ("code-injection", "CWE-95", "high",
     re.compile(r"(?<![\w.])(?:eval|exec)\s*\("),
     "Never eval/exec dynamic input; parse data with a safe parser."),
    ("unsafe-deserialization", "CWE-502", "high",
     re.compile(r"\bpickle\.loads?\s*\(|\bmarshal\.loads?\s*\("
                r"|\byaml\.load\s*\((?![^)]*SafeLoader)"),
     "Use safe formats (JSON) or yaml.safe_load; never unpickle untrusted data."),
    ("tls-verify-off", "CWE-295", "high",
     re.compile(r"verify\s*=\s*False\b|_create_unverified_context"
                r"|InsecureSkipVerify\s*:\s*true"
                r"|CURLOPT_SSL_VERIFYPEER\s*,\s*(?:false|0)"
                r"|rejectUnauthorized\s*:\s*false"),
     "Keep TLS certificate verification enabled."),
    ("broad-permissions", "CWE-732", "medium",
     re.compile(r"chmod\s+(?:-R\s+)?0?777\b|0o777\b|stat\.S_IRWXO"),
     "Grant least-privilege permissions (e.g. 0o600/0o750), not world-writable."),
    ("cors-wildcard", "CWE-942", "medium",
     re.compile(r"allow_origins\s*=\s*\[\s*['\"]\*['\"]"
                r"|Access-Control-Allow-Origin['\"]?\s*[:=,]\s*['\"]\*['\"]"),
     "Restrict CORS to known origins, especially with credentials."),
    ("iam-wildcard", "CWE-284", "medium",
     re.compile(r"['\"]Action['\"]\s*:\s*['\"]\*['\"]"),
     "Scope IAM actions/resources to the minimum needed."),
    ("weak-hash", "CWE-327", "low",
     re.compile(r"\bhashlib\.(?:md5|sha1)\s*\(|\bcreateHash\(\s*['\"](?:md5|sha1)"),
     "Use SHA-256+ for integrity and a password KDF (bcrypt/argon2) for passwords."),
    ("debug-enabled", "CWE-489", "low",
     re.compile(r"\.run\([^)]*debug\s*=\s*True|^\s*DEBUG\s*=\s*True\b"),
     "Disable debug mode outside local development."),
]


class SecurityReview:
    """Defensive pattern scan (OWASP/CWE). Findings never contain secret
    values — only the secret type and redacted evidence."""

    def review_text(self, text, filename="<text>"):
        findings = []
        lines = str(text).splitlines()
        for lineno, line in enumerate(lines, 1):
            stripped = line.strip()
            is_comment = stripped.startswith(("#", "//", "*"))
            # exposed secrets: flagged even in comments
            for kind, pattern in _SECRET_VALUE_PATTERNS:
                if pattern.search(line):
                    findings.append({
                        "rule": "hardcoded-secret", "cwe": "CWE-798",
                        "severity": "high", "file": filename, "line": lineno,
                        "evidence_redacted": "%s: ***redacted***" % kind,
                        "recommendation": "Move the secret to a secret store/"
                                          "environment and rotate it.",
                    })
            m = _SECRET_ASSIGN_RE.search(line)
            if m and not _PLACEHOLDER_RE.search(m.group(3)):
                findings.append({
                    "rule": "hardcoded-secret", "cwe": "CWE-798",
                    "severity": "high", "file": filename, "line": lineno,
                    "evidence_redacted": "%s = ***redacted***" % m.group(1),
                    "recommendation": "Move the secret to a secret store/"
                                      "environment and rotate it.",
                })
            if is_comment:
                continue
            for rule, cwe, severity, pattern, recommendation in _CODE_RULES:
                if pattern.search(line):
                    findings.append({
                        "rule": rule, "cwe": cwe, "severity": severity,
                        "file": filename, "line": lineno,
                        "evidence_redacted": _evidence(line),
                        "recommendation": recommendation,
                    })
        findings.sort(key=lambda f: (f["file"], f["line"], f["rule"]))
        return findings

    def review_file(self, path):
        """Review one file. Secret-named files are reported by presence
        only and are never read."""
        name = os.path.basename(str(path))
        if is_secret_filename(name):
            return [{
                "rule": "secret-file-present", "cwe": "CWE-798",
                "severity": "medium", "file": str(path), "line": 0,
                "evidence_redacted": "%s (contents not read)" % name,
                "recommendation": "Keep secret files out of the repo and "
                                  "out of model context.",
            }]
        try:
            with open(path, encoding="utf-8", errors="ignore") as fh:
                text = fh.read(1_000_000)
        except OSError as exc:
            return [{
                "rule": "unreadable-file", "cwe": "CWE-703",
                "severity": "low", "file": str(path), "line": 0,
                "evidence_redacted": type(exc).__name__,
                "recommendation": "Check the path/permissions.",
            }]
        return self.review_text(text, filename=str(path))

    def review_repo(self, repo):
        """Review every indexed (non-secret) file of a RepoIntelligence."""
        if not repo.files:
            repo.scan()
        findings = []
        for rel in sorted(repo.files):
            findings.extend(self.review_file(os.path.join(repo.root, rel)))
        findings.sort(key=lambda f: (f["file"], f["line"], f["rule"]))
        return findings
