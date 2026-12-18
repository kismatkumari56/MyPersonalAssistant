"""
JUGNU Adaptive Memory Management & Intelligent Optimization Engine.

Provides local-first, privacy-preserving memory analysis:
- Configurable multi-factor relevance scoring (0-100)
- Exact and semantic duplicate detection (via local Ollama embeddings + deterministic fallback)
- Outdated and temporary memory classification
- Contradiction / conflict detection with non-destructive linking
- Transactional recommendation application with snapshot rollback
"""

from __future__ import annotations

import json
import logging
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from embeddings import OllamaEmbeddingClient
from memory import MemoryFact, MemoryStore

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9_+#.-]{2,}", re.IGNORECASE)
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "are", "was", "were", "have",
    "has", "had", "use", "using", "uses", "user", "my", "our", "now", "currently",
    "prefer", "prefers", "like", "likes", "is", "am", "to", "of", "in", "on", "a", "an",
}
_SYNONYM_MAP = {
    "prefers": "prefer",
    "likes": "prefer",
    "like": "prefer",
    "loves": "prefer",
    "uses": "use",
    "using": "use",
    "theme": "mode",
    "colour": "color",
    "favourite": "favorite",
    "coding": "development",
    "programming": "development",
    "dev": "development",
}
_TEMPORARY_PATTERNS = re.compile(
    r"\b(today|tonight|tomorrow|this\s+week|this\s+month|temporar(?:y|ily)|for\s+now|until\s+\w+|expires?\s+on)\b",
    re.IGNORECASE,
)
_NEGATION_RE = re.compile(r"\b(not|no\s+longer|never|dislike|hate|stop(?:ped)?|avoid|don't|doesn't)\b", re.IGNORECASE)

# Known mutually-exclusive domain groups for natural-language contradiction detection
_DOMAIN_TOKENS = {
    "language": {"python", "rust", "javascript", "typescript", "go", "golang", "java", "c++", "cpp", "c#", "ruby", "kotlin", "swift"},
    "editor": {"vscode", "vs", "vim", "neovim", "nvim", "emacs", "pycharm", "intellij", "sublime", "cursor", "zed"},
    "os": {"windows", "linux", "ubuntu", "macos", "mac", "arch", "fedora", "debian"},
    "theme": {"dark", "light"},
    "database": {"postgresql", "postgres", "mysql", "sqlite", "mongodb", "redis"},
    "framework": {"fastapi", "django", "flask", "react", "vue", "angular", "svelte", "nextjs"},
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        return None


def _normalize_text(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s+#.-]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _tokenize(text: str, remove_stopwords: bool = True) -> Set[str]:
    tokens: Set[str] = set()
    for raw in _TOKEN_RE.findall((text or "").lower()):
        norm = _SYNONYM_MAP.get(raw, raw)
        if remove_stopwords and norm in _STOPWORDS:
            continue
        tokens.add(norm)
        if len(norm) > 4 and norm.endswith("s") and not norm.endswith("ss"):
            tokens.add(norm[:-1])
    return tokens


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _jaccard_similarity(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass
class RelevanceWeights:
    """Configurable weights for memory relevance scoring (0-100)."""

    recency: float = 0.25
    frequency: float = 0.20
    contextual: float = 0.15
    importance: float = 0.20
    confidence: float = 0.10
    category: float = 0.10
    category_scores: Dict[str, float] = field(
        default_factory=lambda: {
            "instruction": 0.95,
            "personal": 0.90,
            "preference": 0.85,
            "tech_stack": 0.80,
            "custom": 0.65,
        }
    )
    long_term_floor: float = 45.0
    low_relevance_threshold: float = 25.0
    outdated_days_threshold: int = 90
    temporary_outdated_days: int = 7

    def normalized(self) -> Dict[str, float]:
        total = (
            self.recency
            + self.frequency
            + self.contextual
            + self.importance
            + self.confidence
            + self.category
        )
        if total <= 0:
            return {
                "recency": 0.25,
                "frequency": 0.20,
                "contextual": 0.15,
                "importance": 0.20,
                "confidence": 0.10,
                "category": 0.10,
            }
        return {
            "recency": self.recency / total,
            "frequency": self.frequency / total,
            "contextual": self.contextual / total,
            "importance": self.importance / total,
            "confidence": self.confidence / total,
            "category": self.category / total,
        }


@dataclass
class DuplicateGroup:
    """A group of exact or semantically duplicate memories."""

    group_id: str
    fact_ids: List[str]
    similarity_score: float
    match_type: str  # "exact" or "semantic"
    suggested_primary_id: str
    suggested_key: str
    suggested_value: str


@dataclass
class ConflictPair:
    """Two memories containing conflicting or superseding information."""

    fact_a_id: str
    fact_b_id: str
    reason: str
    confidence: float
    suggested_winner_id: Optional[str] = None


@dataclass
class OptimizationRecommendation:
    """A single reviewable optimization action proposed to the user."""

    id: str
    action_type: str  # merge_duplicates, archive_outdated, review_conflict, archive_low_relevance
    target_ids: List[str]
    summary: str
    reason: str
    suggested_key: Optional[str] = None
    suggested_value: Optional[str] = None
    suggested_winner_id: Optional[str] = None
    estimated_bytes_saved: int = 0
    approved: Optional[bool] = None  # None = pending, True = approved, False = rejected


@dataclass
class OptimizationReport:
    """Full analysis report returned by AdaptiveMemoryEngine.analyze()."""

    analyzed_count: int
    duplicate_groups: List[DuplicateGroup]
    outdated_ids: List[str]
    needs_review_ids: List[str]
    conflict_pairs: List[ConflictPair]
    low_relevance_ids: List[str]
    estimated_savings_bytes: int
    recommendations: List[OptimizationRecommendation]
    timestamp: str = field(default_factory=lambda: _now_utc().isoformat())
    cancelled: bool = False


@dataclass
class OptimizationApplyResult:
    """Summary of applied optimization recommendations."""

    applied_count: int
    merged_count: int
    archived_count: int
    conflicts_resolved_count: int
    bytes_saved: int
    errors: List[str] = field(default_factory=list)
    rolled_back: bool = False


class AdaptiveMemoryEngine:
    """Intelligent local-first memory analysis and optimization engine."""

    def __init__(
        self,
        store: MemoryStore,
        weights: Optional[RelevanceWeights] = None,
        embedding_client: Optional[OllamaEmbeddingClient] = None,
        semantic_threshold: float = 0.78,
    ):
        self.store = store
        self.weights = weights or RelevanceWeights()
        self.embedding_client = embedding_client or OllamaEmbeddingClient(timeout=2.0)
        self.semantic_threshold = semantic_threshold

    @staticmethod
    def _fact_text(fact: MemoryFact) -> str:
        return f"{fact.key}: {fact.value}".strip()

    @staticmethod
    def _fact_size_bytes(fact: MemoryFact) -> int:
        return len(json.dumps(fact.to_dict(), ensure_ascii=False).encode("utf-8"))

    def score_relevance(
        self,
        fact: MemoryFact,
        context_query: str = "",
        now: Optional[datetime] = None,
    ) -> float:
        """Compute a normalized 0-100 relevance score using configurable weights."""
        now_dt = now or _now_utc()
        w = self.weights.normalized()

        # 1. Recency (half-life ~45 days)
        ref_dt = _parse_iso(fact.last_accessed_at) or _parse_iso(fact.updated_at) or _parse_iso(fact.created_at) or now_dt
        age_days = max(0.0, (now_dt - ref_dt).total_seconds() / 86400.0)
        recency_score = math.exp(-age_days / 45.0)

        # 2. Frequency (logarithmic saturation around 20 accesses)
        freq_score = min(1.0, math.log1p(max(0, fact.access_count)) / math.log1p(20))

        # 3. Contextual relevance
        if context_query.strip():
            q_toks = _tokenize(context_query)
            f_toks = _tokenize(self._fact_text(fact))
            ctx_score = _jaccard_similarity(q_toks, f_toks)
            if ctx_score == 0.0 and any(t in self._fact_text(fact).lower() for t in q_toks):
                ctx_score = 0.5
        else:
            ctx_score = 0.5

        # 4. Importance
        imp_score = 1.0 if fact.important else fact.importance

        # 5. Confidence
        conf_score = fact.confidence

        # 6. Category
        cat_score = self.weights.category_scores.get(fact.category, 0.65)

        raw = (
            w["recency"] * recency_score
            + w["frequency"] * freq_score
            + w["contextual"] * ctx_score
            + w["importance"] * imp_score
            + w["confidence"] * conf_score
            + w["category"] * cat_score
        ) * 100.0

        # Protect important / permanent core preferences from aging out
        is_permanent_core = fact.important or (
            fact.category in ("instruction", "personal") and not fact.is_temporary
        )
        if is_permanent_core and fact.status != "archived":
            raw = max(raw, self.weights.long_term_floor)

        # Penalize expired or archived memories
        if fact.status == "archived":
            raw = min(raw, 20.0)
        elif fact.expires_at:
            exp_dt = _parse_iso(fact.expires_at)
            if exp_dt and exp_dt < now_dt:
                raw = min(raw, 20.0)

        return round(max(0.0, min(100.0, raw)), 1)

    def _ensure_embeddings(self, facts: List[MemoryFact], use_embeddings: bool = True) -> Dict[str, List[float]]:
        vectors: Dict[str, List[float]] = {}
        missing: List[MemoryFact] = []
        for f in facts:
            if f.embedding and isinstance(f.embedding, list):
                vectors[f.id] = f.embedding
            else:
                missing.append(f)

        if not missing:
            return vectors

        texts = [self._fact_text(f) for f in missing]
        if use_embeddings:
            try:
                batch_vecs = self.embedding_client.embed_batch(texts)
                for f, vec in zip(missing, batch_vecs):
                    vectors[f.id] = vec
                    f.embedding = vec
                return vectors
            except Exception as exc:
                logger.debug("Embedding batch failed, using deterministic fallback: %s", exc)

        for f, text in zip(missing, texts):
            vec = OllamaEmbeddingClient._fallback_embed(text)
            vectors[f.id] = vec
            f.embedding = vec
        return vectors

    def detect_duplicates(
        self,
        facts: List[MemoryFact],
        use_embeddings: bool = True,
    ) -> List[DuplicateGroup]:
        """Detect exact and semantically similar duplicate memories without deleting them."""
        candidates = [f for f in facts if f.status != "archived"]
        if len(candidates) < 2:
            return []

        vectors = self._ensure_embeddings(candidates, use_embeddings=use_embeddings)
        tokens_map = {f.id: _tokenize(self._fact_text(f)) for f in candidates}
        val_tokens_map = {f.id: _tokenize(f.value) for f in candidates}

        parent = {f.id: f.id for f in candidates}
        pair_meta: Dict[Tuple[str, str], Tuple[float, str]] = {}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for i in range(len(candidates)):
            fa = candidates[i]
            norm_a = _normalize_text(self._fact_text(fa))
            norm_va = _normalize_text(fa.value)
            for j in range(i + 1, len(candidates)):
                fb = candidates[j]
                norm_b = _normalize_text(self._fact_text(fb))
                norm_vb = _normalize_text(fb.value)

                # Exact duplicate check
                if norm_a == norm_b or (norm_va and norm_va == norm_vb and fa.category == fb.category):
                    union(fa.id, fb.id)
                    pair_meta[(fa.id, fb.id)] = (1.0, "exact")
                    continue

                # Semantic & lexical similarity check
                cos_sim = _cosine_similarity(vectors.get(fa.id, []), vectors.get(fb.id, []))
                jac_full = _jaccard_similarity(tokens_map[fa.id], tokens_map[fb.id])
                jac_val = _jaccard_similarity(val_tokens_map[fa.id], val_tokens_map[fb.id])
                combined = max(cos_sim, jac_full, 0.85 * jac_val + 0.15 * cos_sim)

                # Avoid falsely grouping contradictions as duplicates
                if combined >= self.semantic_threshold and not self._are_contradictory(fa, fb)[0]:
                    union(fa.id, fb.id)
                    pair_meta[(fa.id, fb.id)] = (round(combined, 3), "semantic")

        groups_map: Dict[str, List[MemoryFact]] = {}
        for f in candidates:
            root = find(f.id)
            groups_map.setdefault(root, []).append(f)

        results: List[DuplicateGroup] = []
        for members in groups_map.values():
            if len(members) < 2:
                continue
            # Pick primary: important > highest access_count > longest value > newest
            members_sorted = sorted(
                members,
                key=lambda m: (1 if m.important else 0, m.access_count, len(m.value), m.updated_at),
                reverse=True,
            )
            primary = members_sorted[0]
            sims: List[float] = []
            match_type = "semantic"
            member_ids = {m.id for m in members}
            for (a, b), (sim, mtype) in pair_meta.items():
                if a in member_ids and b in member_ids:
                    sims.append(sim)
                    if mtype == "exact":
                        match_type = "exact"

            # Merge unique information for preview
            merged_parts = [primary.value.strip()]
            seen = {primary.value.strip().lower()}
            for m in members_sorted[1:]:
                v = m.value.strip()
                if v and v.lower() not in seen and v.lower() not in merged_parts[0].lower():
                    merged_parts.append(v)
                    seen.add(v.lower())

            results.append(
                DuplicateGroup(
                    group_id=uuid.uuid4().hex[:10],
                    fact_ids=[m.id for m in members_sorted],
                    similarity_score=round(max(sims) if sims else self.semantic_threshold, 3),
                    match_type=match_type,
                    suggested_primary_id=primary.id,
                    suggested_key=primary.key,
                    suggested_value="; ".join(merged_parts),
                )
            )
        return results

    def _are_contradictory(self, fa: MemoryFact, fb: MemoryFact) -> Tuple[bool, str, float]:
        """Determine whether two memories contradict each other."""
        if fa.id == fb.id or fa.status == "archived" or fb.status == "archived":
            return False, "", 0.0

        key_a = _normalize_text(fa.key)
        key_b = _normalize_text(fb.key)
        val_a = _normalize_text(fa.value)
        val_b = _normalize_text(fb.value)

        if val_a == val_b:
            return False, "", 0.0

        # 1. Explicit same specific key (not generic keys) with differing values
        generic_keys = {"preference", "user note", "note", "fact", "tech stack", "custom"}
        if key_a and key_a == key_b and key_a not in generic_keys:
            return True, f"Conflicting values for '{fa.key}': '{fa.value}' vs '{fb.value}'", 0.90

        # 2. Negation flip on overlapping topic
        toks_a = _tokenize(fa.value)
        toks_b = _tokenize(fb.value)
        overlap = _jaccard_similarity(toks_a, toks_b)
        neg_a = bool(_NEGATION_RE.search(fa.value))
        neg_b = bool(_NEGATION_RE.search(fb.value))
        if overlap >= 0.45 and neg_a != neg_b:
            return True, "Polarity contradiction (positive vs negated statement on same topic)", 0.85

        # 3. Domain-level mutually exclusive preferences (e.g. Python vs Rust, Dark vs Light)
        if fa.category == fb.category or {fa.category, fb.category} <= {"preference", "tech_stack", "instruction"}:
            for domain, vocab in _DOMAIN_TOKENS.items():
                hits_a = toks_a & vocab
                hits_b = toks_b & vocab
                if hits_a and hits_b and hits_a != hits_b and not (hits_a & hits_b):
                    # Check if both express preference/usage
                    pref_re = re.compile(
                        r"\b(prefers?|likes?|loves?|uses?|using|stack|editor|theme|mode|database|framework|language)\b",
                        re.I,
                    )
                    if pref_re.search(self._fact_text(fa)) and pref_re.search(self._fact_text(fb)):
                        return (
                            True,
                            f"Conflicting {domain} preference ({', '.join(sorted(hits_a))} vs {', '.join(sorted(hits_b))})",
                            0.82,
                        )

        return False, "", 0.0

    def detect_contradictions(
        self,
        facts: List[MemoryFact],
        use_llm: bool = False,
    ) -> List[ConflictPair]:
        """Identify conflicting memories and suggest the newer/higher-confidence version."""
        candidates = [f for f in facts if f.status != "archived"]
        conflicts: List[ConflictPair] = []
        seen_pairs: Set[Tuple[str, str]] = set()

        for i in range(len(candidates)):
            for j in range(i + 1, len(candidates)):
                fa, fb = candidates[i], candidates[j]
                is_conflict, reason, conf = self._are_contradictory(fa, fb)
                if is_conflict:
                    pair_key = (min(fa.id, fb.id), max(fa.id, fb.id))
                    if pair_key in seen_pairs:
                        continue
                    seen_pairs.add(pair_key)
                    # Suggest winner: newer updated_at, tie-break by confidence
                    winner = fa if (fa.updated_at, fa.confidence) >= (fb.updated_at, fb.confidence) else fb
                    conflicts.append(
                        ConflictPair(
                            fact_a_id=fa.id,
                            fact_b_id=fb.id,
                            reason=reason,
                            confidence=conf,
                            suggested_winner_id=winner.id,
                        )
                    )
        return conflicts

    def classify_outdated(
        self,
        facts: List[MemoryFact],
        conflict_pairs: Optional[List[ConflictPair]] = None,
        now: Optional[datetime] = None,
    ) -> Tuple[List[str], List[str]]:
        """Classify memories into potentially_outdated and needs_review IDs."""
        now_dt = now or _now_utc()
        outdated_ids: List[str] = []
        needs_review_ids: List[str] = []

        superseded_ids: Set[str] = set()
        conflicted_ids: Set[str] = set()
        for cp in conflict_pairs or []:
            conflicted_ids.add(cp.fact_a_id)
            conflicted_ids.add(cp.fact_b_id)
            if cp.suggested_winner_id:
                loser_id = cp.fact_b_id if cp.suggested_winner_id == cp.fact_a_id else cp.fact_a_id
                superseded_ids.add(loser_id)

        for fact in facts:
            if fact.status == "archived":
                continue

            if fact.id in conflicted_ids:
                needs_review_ids.append(fact.id)
                continue

            if fact.exclude_from_optimization:
                continue

            # Explicit expiry check
            if fact.expires_at:
                exp_dt = _parse_iso(fact.expires_at)
                if exp_dt and exp_dt < now_dt:
                    outdated_ids.append(fact.id)
                    continue

            ref_dt = _parse_iso(fact.last_accessed_at) or _parse_iso(fact.updated_at) or _parse_iso(fact.created_at) or now_dt
            age_days = (now_dt - ref_dt).total_seconds() / 86400.0
            is_temp = fact.is_temporary or bool(_TEMPORARY_PATTERNS.search(fact.value))

            if is_temp and age_days >= self.weights.temporary_outdated_days:
                outdated_ids.append(fact.id)
                continue

            # Never mark important or permanent core preferences outdated purely for age
            if fact.important or (fact.category in ("instruction", "personal") and not is_temp):
                continue

            if age_days >= self.weights.outdated_days_threshold and fact.access_count <= 1:
                outdated_ids.append(fact.id)

        return outdated_ids, needs_review_ids

    def analyze(
        self,
        context_query: str = "",
        use_embeddings: bool = True,
        use_llm: bool = False,
        progress_callback: Optional[Callable[[int, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        persist_metadata: bool = True,
    ) -> OptimizationReport:
        """Run full adaptive memory analysis and generate user-reviewable recommendations."""
        def _report(pct: int, msg: str) -> None:
            if progress_callback:
                progress_callback(pct, msg)

        def _cancelled() -> bool:
            return bool(cancel_check and cancel_check())

        facts = self.store.get_all_facts()
        total = len(facts)
        now_dt = _now_utc()

        _report(10, f"Scoring relevance for {total} memories...")
        if _cancelled():
            return OptimizationReport(total, [], [], [], [], [], 0, [], cancelled=True)

        for fact in facts:
            fact.relevance_score = self.score_relevance(fact, context_query=context_query, now=now_dt)

        _report(35, "Detecting exact and semantic duplicates...")
        if _cancelled():
            return OptimizationReport(total, [], [], [], [], [], 0, [], cancelled=True)

        dup_groups = self.detect_duplicates(facts, use_embeddings=use_embeddings)

        _report(60, "Checking for conflicting memories...")
        if _cancelled():
            return OptimizationReport(total, dup_groups, [], [], [], [], 0, [], cancelled=True)

        conflict_pairs = self.detect_contradictions(facts, use_llm=use_llm)

        _report(80, "Identifying outdated and low-relevance memories...")
        if _cancelled():
            return OptimizationReport(total, dup_groups, [], [], conflict_pairs, [], 0, [], cancelled=True)

        outdated_ids, needs_review_ids = self.classify_outdated(facts, conflict_pairs=conflict_pairs, now=now_dt)

        low_relevance_ids = [
            f.id
            for f in facts
            if f.status != "archived"
            and not f.important
            and not f.exclude_from_optimization
            and f.relevance_score < self.weights.low_relevance_threshold
            and f.id not in outdated_ids
            and f.id not in needs_review_ids
        ]

        # Update fact status & link metadata non-destructively
        if persist_metadata:
            conflict_map: Dict[str, Set[str]] = {}
            for cp in conflict_pairs:
                conflict_map.setdefault(cp.fact_a_id, set()).add(cp.fact_b_id)
                conflict_map.setdefault(cp.fact_b_id, set()).add(cp.fact_a_id)

            dup_map: Dict[str, Set[str]] = {}
            for dg in dup_groups:
                for fid in dg.fact_ids:
                    dup_map.setdefault(fid, set()).update(x for x in dg.fact_ids if x != fid)

            for fact in facts:
                if fact.status == "archived":
                    continue
                fact.conflict_ids = sorted(conflict_map.get(fact.id, set()))
                fact.related_ids = sorted(set(fact.related_ids) | dup_map.get(fact.id, set()))
                if fact.id in needs_review_ids:
                    fact.status = "needs_review"
                elif fact.id in outdated_ids:
                    fact.status = "potentially_outdated"
                else:
                    fact.status = "current"
            self.store.save()

        # Build actionable recommendations
        recommendations: List[OptimizationRecommendation] = []
        fact_lookup = {f.id: f for f in facts}
        total_savings = 0

        for dg in dup_groups:
            # Skip if all secondary members are excluded
            eligible_secondaries = [
                fid for fid in dg.fact_ids
                if fid != dg.suggested_primary_id and not fact_lookup[fid].exclude_from_optimization
            ]
            if not eligible_secondaries:
                continue
            saved = sum(self._fact_size_bytes(fact_lookup[fid]) for fid in eligible_secondaries)
            total_savings += saved
            recommendations.append(
                OptimizationRecommendation(
                    id=f"rec_{uuid.uuid4().hex[:8]}",
                    action_type="merge_duplicates",
                    target_ids=[dg.suggested_primary_id] + eligible_secondaries,
                    summary=f"Merge {len(eligible_secondaries) + 1} {dg.match_type} duplicate memories ({dg.suggested_key})",
                    reason=f"Similarity {dg.similarity_score:.0%}: {dg.suggested_value[:80]}",
                    suggested_key=dg.suggested_key,
                    suggested_value=dg.suggested_value,
                    estimated_bytes_saved=saved,
                )
            )

        for cp in conflict_pairs:
            fa = fact_lookup.get(cp.fact_a_id)
            fb = fact_lookup.get(cp.fact_b_id)
            if not fa or not fb:
                continue
            recommendations.append(
                OptimizationRecommendation(
                    id=f"rec_{uuid.uuid4().hex[:8]}",
                    action_type="review_conflict",
                    target_ids=[fa.id, fb.id],
                    summary=f"Resolve conflict: '{fa.value[:40]}' vs '{fb.value[:40]}'",
                    reason=cp.reason,
                    suggested_winner_id=cp.suggested_winner_id,
                    estimated_bytes_saved=0,
                )
            )

        for fid in outdated_ids:
            f = fact_lookup.get(fid)
            if not f or f.exclude_from_optimization:
                continue
            saved = self._fact_size_bytes(f)
            total_savings += saved
            recommendations.append(
                OptimizationRecommendation(
                    id=f"rec_{uuid.uuid4().hex[:8]}",
                    action_type="archive_outdated",
                    target_ids=[fid],
                    summary=f"Archive outdated memory: {f.key}: {f.value[:50]}",
                    reason="Temporary, expired, or unused for an extended period",
                    estimated_bytes_saved=saved,
                )
            )

        for fid in low_relevance_ids:
            f = fact_lookup.get(fid)
            if not f or f.exclude_from_optimization:
                continue
            saved = self._fact_size_bytes(f)
            total_savings += saved
            recommendations.append(
                OptimizationRecommendation(
                    id=f"rec_{uuid.uuid4().hex[:8]}",
                    action_type="archive_low_relevance",
                    target_ids=[fid],
                    summary=f"Archive low-relevance memory ({f.relevance_score:.0f}/100): {f.key}",
                    reason=f"Relevance score {f.relevance_score:.1f} is below threshold {self.weights.low_relevance_threshold:.0f}",
                    estimated_bytes_saved=saved,
                )
            )

        _report(100, f"Analysis complete: {len(recommendations)} recommendations found.")
        return OptimizationReport(
            analyzed_count=total,
            duplicate_groups=dup_groups,
            outdated_ids=outdated_ids,
            needs_review_ids=needs_review_ids,
            conflict_pairs=conflict_pairs,
            low_relevance_ids=low_relevance_ids,
            estimated_savings_bytes=total_savings,
            recommendations=recommendations,
        )

    def apply_recommendations(
        self,
        recommendations: List[OptimizationRecommendation],
    ) -> OptimizationApplyResult:
        """Apply only user-approved recommendations atomically with rollback on failure."""
        approved = [r for r in recommendations if r.approved is True]
        if not approved:
            return OptimizationApplyResult(0, 0, 0, 0, 0)

        snapshot = self.store.create_snapshot()
        applied = 0
        merged = 0
        archived = 0
        conflicts_resolved = 0
        bytes_saved = 0
        errors: List[str] = []

        try:
            for rec in approved:
                if rec.action_type == "merge_duplicates" and len(rec.target_ids) >= 2:
                    primary_id = rec.target_ids[0]
                    secondary_ids = rec.target_ids[1:]
                    res = self.store.merge_facts(
                        primary_id=primary_id,
                        secondary_ids=secondary_ids,
                        merged_key=rec.suggested_key,
                        merged_value=rec.suggested_value,
                        reason="User-approved duplicate merge during optimization",
                        user_approved=True,
                        save=False,
                    )
                    if res is not None:
                        applied += 1
                        merged += len(secondary_ids)
                        bytes_saved += rec.estimated_bytes_saved

                elif rec.action_type in ("archive_outdated", "archive_low_relevance") and rec.target_ids:
                    for fid in rec.target_ids:
                        res = self.store.archive_fact(
                            fid,
                            reason=f"User-approved optimization: {rec.reason}",
                            user_approved=True,
                            save=False,
                        )
                        if res is not None:
                            applied += 1
                            archived += 1
                            bytes_saved += rec.estimated_bytes_saved

                elif rec.action_type == "review_conflict" and len(rec.target_ids) >= 2:
                    winner_id = rec.suggested_winner_id or rec.target_ids[0]
                    other_id = rec.target_ids[1] if winner_id == rec.target_ids[0] else rec.target_ids[0]
                    if self.store.resolve_conflict(
                        keep_id=winner_id,
                        other_id=other_id,
                        mode="keep_one",
                        user_approved=True,
                        save=False,
                    ):
                        applied += 1
                        conflicts_resolved += 1

            self.store.set_last_optimization_at()
            return OptimizationApplyResult(
                applied_count=applied,
                merged_count=merged,
                archived_count=archived,
                conflicts_resolved_count=conflicts_resolved,
                bytes_saved=bytes_saved,
                errors=errors,
            )
        except Exception as exc:
            logger.error("Optimization apply failed; rolling back snapshot: %s", exc)
            self.store.restore_snapshot(snapshot)
            return OptimizationApplyResult(
                applied_count=0,
                merged_count=0,
                archived_count=0,
                conflicts_resolved_count=0,
                bytes_saved=0,
                errors=[str(exc)],
                rolled_back=True,
            )
