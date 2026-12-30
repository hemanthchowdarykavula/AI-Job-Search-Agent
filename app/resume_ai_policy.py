"""Shared JD-aware AI/ML experience policy for each profile's current employer.

A normal technical JD gets one relevant AI accomplishment when established by
the current role. Explicit AI JDs may use additional distinct relevant source
accomplishments. The job description does not establish new employment facts.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

AI_EXPERIENCE_PATTERN = re.compile(
    r"(?i)(?:\bAI\b|\bML(?:-ready|ops)?\b|\bartificial intelligence\b|\bmachine learning\b|"
    r"\bgenerative AI\b|\bgenAI\b|\blarge language models?\b|\bLLMs?\b|"
    r"\bretrieval[- ]augmented generation\b|\bRAG\b|\bvector (?:stores?|search|databases?)\b|"
    r"\bembeddings?\b|\bMLOps\b|\bmodel (?:serving|inference|training)\b|"
    r"\bfeature stores?\b|\bpredictive model(?:ing|s)?\b|\bdeep learning\b|\bprompt engineering\b|\bLLMOps\b|\bagentic workflows?\b|"
    r"\b(?:ChatGPT|Copilot|OpenAI|Claude|Cursor|LangChain|LangGraph|TensorFlow|PyTorch|MLflow|Scikit-learn|Gemini|SageMaker|Bedrock)\b)"
)
SPECIFIC_AI_PATTERN = re.compile(
    r"(?i)\b(?:generative AI|genAI|large language models?|LLMs?|RAG|"
    r"retrieval[- ]augmented generation|vector (?:stores?|search|databases?)|"
    r"embeddings?|model (?:serving|inference|training)|feature stores?|MLOps|deep learning|prompt engineering|LLMOps|agentic workflows?|"
    r"ChatGPT|Copilot|OpenAI|Claude|Cursor|LangChain|LangGraph|TensorFlow|PyTorch|MLflow|Scikit-learn|Gemini|SageMaker|Bedrock)\b"
)
_GENERIC_AI = re.compile(r"(?i)\b(?:AI|ML|artificial intelligence|machine learning|genAI|generative AI|LLMs?|large language models?)\b")
FINANCE = re.compile(r"(?i)\b(?:trading|trades?|market data|market datasets?|portfolio|financial|investment|risk analysis|quantitative)\b")
DATA_WORK = re.compile(r"(?i)\b(?:data|datasets?|pipelines?|transformations?|validation|ingestion|analytics|data preparation|documentation|troubleshooting|SQL|software|applications?|workflows?)\b")
_THEMES = {
    "pipeline_development": (
        r"\b(?:python|pyspark|spark|sql|programming|coding|code|software development)\b",
        r"\b(?:etl|elt|data pipelines?|data engineer(?:ing)?|data integration|data ingestion|data processing|pipeline development)\b",
        r"\b(?:architecture|scalability|scalable|design|development)\b",
    ),
    "data_quality": (
        r"\b(?:data quality|validation|quality checks|reconciliation|data integrity|cleansing|governance)\b",
        r"\b(?:testing|debugging|troubleshooting|reliability|accuracy|quality assurance|failure investigation)\b",
        r"\b(?:data transformation|standardization|data standards|trusted data)\b",
    ),
    "analytics_collaboration": (
        r"\b(?:stakeholders?|business users?|requirements|collaboration|cross.functional|analytics teams?|quantitative|human review)\b",
        r"\b(?:streaming|real.time|near.real.time|historical data|batch)\b",
        r"\b(?:analytics|reporting|business intelligence|analytical)\b",
    ),
    "ai_analytics": (
        r"\b(?:ai|ml|machine learning|artificial intelligence|generative ai|genai|llms?|rag|langchain|langgraph|openai|embeddings?|vector search|mlops|chatgpt|copilot)\b",
        r"\b(?:predictive model(?:ing|s)?|anomaly detection|risk analysis|feature engineering)\b",
    ),
}
_THEME_PATTERNS = {theme: tuple(re.compile(p, re.I) for p in patterns)
                   for theme, patterns in _THEMES.items()}
_STOP = set("a an the of to for and or in on with using by as from is are that this which through".split())


def _theme_scores(text):
    return {theme: sum(bool(p.search(text or "")) for p in patterns)
            for theme, patterns in _THEME_PATTERNS.items()}


def _words(text):
    return set(re.findall(r"[a-z0-9]+", (text or "").casefold())) - _STOP


def _similarity(a,b):
    x,y=_words(a),_words(b)
    return len(x&y)/max(1,len(x|y))


def _same(a,b):
    a=" ".join(re.findall(r"[a-z0-9]+",a.casefold()))
    b=" ".join(re.findall(r"[a-z0-9]+",b.casefold()))
    return a==b or (_similarity(a,b)>=.87 and SequenceMatcher(None,a,b,autojunk=False).ratio()>=.81)


def _specific(text):
    aliases={"retrieval augmented generation":"rag","retrieval-augmented generation":"rag",
             "large language model":"llm","large language models":"llm","llms":"llm",
             "genai":"generative ai"}
    return {aliases.get(m.group(0).casefold(),m.group(0).casefold())
            for m in SPECIFIC_AI_PATTERN.finditer(text or "")}


def _fallback(source, theme, primary):
    if primary and "ML-ready historical and near-real-time datasets, standardizing transformation and validation workflows" in source and "inputs used by analytical and predictive models" in source:
        if theme=="data_quality":
            return ("Standardized transformation and validation workflows for AI/ML-ready historical and "
                    "near-real-time financial datasets, improving input consistency and reliability for analytical and predictive models.")
        return source.replace("ML-ready historical and near-real-time datasets",
                              "AI/ML-ready historical and near-real-time financial datasets")
    return source


def current_role_ai_plan(description, master_row, *, primary=False):
    """Select distinct, directly useful AI achievements from this employer."""
    source=[(i,b) for i,b in enumerate(master_row.get("bullets",[]))
            if AI_EXPERIENCE_PATTERN.search(b) and DATA_WORK.search(b)
            and (not primary or FINANCE.search(b))]
    if not source:
        return None
    scores=_theme_scores(description)
    explicit=bool(AI_EXPERIENCE_PATTERN.search(description or ""))
    if not any(scores.values()) and not explicit:
        return None
    if explicit and not scores["ai_analytics"]:
        scores["ai_analytics"]=1
    theme=max(scores,key=lambda k:(scores[k],k=="ai_analytics" and bool(scores[k])))
    jd_specific=_specific(description)
    def rank(row):
        _,b=row
        family=_theme_scores(b)
        bonus=0
        if primary:
            if theme in ("data_quality","analytics_collaboration"):
                bonus=bool(re.search(r"\b(?:standardiz\w*|validation|partnered|quantitative)\b",b,re.I))
            else:
                bonus=bool(re.search(r"\b(?:AI/ML workloads|Python|PySpark|anomaly detection)\b",b,re.I))
        return (len(jd_specific&_specific(b)),bonus,family[theme],
                sum(min(scores[k],v) for k,v in family.items()),len(_words(b)&_words(description)))
    ordered=sorted(source,key=rank,reverse=True)
    # A generic explicit AI requirement permits distinct relevant AI work;
    # named AI tools alone select the matching accomplishments and any other
    # independently related responsibility. No arbitrary cap of two.
    selected=[ordered[0]]
    if explicit:
        generic=bool(_GENERIC_AI.search(description or ""))
        for row in ordered[1:]:
            if any(_same(row[1],x[1]) for x in selected):
                continue
            family=_theme_scores(row[1])
            linked=any(scores[k] and family[k] for k in scores if k!="ai_analytics")
            if generic or jd_specific&_specific(row[1]) or linked:
                selected.append(row)
    items=[]
    for index,b in selected:
        family=_theme_scores(b)
        item_theme=theme if family[theme] else max(scores,key=lambda k:(bool(family[k] and scores[k]),family[k],scores[k]))
        items.append({"source_index":index,"source_bullet":b,
                      "fallback_bullet":_fallback(b,item_theme,primary),"theme":item_theme})
    return {"company":master_row.get("company"),"primary":primary,"theme":theme,
            "source_bullet":items[0]["source_bullet"],"fallback_bullet":items[0]["fallback_bullet"],
            "source_bullets":[b for _,b in source],"items":items,
            "explicit_ai_in_jd":explicit,"max_ai_bullets":len(items),
            "instruction":("Use one JD-relevant AI achievement for a normal technical JD. For explicit AI requirements, use the distinct selected relevant achievements as needed, not repeated keywords. AI project work belongs only in this candidate's current employer; never add JD-only employer tools.")}


def fidelity_ai_plan(description, master_row):
    if master_row.get("company")!="Fidelity Investments":
        return None
    return current_role_ai_plan(description,master_row,primary=True)


def acceptable_ai_bullet(bullet,plan,master_row):
    if not plan or not (AI_EXPERIENCE_PATTERN.search(bullet) and DATA_WORK.search(bullet)):
        return False
    primary=plan.get("primary",master_row.get("company")=="Fidelity Investments")
    if primary and not FINANCE.search(bullet):
        return False
    if primary and not re.search(r"(?i)\b(?:AI|artificial intelligence|machine learning)\b",bullet):
        return False
    source=" ".join(master_row.get("bullets",[]))
    if _specific(bullet)-_specific(source):
        return False
    # Do not turn AI-data support into model development. A different current
    # employer may genuinely have such experience, so check that role's source.
    model_claim=r"(?i)\b(?:trained|fine[- ]tuned|deployed|served)\s+(?:\w+\s+){0,3}(?:models?|LLMs?)\b|\b(?:developed|built|implemented|designed)\s+(?:\w+\s+){0,3}(?:AI|ML|machine learning)\s+models?\b"
    if re.search(model_claim,bullet) and not re.search(model_claim,source):
        return False
    if not _theme_scores(bullet)[plan["theme"]]:
        return False
    return bool(re.search(r"(?i)\b(?:support\w*|downstream|for|inputs?|ready|enabl\w*|assist\w*|retrieve|troubleshoot\w*)\b",bullet))


def non_ai_reduction(b):
    """Remove only the AI-specific framing of known source accomplishments."""
    if not AI_EXPERIENCE_PATTERN.search(b):
        return b
    if "ML-ready historical and near-real-time datasets, standardizing transformation and validation workflows" in b and "inputs used by analytical and predictive models" in b:
        return b.replace("ML-ready historical and near-real-time datasets","historical and near-real-time datasets").replace("inputs used by analytical and predictive models","analytics inputs")
    if "for downstream AI/ML workloads, supporting anomaly detection, risk analysis, and predictive modeling use cases." in b:
        return b.replace("for downstream AI/ML workloads, supporting anomaly detection, risk analysis, and predictive modeling use cases.","for downstream risk analysis.")
    low=" ".join(b.casefold().split())
    if "retrieve relevant pipeline documentation for sql review and troubleshooting" in low:
        return "Supported SQL review and troubleshooting by retrieving relevant pipeline documentation."
    if all(x in low for x in ("document retrieval","human review","pipeline failure investigation and data quality analysis")):
        return "Supported pipeline failure investigation and data quality analysis through document retrieval and human review."
    return None


def non_ai_source_alternatives(master_row):
    return [x for b in master_row.get("bullets",[]) if (x:=non_ai_reduction(b))]


def enforce_current_ai_bullets(bullets,master_row,description,*,primary=False,positioned=False):
    """Enforce the same rule for either profile, preserving role length and metrics.

    The secondary writer retains exact source positions; the primary writer
    can rank/reorder source-backed achievements. No profile's facts are shared.
    """
    from app.ats_audit import _metric_tokens
    plan=current_role_ai_plan(description,master_row,primary=primary)
    result=list(bullets)
    if not plan or not result:
        return result
    source=master_row["bullets"]
    items=plan["items"]
    # Prefer actual validated rewrites of each selected source; otherwise use
    # the relevant factual source bullet. Never create a new AI project/metric.
    if positioned:
        selected={item["source_index"]:item for item in items}
        for i,b in enumerate(result):
            old=source[i]
            item=selected.get(i)
            if item:
                if _metric_tokens(old):
                    result[i]=old
                    continue
                if not acceptable_ai_bullet(b,{**plan,**item},master_row) or _similarity(old,b)<.15:
                    result[i]=item["fallback_bullet"]
            elif AI_EXPERIENCE_PATTERN.search(b):
                reduced=non_ai_reduction(old)
                if reduced and not _metric_tokens(old):
                    result[i]=reduced
                elif not AI_EXPERIENCE_PATTERN.search(old):
                    result[i]=old
                # If a future source contains an unrecognized AI project,
                # retain its truthful text rather than manufacture a substitute.
        return result
    chosen=set()
    for item in items:
        item_plan={**plan,**item}
        old=item["source_bullet"]
        candidates=[i for i,b in enumerate(result) if i not in chosen
                    and acceptable_ai_bullet(b,item_plan,master_row)
                    and _similarity(b,old)>=.15
                    and not any(_same(b,result[j]) for j in chosen)]
        if candidates:
            index=max(candidates,key=lambda i:(_similarity(result[i],old),
                                               len(_words(result[i])&_words(description))))
        else:
            eligible=[i for i,b in enumerate(result) if i not in chosen and not _metric_tokens(b)]
            if not eligible:
                return enforce_current_ai_bullets(source,master_row,description,primary=primary,positioned=True)
            # Do not consume a different selected source's slot if possible.
            other=[x["source_bullet"] for x in items if x is not item]
            index=max(eligible,key=lambda i:(
                _similarity(result[i],old)-max((_similarity(result[i],b) for b in other),default=0),
                bool(AI_EXPERIENCE_PATTERN.search(result[i])),
                -len(_words(result[i])&_words(description))))
            result[index]=item["fallback_bullet"]
        chosen.add(index)
    alternatives=non_ai_source_alternatives(master_row)
    for i,b in enumerate(list(result)):
        if i in chosen or not AI_EXPERIENCE_PATTERN.search(b):
            continue
        available=[x for x in alternatives if not AI_EXPERIENCE_PATTERN.search(x)
                   and not any(_same(x,y) for j,y in enumerate(result) if i!=j)]
        if not available:
            return enforce_current_ai_bullets(source,master_row,description,primary=primary,positioned=True)
        result[i]=max(available,key=lambda x:(_similarity(b,x),len(_words(x)&_words(description))))
    return result
