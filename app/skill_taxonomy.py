"""Shared, deterministic Technical Skills taxonomy for both resume profiles.

Classify the technology itself before consulting a recognized source heading.
This changes presentation only: no new qualifications are inferred or added.
"""
from __future__ import annotations

import re

PROGRAMMING = "Programming Languages"
AWS = "Cloud Platforms (Amazon Web Services / AWS)"
AZURE = "Cloud Platforms (Microsoft Azure)"
GCP = "Cloud Platforms (Google Cloud / GCP)"
PROCESSING = "Big Data & Data Processing"
INTEGRATION = "Data Integration & Orchestration"
WAREHOUSE = "Data Warehousing & Lakehouse"
DATABASES = "Databases"
MODELING = "Data Modeling"
QUALITY = "Data Quality & Governance"
DEVOPS = "DevOps & CI/CD"
AI = "AI/ML Data Engineering"
BI = "Data Visualization & BI"
APIS = "APIs & Integration"
SECURITY = "Data Security & Compliance"
SOFTWARE = "Software Development"
TESTING = "Software Testing & Debugging"
FORMATS = "Data Formats"
SYSTEMS = "Operating Systems"
COLLABORATION = "Agile & Collaboration"
OTHER = "Other Technical Skills"

CATEGORIES = (PROGRAMMING, AWS, AZURE, GCP, PROCESSING, INTEGRATION, WAREHOUSE,
              DATABASES, MODELING, QUALITY, DEVOPS, AI, BI, APIS, SECURITY,
              SOFTWARE, TESTING, FORMATS, SYSTEMS, COLLABORATION, OTHER)

def _key(value):
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()

# Retain qualifiers in the rendered label, but do not treat the same technology at
# different claimed proficiency levels as two skills.
_QUALIFIER = re.compile(r"\s*\((?:basic|beginner|intermediate|advanced|familiarity|familiar|training|coursework|foundational|learning|limited experience)\)\s*$", re.I)

_ALIAS_GROUPS = (
    ("apache spark", "spark"), ("apache kafka", "kafka"),
    ("apache airflow", "airflow"), ("apache flink", "flink"),
    ("aws", "amazon web services", "amazon web services (aws)"),
    ("azure", "microsoft azure"), ("gcp", "google cloud", "google cloud platform", "google cloud platform (gcp)"),
    ("aws glue", "glue"), ("aws glue data catalog", "glue data catalog"),
    ("amazon s3", "aws s3", "s3"), ("amazon emr", "aws emr", "emr"),
    ("amazon redshift", "aws redshift", "redshift"),
    ("aws lambda", "amazon lambda", "lambda"), ("amazon kinesis", "aws kinesis", "kinesis"),
    ("azure data factory", "data factory", "adf", "azure data factory (adf)"),
    ("adls gen2", "adls", "azure data lake storage", "azure data lake storage gen2", "azure data lake storage gen2 (adls gen2)"),
    ("azure synapse analytics", "azure synapse", "synapse analytics", "synapse"),
    ("azure event hubs", "azure event hub", "event hub", "event hubs"),
    ("microsoft purview", "azure purview", "purview"),
    ("power bi", "powerbi"), ("kubernetes", "k8s"),
    ("postgresql", "postgres"), ("microsoft sql server", "sql server", "ms sql server", "mssql"),
    ("change data capture", "cdc", "change data capture (cdc)"),
    ("slowly changing dimensions (scd type 2)", "scd2", "scd type 2", "scd type ii", "scd type-2", "slowly changing dimensions type 2"),
    ("slowly changing dimensions", "scd", "slowly changing dimensions (scd)"),
)
_ALIASES = {alias: group[0] for group in _ALIAS_GROUPS for alias in group}

def skill_key(value):
    key = _key(_QUALIFIER.sub("", str(value or "")))
    return _ALIASES.get(key, key)

# Old master, inventory and model headings are not output headings.
_HEADING_ALIASES = {
    PROGRAMMING: ("programming", "languages", "coding", "programming & data formats", "programming & scripting", "programming and scripting", "query languages"),
    AWS: ("aws", "amazon web services", "cloud platforms (aws)", "aws cloud"),
    AZURE: ("azure", "microsoft azure", "cloud platforms (azure)", "azure cloud"),
    GCP: ("gcp", "google cloud", "google cloud platform", "cloud platforms (gcp)"),
    PROCESSING: ("big data", "big data & streaming", "distributed processing & streaming", "streaming", "data processing", "data engineering", "big data technologies", "distributed computing"),
    INTEGRATION: ("etl", "etl/elt", "etl & elt", "etl/elt & integration", "etl/elt & orchestration", "data integration", "data integration & etl", "data transformation, orchestration & testing", "orchestration"),
    WAREHOUSE: ("data warehousing", "warehouse", "data warehouse", "lakehouse", "data lakes & warehousing", "databases & warehousing", "data warehousing & lakehouse"),
    DATABASES: ("database", "database technologies", "relational databases"),
    MODELING: ("data modelling", "modeling", "data modeling & architecture"),
    QUALITY: ("data quality", "governance", "data governance", "data quality & testing"),
    DEVOPS: ("devops", "ci/cd", "version control", "development tools", "devops & tools"),
    AI: ("ai/ml", "machine learning", "generative ai", "artificial intelligence", "ai & ml"),
    BI: ("visualization", "bi", "reporting", "business intelligence", "visualization & reporting"),
    APIS: ("apis", "api integration", "rest apis", "web services"),
    SECURITY: ("security", "compliance", "data security"),
    SOFTWARE: ("software engineering", "software development & frameworks", "frameworks", "application development"),
    TESTING: ("testing", "quality assurance", "software testing"),
    FORMATS: ("file formats", "data types & formats"),
    SYSTEMS: ("os", "operating system"),
    COLLABORATION: ("agile", "collaboration", "project management"),
    OTHER: ("other", "technical skills", "tools"),
}
_HEADINGS = {_key(name): cat for cat in CATEGORIES for name in (cat, *_HEADING_ALIASES.get(cat, ()))}

def canonical_category(heading):
    return _HEADINGS.get(_key(heading).rstrip(":"))

# Specific families come before generic/vendor rules. E.g. Azure DevOps is CI/CD,
# SQL Server is a database, Spark SQL is distributed processing, and Snowflake
# Schema is modeling rather than the Snowflake warehouse.
_RULES = tuple((cat, re.compile(pattern, re.I)) for cat, pattern in (
    (DEVOPS, r"^(?:azure devops|github(?: actions)?|gitlab(?: ci/cd)?|git|jenkins|terraform|docker(?: compose)?|kubernetes|helm|ansible|pulumi|jfrog(?: artifactory)?|artifactory|ci/cd|continuous integration(?: and continuous delivery)?|continuous delivery|continuous deployment|infrastructure as code(?: \(iac\))?|iac|version control|devops)(?:\b|$)"),
    (MODELING, r"\b(?:dimensional model(?:ing|ling)?|star schema|snowflake schema|slowly changing dimensions?|scd(?:\s*type)?\s*[12]|scd|data model(?:ing|ling)?|relational model(?:ing|ling)?|er modeling|entity.relationship modeling|data vault|fact and dimension tables)\b"),
    (AI, r"\b(?:ai/ml|ml.ready|machine learning|generative ai|genai|large language models?|llms?|langchain|langgraph|rag|retrieval.augmented generation|openai|chatgpt|copilot|gemini api|vertex ai|scikit.learn|tensorflow|pytorch|mlflow|feature engineering|feature store|predictive modeling|anomaly detection|data quality for ml|vector databases?)\b"),
    (BI, r"^(?:power bi|tableau|looker(?: studio)?|qlik(?: sense)?|quick ?sight|amazon quicksight|excel|microsoft excel|ssrs|dashboards?|data visualization|business intelligence|reporting)(?:\b|$)"),
    (SECURITY, r"\b(?:hipaa|phi|pii|gdpr|soc 2|pci.dss|data security|data privacy|access control|rbac|encryption|masking|tokenization|oauth2?|jwt|iam|identity and access management|network security)\b"),
    (TESTING, r"\b(?:pytest|unittest|junit|selenium|unit test(?:ing|s)?|integration test(?:ing|s)?|software test(?:ing|s)?|test automation|debugging|troubleshooting|regression testing|performance testing|postman)\b"),
    (QUALITY, r"\b(?:data quality|data validation|data reconciliation|data profiling|data cleansing|data lineage|data governance|data catalog(?:ing)?|great expectations|collibra|alation|microsoft purview|unity catalog|data observability|data integrity|data stewardship|data contracts?)\b"),
    (APIS, r"\b(?:rest(?:ful)? apis?|webhooks?|graphql|soap(?: api| web services)?|fastapi|flask|django(?: rest framework)?|api design|api integration|api development|microservices|web services|grpc|json-rpc)\b"),
    (AWS, r"^(?:aws\b|amazon\b|aws glue data catalog|s3\b|emr\b|redshift\b|lambda\b|kinesis\b|dynamodb\b|athena\b|cloudwatch\b|step functions\b|ecs\b|eks\b|sagemaker\b)"),
    (AZURE, r"^(?:azure\b|microsoft azure\b|adls(?: gen2)?\b|synapse\b|data factory\b|event hubs?\b|cosmos db\b)"),
    (GCP, r"^(?:gcp\b|google cloud\b|google bigquery\b|bigquery\b|dataflow\b|dataproc\b|pub/sub\b|cloud run\b|gcs\b|cloud storage\b|cloud composer\b|alloydb\b|gke\b)"),
    (WAREHOUSE, r"\b(?:snowflake|data warehous(?:e|ing)|lakehouse|medallion architecture|delta lake|apache iceberg|iceberg|apache hudi|data lakes?|teradata)\b"),
    (DATABASES, r"^(?:microsoft sql server|sql server|oracle(?: database)?|postgresql|mysql|mongodb|redis|cassandra|mariadb|sqlite|db2|elasticsearch|opensearch|relational databases|nosql databases|rdbms|nosql)(?:\b|$)"),
    (PROCESSING, r"\b(?:apache spark|spark|pyspark|spark sql|spark structured streaming|spark streaming|structured streaming|stream processing|streaming data|apache kafka|kafka|kafka streams|apache flink|apache beam|databricks|hadoop|hive|mapreduce|trino|presto|pandas|numpy|dask|polars|distributed (?:data )?processing|big data|batch processing|real.time processing|streaming pipelines?|spark performance tuning|dataframes?)\b"),
    (INTEGRATION, r"\b(?:etl|elt|data integration|data ingestion|pipeline design|data pipelines?|data transformation|orchestration|apache airflow|dbt|dagster|prefect|informatica|ssis|talend|fivetran|airbyte|matillion|change data capture|incremental loads?|source.to.target mapping|scheduling|data migration)\b"),
    (SOFTWARE, r"\b(?:spring boot|spring framework|\.net|asp\.net|node\.js|react|angular|vue\.js|software development|application development|software design|object.oriented programming|design patterns|data structures|algorithms|sdlc|software development life cycle|full.stack development)\b|^\.net(?:$|\s)"),
    (PROGRAMMING, r"^(?:python|sql|scala|java|javascript|typescript|golang|go|rust|ruby|perl|bash|shell(?: scripting)?|powershell|t-sql|pl/sql|kotlin|swift|php|r|c\+\+|c#|c)(?:$|\s+\((?:basic|advanced|intermediate)\)$|\s+(?:programming|scripting|development|queries|querying)$)"),
    (FORMATS, r"^(?:json|xml|csv|parquet|orc|avro|protobuf|yaml|tsv|data formats|file formats)(?:\b|$)"),
    (SYSTEMS, r"^(?:linux|unix|windows|macos|ubuntu|red hat|operating systems)(?:\b|$)"),
    (COLLABORATION, r"\b(?:agile|scrum|kanban|jira|confluence|technical documentation|requirements gathering|stakeholder collaboration|cross.functional collaboration|project planning)\b"),
))

def classify_skill(value, fallback=None, master_category=None):
    label = skill_key(value)
    # Vendor-specific catalog products belong with their other cloud services.
    if label == "aws glue data catalog":
        return AWS
    for category, pattern in _RULES:
        if pattern.search(label):
            return category
    return canonical_category(master_category) or canonical_category(fallback) or OTHER

def _individual_labels(value):
    # Some model responses mistakenly join separate skills into one array item.
    # Split only at top level; preserve aliases/qualifiers in parentheses and
    # conventional terms such as CI/CD, ETL/ELT and AI/ML.
    depth = 0
    start = 0
    parts = []
    for match in re.finditer(r"[()]|[,;]|\s+/\s+", value):
        token = match.group()
        if token == "(":
            depth += 1
        elif token == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            parts.append(value[start:match.start()].strip())
            start = match.end()
    parts.append(value[start:].strip())
    # Only split recognized technical terms; do not alter a specific descriptive
    # qualification that happens to contain punctuation.
    if len(parts) > 1 and all(part and classify_skill(part) != OTHER for part in parts):
        return parts
    return [value]


def regroup_skills(skills, master_skills=None, *, label_normalizer=None):
    """Keep exactly the provided skill set, with equivalent aliases deduplicated.

    Stable ordering preserves relevance rankings, and unknown skills use a
    recognized master heading/fallback instead of arbitrary model headings.
    """
    known = {}
    for category, values in (master_skills or {}).items():
        for value in values:
            known.setdefault(skill_key(value), category)
    selected = {}
    for category, values in (skills or {}).items():
        if not isinstance(values, (tuple, list)):
            continue
        for value in values:
            if not isinstance(value, str) or not value.strip():
                continue
            for individual in _individual_labels(value):
                label = re.sub(r"\s+", " ", individual).strip()
                if label_normalizer:
                    label = label_normalizer(label)
                key = skill_key(label)
                target = classify_skill(label, category, known.get(key))
                # Never erase an explicit limited-proficiency qualifier when aliases
                # are repeated. Otherwise preserve the first representation.
                if key not in selected or (_QUALIFIER.search(label) and not _QUALIFIER.search(selected[key][1])):
                    selected[key] = (target, label)
    result = {}
    for category, label in selected.values():
        result.setdefault(category, []).append(label)
    return result
