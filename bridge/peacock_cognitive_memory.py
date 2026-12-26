"""ذاكرة طويلة المدى دائمة لعقل Peacock (stdlib فقط).

التخزين JSONL مع كتابة ذرية (ملف مؤقت فريد + ``os.replace`` مع إعادة
محاولة لقفل Windows). البحث TF-IDF عربي/إنجليزي مع تطبيع عربي.
الأسرار تُرفض ولا تُحفظ أبدًا.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
import time
import unicodedata
import uuid
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any, Iterable, Optional

SCOPES = ("conversation", "project", "task", "global")
KINDS = ("fact", "decision", "project", "error", "task_result", "summary")
MAX_TEXT_LEN = 2000
_MAX_TAGS = 20
_MAX_TAG_LEN = 100
_MAX_SOURCE_LEN = 200
_MAX_KEY_LEN = 200

# ---------------------------------------------------------------------------
# رفض الأسرار
# ---------------------------------------------------------------------------

# قيم ليست أسرارًا رغم ظهورها بعد كلمة مثل password/token.
_PLACEHOLDER_VALUES = {
    "redacted", "hidden", "none", "null", "undefined", "required",
    "missing", "invalid", "expired", "policy", "reset", "changed",
    "change", "management", "manager", "field", "input", "prompt",
    "محجوب", "محجوبة", "مخفي", "مخفية", "مطلوب", "مطلوبة", "منتهي",
    "منتهية", "غير", "لا", "يوجد", "توجد",
}

_KNOWN_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{15,}\b"),
    re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\b\d{8,}:[A-Za-z0-9_-]{30,}\b"),  # Telegram bot token
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),  # JWT
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"://[^\s/:@]+:[^\s/@]+@"),  # credentials inside a URL
]

# ENV_STYLE assignments: MY_API_KEY=..., APP_SECRET=... (مع استثناء مقاييس
# مثل token_count=5 حتى لا تُرفض نتائج مهام بريئة)
_ENV_ASSIGN_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_]*)\s*=\s*[\"']?([^\s\"',;]+)")
_ENV_METRIC_SUFFIXES = {
    "COUNT", "LIMIT", "BUDGET", "USED", "USAGE", "TOTAL", "MAX", "MIN",
    "LEN", "LENGTH", "SIZE", "TYPE", "NAME",
}
_AUTH_RE = re.compile(r"(?i)\bAuthorization\s*[:=]\s*[\"']?(?P<value>[^\s\"',;]+)")

_EN_LABEL = (
    r"(?:password|passwd|pwd|passphrase|access[_-]?token|refresh[_-]?token|"
    r"auth[_-]?token|api[_-]?key|client[_-]?secret|private[_-]?key|"
    r"token|secret|credential|otp|pin)"
)
_AR_LABEL = (
    r"(?:كلمة\s*(?:المرور|السر)|كلمه\s*(?:المرور|السر)|كلمة\s*مروري|"
    r"كلمة\s*سري|الباسورد|باسوردي|باسورد|التوكن|توكني|توكن|"
    r"رمز\s*(?:الدخول|التحقق|الأمان|الامان|الوصول)|"
    r"المفتاح\s*السري|مفتاح\s*(?:API|الوصول|الدخول)|بيانات\s*الدخول)"
)

# label + separator + value  (password: x / كلمة المرور هي x / التوكن = x)
_LABEL_ASSIGN_RE = re.compile(
    r"(?i)(?:\b" + _EN_LABEL + r"\b|" + _AR_LABEL + r")"
    r"\s*(?:is|هي|هو|:|=|：|->)\s*[\"'«]?(?P<value>[^\s\"'»,;]+)"
)
# label + credential-looking value without separator (password abc12345)
_LABEL_VALUE_RE = re.compile(
    r"(?i)(?:\b" + _EN_LABEL + r"\b|" + _AR_LABEL + r")"
    r"\s+[\"'«]?(?P<value>[A-Za-z0-9][A-Za-z0-9._~+/=-]{5,})"
)


def _is_placeholder(value: str) -> bool:
    v = value.strip().strip("\"'«».,;:()[]{}").lower()
    if not v:
        return True
    if v in _PLACEHOLDER_VALUES:
        return True
    if all(ch in "*•xX._-" for ch in v):
        return True
    # إشارة لمتغير بيئة أو قالب، ليست قيمة سرية بحد ذاتها: ${TOKEN} / $TOKEN / <token>
    if v.startswith(("${", "$", "<", "{")):
        return True
    return False


def _looks_like_credential(value: str) -> bool:
    """قيمة تشبه سرًا: حروف+أرقام، أو طويلة مختلطة الرموز."""
    v = value.strip().strip("\"'«».,;:()[]{}")
    if _is_placeholder(v):
        return False
    has_digit = any(ch.isdigit() for ch in v)
    has_alpha = any(ch.isalpha() for ch in v)
    if has_digit and has_alpha and len(v) >= 6:
        return True
    if len(v) >= 16 and has_alpha and any(ch in "._~+/=-" for ch in v):
        return True
    return False


def contains_secret(text: Any) -> bool:
    """هل يحتوي النص على سر (token/password/مفتاح...)؟"""
    if text is None:
        return False
    s = str(text)
    if not s:
        return False
    for pattern in _KNOWN_SECRET_PATTERNS:
        if pattern.search(s):
            return True
    for match in _AUTH_RE.finditer(s):
        if not _is_placeholder(match.group("value")):
            return True
    for match in _ENV_ASSIGN_RE.finditer(s):
        name, value = match.group(1), match.group(2)
        components = name.upper().split("_")
        if components[-1] in _ENV_METRIC_SUFFIXES:
            continue
        is_secret_name = (
            any(c in {"TOKEN", "SECRET", "PASSWORD", "PASSWD", "PWD"} for c in components)
            or any(
                components[i:i + 2] in (["API", "KEY"], ["PRIVATE", "KEY"])
                for i in range(len(components) - 1)
            )
        )
        if is_secret_name and not _is_placeholder(value):
            return True
    for match in _LABEL_ASSIGN_RE.finditer(s):
        if not _is_placeholder(match.group("value")):
            return True
    for match in _LABEL_VALUE_RE.finditer(s):
        if _looks_like_credential(match.group("value")):
            return True
    return False


# ---------------------------------------------------------------------------
# تطبيع عربي + tokenization للبحث
# ---------------------------------------------------------------------------

_ARABIC_TRANSLATION = str.maketrans({
    "إ": "ا", "أ": "ا", "آ": "ا", "ٱ": "ا",
    "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "ء": "",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
    "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
    "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
    "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
})
_DIACRITICS_RE = re.compile(r"[ً-ٰٟـ]")
_TOKEN_RE = re.compile(r"[a-z0-9ء-ي]+")


def normalize_arabic(text: Any) -> str:
    """تطبيع عربي/إنجليزي: تشكيل، همزات، ة/ه، ى/ي، أرقام عربية، حالة الأحرف."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    s = _DIACRITICS_RE.sub("", s)
    s = s.translate(_ARABIC_TRANSLATION)
    return s.lower()


def _stem(token: str) -> str:
    """تجذيع خفيف محافظ (عربي/إنجليزي) لتحسين الاسترجاع فقط."""
    if token.isascii():
        if len(token) > 4 and token.endswith("ies"):
            return token[:-3] + "y"
        if len(token) > 6 and token.endswith("ing"):
            return token[:-3]
        if len(token) > 5 and token.endswith("ed"):
            return token[:-2]
        if len(token) > 4 and token.endswith("es"):
            return token[:-2]
        if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            return token[:-1]
        return token
    # عربي: نزع أداة التعريف ولواحق شائعة بحذر
    for prefix in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if token.startswith(prefix) and len(token) - len(prefix) >= 3:
            token = token[len(prefix):]
            break
    else:
        if token.startswith("و") and len(token) >= 5:
            token = token[1:]
    for suffix in ("ها", "هم", "هن", "كم", "كن", "نا", "ني"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3 and len(token) >= 5:
            token = token[: -len(suffix)]
            break
    else:
        for suffix in ("ات", "ون", "ين"):
            if token.endswith(suffix) and len(token) - len(suffix) >= 3 and len(token) >= 6:
                token = token[: -len(suffix)]
                break
    return token


def tokenize(text: Any) -> list[str]:
    return [_stem(tok) for tok in _TOKEN_RE.findall(normalize_arabic(text))]


# ---------------------------------------------------------------------------
# الذاكرة
# ---------------------------------------------------------------------------


def _clean_tags(tags: Any) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = [tags]
    out: list[str] = []
    seen: set[str] = set()
    for tag in tags or []:
        cleaned = str(tag).strip()[:_MAX_TAG_LEN]
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
        if len(out) >= _MAX_TAGS:
            break
    return out


def _copy_entry(entry: dict) -> dict:
    copied = dict(entry)
    copied["tags"] = list(entry.get("tags") or [])
    return copied


class LongTermMemory:
    """ذاكرة طويلة جدًا دائمة في ملف JSONL واحد.

    كل entry: ``{id, ts, scope, kind, text, tags, source, key}``
    حيث ``ts`` ثواني epoch (float) و``key`` قد يكون ``None``.
    """

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path).expanduser()
        if self.path.exists() and self.path.is_dir():
            raise IsADirectoryError(f"memory path is a directory: {self.path}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._entries: list[dict] = self._load()

    # -- تحميل / حفظ ذري ---------------------------------------------------

    def _load(self) -> list[dict]:
        entries: list[dict] = []
        if not self.path.exists():
            return entries
        try:
            raw = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return entries
        seen_ids: set[str] = set()
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except (ValueError, TypeError):
                continue  # سطر تالف لا يكسر الذاكرة كلها
            entry = self._sanitize_loaded(data)
            if entry is None or entry["id"] in seen_ids:
                continue
            seen_ids.add(entry["id"])
            entries.append(entry)
        return entries

    @staticmethod
    def _sanitize_loaded(data: Any) -> Optional[dict]:
        if not isinstance(data, dict):
            return None
        scope = str(data.get("scope") or "global").strip().lower()
        kind = str(data.get("kind") or "fact").strip().lower()
        text = str(data.get("text") or "").strip()[:MAX_TEXT_LEN]
        if scope not in SCOPES or kind not in KINDS or not text:
            return None
        tags = _clean_tags(data.get("tags"))
        source = str(data.get("source") or "").strip()[:_MAX_SOURCE_LEN]
        key = data.get("key")
        key = str(key).strip()[:_MAX_KEY_LEN] if key else None
        # دفاعي: سر وُجد في ملف قديم لا يدخل الذاكرة ولا يُعاد حفظه.
        if contains_secret(text) or contains_secret(source) or contains_secret(key):
            return None
        if any(contains_secret(tag) for tag in tags):
            return None
        try:
            ts = float(data.get("ts") or 0.0)
        except (TypeError, ValueError):
            ts = 0.0
        return {
            "id": str(data.get("id") or uuid.uuid4().hex),
            "ts": ts,
            "scope": scope,
            "kind": kind,
            "text": text,
            "tags": tags,
            "source": source,
            "key": key,
        }

    def _persist(self, entries: list[dict]) -> None:
        """كتابة ذرية: tmp فريد في نفس المجلد + fsync + replace مع retry."""
        parent = self.path.parent
        parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(parent), prefix=self.path.name + ".tmp.", suffix=".tmp"
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                for entry in entries:
                    handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            last_error: Optional[OSError] = None
            for attempt in range(12):
                try:
                    os.replace(tmp_path, self.path)
                    last_error = None
                    break
                except OSError as exc:  # قفل Windows (PermissionError/WinError 32...)
                    last_error = exc
                    if attempt == 11:
                        raise
                    time.sleep(min(0.5, 0.02 * (2 ** attempt)))
            if last_error is not None:  # pragma: no cover
                raise last_error
            # fsync للمجلد حتى يثبت الـreplace بعد انقطاع كهرباء (best effort)
            try:
                dir_fd = os.open(str(parent), os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
        finally:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass

    # -- إضافة --------------------------------------------------------------

    def add(
        self,
        text: Any,
        scope: str = "global",
        kind: Optional[str] = None,
        tags: Optional[Iterable[str] | str] = None,
        source: str = "",
        key: Optional[str] = None,
    ) -> Optional[dict]:
        """إضافة/تحديث entry. يرجع نسخة منها، أو ``None`` عند رفض سر/نص فارغ.

        - dedupe: نفس النص (بعد التطبيع) في نفس scope لا يتكرر؛ تُدمج tags
          ويُحدَّث ``ts`` ويصبح الأحدث.
        - ``key``: فريد داخل scope؛ إضافته ثانية تحدّث نفس entry (نفس id).
        - النص يُقص عند 2000 حرف. scope/kind غير صالحين يرفعان ValueError.
        """
        scope_clean = str(scope or "global").strip().lower()
        if scope_clean not in SCOPES:
            raise ValueError(f"invalid scope: {scope!r} (allowed: {SCOPES})")
        kind_clean: Optional[str] = None
        if kind is not None:
            kind_clean = str(kind).strip().lower()
            if kind_clean not in KINDS:
                raise ValueError(f"invalid kind: {kind!r} (allowed: {KINDS})")

        text_clean = str(text or "").strip()[:MAX_TEXT_LEN]
        if not text_clean:
            return None
        tags_clean = _clean_tags(tags)
        source_clean = str(source or "").strip()[:_MAX_SOURCE_LEN]
        key_clean = str(key).strip()[:_MAX_KEY_LEN] if key else None

        if (
            contains_secret(text_clean)
            or contains_secret(source_clean)
            or contains_secret(key_clean)
            or any(contains_secret(tag) for tag in tags_clean)
        ):
            return None  # لا يُحفظ سر أبدًا

        dedupe_key = " ".join(normalize_arabic(text_clean).split())
        now = time.time()

        with self._lock:
            entries = [_copy_entry(e) for e in self._entries]
            key_idx: Optional[int] = None
            text_idx: Optional[int] = None
            for idx, entry in enumerate(entries):
                if (
                    key_clean is not None
                    and entry["scope"] == scope_clean
                    and entry.get("key") == key_clean
                ):
                    key_idx = idx
                if entry["scope"] == scope_clean and (
                    " ".join(normalize_arabic(entry["text"]).split()) == dedupe_key
                ):
                    text_idx = idx

            if key_idx is not None:
                entry = entries.pop(key_idx)
                # إن كان النص الجديد مكررًا عند entry أخرى، تُزال المكررة
                # حتى تبقى هوية الـkey وعدم التكرار معًا.
                if text_idx is not None and text_idx != key_idx:
                    adjusted = text_idx - 1 if text_idx > key_idx else text_idx
                    entries.pop(adjusted)
                entry["text"] = text_clean
                if kind_clean is not None:
                    entry["kind"] = kind_clean
                if tags is not None:
                    entry["tags"] = tags_clean
                if source_clean:
                    entry["source"] = source_clean
                entry["ts"] = now
                entries.append(entry)
            elif text_idx is not None:
                entry = entries.pop(text_idx)
                entry["tags"] = _clean_tags(list(entry["tags"]) + tags_clean)
                if source_clean:
                    entry["source"] = source_clean
                if key_clean is not None:
                    entry["key"] = key_clean
                entry["ts"] = now
                entries.append(entry)
            else:
                entry = {
                    "id": uuid.uuid4().hex,
                    "ts": now,
                    "scope": scope_clean,
                    "kind": kind_clean or "fact",
                    "text": text_clean,
                    "tags": tags_clean,
                    "source": source_clean,
                    "key": key_clean,
                }
                entries.append(entry)

            self._persist(entries)  # عند الفشل تبقى الحالة القديمة كما هي
            self._entries = entries
            return _copy_entry(entry)

    # -- بحث TF-IDF -----------------------------------------------------------

    def search(
        self,
        query: Any,
        k: int = 5,
        scope: Optional[str | Iterable[str]] = None,
    ) -> list[tuple[float, dict]]:
        """بحث TF-IDF (cosine) عربي/إنجليزي. يرجع ``[(score, entry), ...]``.

        ``scope``: scope واحد أو مجموعة scopes، أو None للكل.
        تطابق جزئي بالبادئة (prefix) بوزن 0.5 عند غياب التطابق التام.
        """
        if k is None or int(k) <= 0:
            return []
        k = int(k)
        query_tokens = tokenize(query)
        if not query_tokens:
            return []
        if scope is None:
            allowed: Optional[set[str]] = None
        elif isinstance(scope, str):
            allowed = {scope.strip().lower()}
        else:
            allowed = {str(s).strip().lower() for s in scope}

        with self._lock:
            docs = [
                _copy_entry(e)
                for e in self._entries
                if allowed is None or e["scope"] in allowed
            ]
        if not docs:
            return []

        doc_counters: list[Counter] = []
        inverted: dict[str, list[int]] = {}
        for idx, entry in enumerate(docs):
            tokens = tokenize(entry["text"])
            for tag in entry["tags"]:
                tokens.extend(tokenize(tag) * 2)  # وزن مضاعف للوسوم
            if entry.get("key"):
                tokens.extend(tokenize(entry["key"]))
            counter = Counter(tokens)
            doc_counters.append(counter)
            for term in counter:
                inverted.setdefault(term, []).append(idx)

        total = len(docs)

        def idf(df: int) -> float:
            return math.log((1 + total) / (1 + df)) + 1.0

        doc_norms: list[float] = []
        for counter in doc_counters:
            norm = math.sqrt(
                sum(
                    ((1.0 + math.log(tf)) * idf(len(inverted[term]))) ** 2
                    for term, tf in counter.items()
                )
            )
            doc_norms.append(norm)

        query_counter = Counter(query_tokens)
        numerators: dict[int, float] = {}
        query_norm_sq = 0.0
        vocabulary = list(inverted.keys())

        for term, q_tf in query_counter.items():
            # تجميع tf موزون: تطابق تام 1.0، بادئة مشتركة 0.5
            weighted_tf: dict[int, float] = {}
            for doc_idx in inverted.get(term, []):
                weighted_tf[doc_idx] = weighted_tf.get(doc_idx, 0.0) + doc_counters[doc_idx][term]
            if len(term) >= 4 and term.isalpha():
                for candidate in vocabulary:
                    if candidate == term or len(candidate) < 4 or not candidate.isalpha():
                        continue
                    if candidate.startswith(term) or term.startswith(candidate):
                        for doc_idx in inverted[candidate]:
                            if term not in doc_counters[doc_idx]:
                                weighted_tf[doc_idx] = (
                                    weighted_tf.get(doc_idx, 0.0)
                                    + 0.5 * doc_counters[doc_idx][candidate]
                                )
            if not weighted_tf:
                continue
            term_idf = idf(len(weighted_tf))
            query_weight = (1.0 + math.log(q_tf)) * term_idf
            query_norm_sq += query_weight ** 2
            for doc_idx, w_tf in weighted_tf.items():
                doc_weight = (1.0 + math.log(w_tf)) * term_idf
                numerators[doc_idx] = numerators.get(doc_idx, 0.0) + query_weight * doc_weight

        if not numerators or query_norm_sq == 0:
            return []
        query_norm = math.sqrt(query_norm_sq)

        scored: list[tuple[float, float, int, dict]] = []
        for doc_idx, numerator in numerators.items():
            if doc_norms[doc_idx] == 0:
                continue
            score = numerator / (query_norm * doc_norms[doc_idx])
            if score > 0:
                scored.append((score, docs[doc_idx]["ts"], doc_idx, docs[doc_idx]))
        scored.sort(key=lambda item: (-item[0], -item[1], -item[2]))
        return [(score, entry) for score, _ts, _idx, entry in scored[:k]]

    # -- ضغط / طي الأقدم -------------------------------------------------------

    @staticmethod
    def _expand_for_summary(entry: dict) -> list[dict]:
        """تفكيك entry (وخصوصًا summary قديمة) إلى عناصر قابلة لإعادة الطي."""
        if entry["kind"] != "summary":
            return [entry]
        items: list[dict] = []
        current_scope, current_kind = entry["scope"], "summary"
        for line in entry["text"].splitlines():
            stripped = line.strip()
            if stripped.startswith("- ") and len(stripped) > 2:
                items.append({
                    "scope": current_scope,
                    "kind": current_kind,
                    "text": stripped[2:].strip(),
                    "tags": list(entry["tags"]),
                    "ts": entry["ts"],
                })
                continue
            heading = re.match(
                r"\[\s*scope=(\w+)\s+kind=(\w+)", stripped
            )
            if heading and heading.group(1) in SCOPES and heading.group(2) in KINDS:
                current_scope, current_kind = heading.group(1), heading.group(2)
        if items:
            return items
        return [entry]

    def _build_summaries(self, folded: list[dict], slots: int) -> list[dict]:
        items: list[dict] = []
        for entry in folded:
            items.extend(self._expand_for_summary(entry))

        groups: "OrderedDict[tuple[str, str], list[dict]]" = OrderedDict()
        for item in items:
            groups.setdefault((item["scope"], item["kind"]), []).append(item)

        # تقسيم كل مجموعة إلى chunks يناسب كلٌّ منها حد 2000 حرف تقريبًا
        chunks: list[tuple[str, str, list[dict]]] = []
        for (scope_name, kind_name), group_items in groups.items():
            current: list[dict] = []
            current_len = 60  # عنوان تقريبي
            for item in group_items:
                contribution = min(len(item["text"]), 300) + 3
                if current and current_len + contribution > 1900:
                    chunks.append((scope_name, kind_name, current))
                    current, current_len = [], 60
                current.append(item)
                current_len += contribution
            if current:
                chunks.append((scope_name, kind_name, current))

        # ضمان ألا تتجاوز الملخصات الخانات المتاحة: دمج chunks متجاورة
        if len(chunks) > slots:
            bins: list[list[tuple[str, str, list[dict]]]] = [[] for _ in range(slots)]
            per_bin = math.ceil(len(chunks) / slots)
            for bin_idx in range(slots):
                bins[bin_idx] = chunks[bin_idx * per_bin:(bin_idx + 1) * per_bin]
            bins = [b for b in bins if b]
        else:
            bins = [[chunk] for chunk in chunks]

        summaries: list[dict] = []
        for bin_chunks in bins:
            bin_items = [item for _s, _k, seg in bin_chunks for item in seg]
            headings_len = sum(
                len(f"[scope={s} kind={k} count={len(seg)}]") + 1
                for s, k, seg in bin_chunks
            )
            count = len(bin_items)
            budget = (1900 - headings_len) // max(count, 1) - 3
            per_item = max(1, min(budget, 600)) if budget >= 1 else 1

            lines: list[str] = []
            used = 0
            omitted = 0
            for scope_name, kind_name, segment in bin_chunks:
                heading = f"[scope={scope_name} kind={kind_name} count={len(segment)}]"
                if used + len(heading) + 1 > MAX_TEXT_LEN:
                    omitted += len(segment)
                    continue
                lines.append(heading)
                used += len(heading) + 1
                for item in segment:
                    flat = " ".join(str(item["text"]).split())
                    snippet = flat[:per_item]
                    line = f"- {snippet}"
                    if used + len(line) + 1 > MAX_TEXT_LEN - 30:
                        omitted += 1
                        continue
                    lines.append(line)
                    used += len(line) + 1
            if omitted:
                note = f"[+{omitted} more folded]"
                if used + len(note) + 1 <= MAX_TEXT_LEN:
                    lines.append(note)

            scopes_in_bin = {s for s, _k, _seg in bin_chunks}
            summary_scope = scopes_in_bin.pop() if len(scopes_in_bin) == 1 else "global"
            tags: list[str] = ["summary"]
            for item in bin_items:
                tags.extend(item.get("tags") or [])
            summaries.append({
                "id": uuid.uuid4().hex,
                "ts": max((float(item.get("ts") or 0.0) for item in bin_items), default=time.time()),
                "scope": summary_scope,
                "kind": "summary",
                "text": "\n".join(lines)[:MAX_TEXT_LEN],
                "tags": _clean_tags(tags),
                "source": "compact",
                "key": None,
            })
        return summaries

    def compact(self, max_entries: int = 2000, keep_recent: int = 800) -> dict:
        """طي الأقدم في entries من نوع summary حتى لا تتجاوز الذاكرة الحد.

        الأحدث (``keep_recent``) لا تُمس أبدًا. إن كان ``keep_recent`` أكبر
        من أو يساوي ``max_entries`` يُخفَّض فعليًا لترك خانة ملخص واحدة على
        الأقل. يرجع ``{before, after, folded, summaries, kept_recent}``.
        حتمي تمامًا بلا أي نموذج: تجميع نصوص مقصوصة بعناوين scope/kind.
        """
        max_entries = int(max_entries)
        keep_recent = int(keep_recent)
        if max_entries < 1:
            raise ValueError("max_entries must be >= 1")
        if keep_recent < 0:
            raise ValueError("keep_recent must be >= 0")

        with self._lock:
            before = len(self._entries)
            if before <= max_entries:
                return {
                    "before": before, "after": before, "folded": 0,
                    "summaries": 0, "kept_recent": before,
                }
            effective_keep = min(keep_recent, max_entries - 1 if max_entries > 1 else 0)
            folded = self._entries[: before - effective_keep] if effective_keep else list(self._entries)
            recent = self._entries[before - effective_keep:] if effective_keep else []
            slots = max_entries - effective_keep
            summaries = self._build_summaries([_copy_entry(e) for e in folded], slots)
            entries = summaries + [_copy_entry(e) for e in recent]
            self._persist(entries)
            self._entries = entries
            return {
                "before": before,
                "after": len(entries),
                "folded": len(folded),
                "summaries": len(summaries),
                "kept_recent": len(recent),
            }

    # -- تسجيل مهمة معرفية ------------------------------------------------------

    def record_task(self, task: dict) -> Optional[dict]:
        """تسجيل نتيجة مهمة معرفية في scope=task, kind=task_result.

        يقبل مفاتيح مرنة: goal/objective/title/task، status/state،
        result/output/summary، errors/error، tags، source، key/id/task_id.
        وجود id/key يجعل إعادة التسجيل تحديثًا لنفس entry.
        يرجع entry أو None عند رفض سر/مهمة فارغة.
        """
        if not isinstance(task, dict):
            raise TypeError("task must be a dict")

        def pick(*names: str) -> Any:
            for name in names:
                value = task.get(name)
                if value not in (None, "", [], {}):
                    return value
            return None

        def as_text(value: Any, limit: int) -> str:
            if value is None:
                return ""
            if isinstance(value, (list, tuple)):
                joined = "؛ ".join(as_text(v, limit) for v in value if v not in (None, ""))
                return joined[:limit]
            if isinstance(value, dict):
                try:
                    return json.dumps(value, ensure_ascii=False)[:limit]
                except (TypeError, ValueError):
                    return str(value)[:limit]
            return str(value).strip()[:limit]

        goal = as_text(pick("goal", "objective", "title", "task"), 350)
        status = as_text(pick("status", "state"), 80)
        result = as_text(pick("result", "output", "summary"), 900)
        errors = as_text(pick("errors", "error"), 500)

        parts: list[str] = []
        if goal:
            parts.append(f"هدف: {goal}")
        if status:
            parts.append(f"حالة: {status}")
        if result:
            parts.append(f"نتيجة: {result}")
        if errors:
            parts.append(f"أخطاء: {errors}")
        if not parts:
            return None

        tags = _clean_tags(task.get("tags"))
        if "task" not in tags:
            tags = _clean_tags(tags + ["task"])
        if status and re.fullmatch(r"[\w-]{1,40}", status) and status not in tags:
            tags = _clean_tags(tags + [status])

        key = task.get("key")
        if not key:
            task_id = pick("task_id", "id")
            key = f"task:{task_id}" if task_id not in (None, "") else None

        return self.add(
            " | ".join(parts),
            scope="task",
            kind="task_result",
            tags=tags,
            source=str(task.get("source") or "record_task"),
            key=str(key) if key else None,
        )

    # -- إحصاءات / وصول -----------------------------------------------------------

    def stats(self) -> dict:
        with self._lock:
            entries = list(self._entries)
        by_scope = {scope_name: 0 for scope_name in SCOPES}
        by_kind = {kind_name: 0 for kind_name in KINDS}
        for entry in entries:
            by_scope[entry["scope"]] += 1
            by_kind[entry["kind"]] += 1
        try:
            file_size = self.path.stat().st_size if self.path.exists() else 0
        except OSError:
            file_size = 0
        timestamps = [entry["ts"] for entry in entries]
        return {
            "entries": len(entries),
            "total": len(entries),
            "by_scope": by_scope,
            "by_kind": by_kind,
            "summaries": by_kind["summary"],
            "path": str(self.path),
            "file_size_bytes": file_size,
            "oldest_ts": min(timestamps) if timestamps else None,
            "newest_ts": max(timestamps) if timestamps else None,
        }

    def entries(
        self,
        scope: Optional[str] = None,
        kind: Optional[str] = None,
    ) -> list[dict]:
        """نسخ من كل entries (الأقدم أولًا)، مع فلترة اختيارية."""
        with self._lock:
            return [
                _copy_entry(e)
                for e in self._entries
                if (scope is None or e["scope"] == scope)
                and (kind is None or e["kind"] == kind)
            ]

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


__all__ = [
    "LongTermMemory",
    "SCOPES",
    "KINDS",
    "MAX_TEXT_LEN",
    "contains_secret",
    "normalize_arabic",
    "tokenize",
]
