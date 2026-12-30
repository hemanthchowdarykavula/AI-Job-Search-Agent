"""JD-aware presentation rule for the primary profile's Fidelity AI/ML work.

The master remains the factual baseline; a JD selects the framing, not new
employer-specific AI tools. Keep AI-specific work out of the older employers.
"""
from __future__ import annotations

import re

AI_EXPERIENCE_PATTERN = re.compile(
    r"(?i)(?:\bAI\b|\bML(?:-ready|ops)?\b|\bartificial intelligence\b|\bmachine learning\b|"
    r"\bgenerative AI\b|\bgenAI\b|\blarge language models?\b|\bLLMs?\b|"
    r"\bretrieval[- ]augmented generation\b|\bRAG\b|\bvector (?:stores?|search|databases?)\b|"
    r"\bembeddings?\b|\bMLOps\b|\bmodel (?:serving|inference|training)\b|"
    r"\bfeature stores?\b|\bpredictive model(?:ing|s)?\b|"
    r"\b(?:ChatGPT|Copilot|OpenAI|Claude|Cursor|LangChain|LangGraph|TensorFlow|PyTorch|MLflow|Scikit-learn)\b)"
)

# Names or specific AI implementations that need actual employer-level source
# support rather than merely a mention in the vacancy or general skills.
SPECIFIC_AI_PATTERN = re.compile(
    r"(?i)\b(?:generative AI|genAI|large language models?|LLMs?|RAG|"
    r"retrieval[- ]augmented generation|vector (?:stores?|search|databases?)|"
    r"embeddings?|model (?:serving|inference|training)|feature stores?|MLOps|"
    r"ChatGPT|Copilot|OpenAI|Claude|Cursor|LangChain|LangGraph|TensorFlow|PyTorch|MLflow|Scikit-learn)\b"
)
FINANCE = re.compile(r"(?i)\b(?:trading|trades?|market data|market datasets?|portfolio|financial|investment|risk analysis|quantitative)\b")
DATA_WORK = re.compile(r"(?i)\b(?:data|datasets?|pipelines?|transformations?|validation|ingestion|analytics|data preparation)\b")

# Distinguish actual responsibilities instead of counting repeated AI terms.
_THEMES = {
    "pipeline_development": (
        r"\b(?:python|pyspark|spark|sql|programming|coding|code|software development)\b",
        r"\b(?:etl|elt|data pipelines?|data engineer(?:ing)?|data integration|data ingestion|data processing|pipeline development)\b",
        r"\b(?:architecture|scalability|scalable|design|development)\b",
    ),
    "data_quality": (
        r"\b(?:data quality|validation|quality checks|reconciliation|data integrity|cleansing|governance)\b",
        r"\b(?:testing|debugging|troubleshooting|reliability|accuracy|quality assurance)\b",
        r"\b(?:data transformation|standardization|data standards|trusted data)\b",
    ),
    "analytics_collaboration": (
        r"\b(?:stakeholders?|business users?|requirements|collaboration|cross.functional|analytics teams?|quantitative)\b",
        r"\b(?:streaming|real.time|near.real.time|historical data|batch)\b",
        r"\b(?:analytics|reporting|business intelligence|analytical)\b",
    ),
    "ai_analytics": (
        r"\b(?:ai|ml|machine learning|artificial intelligence|generative ai|genai|llms?|rag)\b",
        r"\b(?:predictive model(?:ing|s)?|anomaly detection|risk analysis|feature engineering)\b",
    ),
}
_THEME_PATTERNS = {theme: tuple(re.compile(p, re.I) for p in patterns)
                   for theme, patterns in _THEMES.items()}


def _theme_scores(text):
    return {theme: sum(bool(p.search(text or "")) for p in patterns)
            for theme, patterns in _THEME_PATTERNS.items()}


def fidelity_ai_plan(description, master_row):
    """Return a JD-relevant, factual AI angle, or None if no connection exists."""
    if master_row.get("company") != "Fidelity Investments":
        return None
    source = [b for b in master_row.get("bullets", [])
              if AI_EXPERIENCE_PATTERN.search(b) and FINANCE.search(b) and DATA_WORK.search(b)]
    if not source:
        return None
    scores = _theme_scores(description)
    if not any(scores.values()):
        return None
    # Prefer the strongest responsibility family. A generic AI-fluency
    # sentence should not override a software-development or data-quality JD.
    # Break equal-strength ties in favor of explicit AI work when requested.
    theme = max(scores, key=lambda k: (scores[k], k == "ai_analytics" and bool(scores[k])))
    # All source bullets are read from this profile's current master. Select
    # the source whose emphasis best matches the selected responsibilities.
    selected = max(source, key=lambda b: (_theme_scores(b)[theme],
                                         sum(min(scores[k],v) for k,v in _theme_scores(b).items())))
    # Quality and stakeholder roles benefit from the second documented
    # accomplishment's transformation/validation and team-delivery focus.
    if theme in ("data_quality","analytics_collaboration"):
        selected = max(source, key=lambda b: (
            bool(re.search(r"\b(?:standardiz\w*|validation|partnered|quantitative)\b",b,re.I)),
            _theme_scores(b)[theme]))
    if theme == "pipeline_development" or theme == "ai_analytics":
        selected = max(source, key=lambda b: (
            bool(re.search(r"\b(?:AI/ML workloads|Python|PySpark|anomaly detection)\b",b,re.I)),
            _theme_scores(b)[theme]))
    # Provide a JD-specific fallback when the current source actually contains
    # the documented team-delivery/validation accomplishment. Do not alter the
    # master record itself or infer additional AI implementations.
    fallback = selected
    if "ML-ready historical and near-real-time datasets, standardizing transformation and validation workflows" in selected and "inputs used by analytical and predictive models" in selected:
        if theme == "data_quality":
            fallback = ("Standardized transformation and validation workflows for AI/ML-ready historical and "
                        "near-real-time financial datasets, improving input consistency and reliability for "
                        "analytical and predictive models.")
        elif theme == "analytics_collaboration":
            fallback = selected.replace("ML-ready historical and near-real-time datasets",
                                        "AI/ML-ready historical and near-real-time financial datasets")
    return {"theme": theme, "source_bullet": selected, "fallback_bullet": fallback, "source_bullets": source,
            "instruction": "Write one focused, JD-relevant AI/ML bullet in Fidelity only; translate the selected factual accomplishment into the JD's actual engineering duties. Do not claim the JD's AI tools unless the employer source supports them."}


def acceptable_ai_bullet(bullet, plan, master_row):
    """Permit natural source-aligned wording, reject irrelevant/unsupported AI angles."""
    if not plan or not (AI_EXPERIENCE_PATTERN.search(bullet) and FINANCE.search(bullet) and DATA_WORK.search(bullet)):
        return False
    # The dedicated bullet must explicitly describe AI/ML (not just a generic
    # mention of predictive analytics or a loosely related model).
    if not re.search(r"(?i)\b(?:AI|artificial intelligence|machine learning)\b", bullet):
        return False
    source = " ".join(master_row.get("bullets", [])).casefold()
    if any(match.group(0).casefold() not in source for match in SPECIFIC_AI_PATTERN.finditer(bullet)):
        return False
    if re.search(r"(?i)\b(?:trained|fine[- ]tuned|deployed|served)\s+(?:\w+\s+){0,3}(?:models?|LLMs?)\b|"
                 r"\b(?:developed|built|implemented|designed)\s+(?:\w+\s+){0,3}(?:AI|ML|machine learning)\s+models?\b",bullet):
        return False
    # The chosen framing must actually appear in the bullet, not only AI buzzwords.
    if not _theme_scores(bullet)[plan["theme"]]:
        return False
    return bool(re.search(r"(?i)\b(?:support\w*|downstream|for|inputs?|ready|enabl\w*)\b",bullet))


def non_ai_source_alternatives(master_row):
    """Retain documented non-AI aspects of the two existing Fidelity achievements."""
    out = []
    for b in master_row.get("bullets", []):
        if not AI_EXPERIENCE_PATTERN.search(b):
            out.append(b)
            continue
        # Source-specific reductions only; do not invent a replacement project
        # if the master is changed to describe different AI work.
        if "ML-ready historical and near-real-time datasets, standardizing transformation and validation workflows" in b and "inputs used by analytical and predictive models" in b:
            out.append(b.replace("ML-ready historical and near-real-time datasets", "historical and near-real-time datasets")
                         .replace("inputs used by analytical and predictive models", "analytics inputs"))
        elif "for downstream AI/ML workloads, supporting anomaly detection, risk analysis, and predictive modeling use cases." in b:
            out.append(b.replace("for downstream AI/ML workloads, supporting anomaly detection, risk analysis, and predictive modeling use cases.", "for downstream risk analysis."))
    return out
