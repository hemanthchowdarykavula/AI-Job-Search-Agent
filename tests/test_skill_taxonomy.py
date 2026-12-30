import tempfile
import unittest
from app import skill_taxonomy as taxonomy
from app import declared_skills as registry


class SkillTaxonomyTests(unittest.TestCase):
    def test_misleading_headings_are_overruled_by_actual_skill(self):
        raw = {"Cloud": ["Python", "SQL Server", "Spark SQL", "Azure DevOps",
                         "Azure Data Factory", "AWS Glue", "Google BigQuery"],
               "Programming Languages": ["Power BI", "Snowflake", "Apache Kafka",
                                         "JSON", "Dimensional Modeling", "Great Expectations"]}
        grouped = taxonomy.regroup_skills(raw, {"Cloud": ["Python", "SQL Server"]})
        expected = {
            taxonomy.PROGRAMMING: ["Python"],
            taxonomy.DATABASES: ["SQL Server"],
            taxonomy.PROCESSING: ["Spark SQL", "Apache Kafka"],
            taxonomy.DEVOPS: ["Azure DevOps"],
            taxonomy.AZURE: ["Azure Data Factory"],
            taxonomy.AWS: ["AWS Glue"],
            taxonomy.GCP: ["Google BigQuery"],
            taxonomy.BI: ["Power BI"],
            taxonomy.WAREHOUSE: ["Snowflake"],
            taxonomy.FORMATS: ["JSON"],
            taxonomy.MODELING: ["Dimensional Modeling"],
            taxonomy.QUALITY: ["Great Expectations"],
        }
        self.assertEqual(grouped, expected)

    def test_aliases_deduplicate_and_qualifiers_survive(self):
        raw = {"Programming": ["Scala", "SQL", "C++", "C#"],
               "Other": ["Scala (Basic)", "Spark", "Apache Spark", "PySpark",
                         "ADF", "Azure Data Factory", "Power BI", "powerbi"]}
        grouped = taxonomy.regroup_skills(raw)
        self.assertEqual(grouped[taxonomy.PROGRAMMING], ["Scala (Basic)", "SQL", "C++", "C#"])
        self.assertEqual(grouped[taxonomy.PROCESSING], ["Spark", "PySpark"])
        self.assertEqual(grouped[taxonomy.AZURE], ["ADF"])
        self.assertEqual(grouped[taxonomy.BI], ["Power BI"])
        self.assertEqual(taxonomy.regroup_skills(grouped), grouped)

    def test_recognized_fallback_for_unfamiliar_technologies(self):
        self.assertEqual(taxonomy.regroup_skills({"Random AI Heading": ["Novel Tool X"]}),
                         {taxonomy.OTHER: ["Novel Tool X"]})
        self.assertEqual(taxonomy.regroup_skills({"Random Heading": ["Novel Tool X"]},
                         {"DevOps": ["Novel Tool X"]}), {taxonomy.DEVOPS: ["Novel Tool X"]})

    def test_bulk_inventory_classifies_each_skill_and_only_uses_relevant_entries(self):
        with tempfile.TemporaryDirectory() as state:
            rows = registry.save("primary", "Cloud", ["Python", "Kubernetes", "Apache Kafka",
                     "Kafka", "Snowflake", "Tableau"], attested=True, state_dir=state)
            self.assertEqual({r["value"]: r["category"] for r in rows}, {
                "Python": taxonomy.PROGRAMMING, "Kubernetes": taxonomy.DEVOPS,
                "Apache Kafka": taxonomy.PROCESSING, "Snowflake": taxonomy.WAREHOUSE,
                "Tableau": taxonomy.BI,
            })
            out = registry.overlay({"skills": {}, "experience": []}, "Kafka Python",
                                   "primary", lambda term, jd: term.replace("Apache ", "") in jd,
                                   state_dir=state)
            self.assertEqual(out["skills"], {taxonomy.PROGRAMMING: ["Python"],
                                             taxonomy.PROCESSING: ["Apache Kafka"]})
            self.assertEqual(registry.read("profile2", state), [])

    def test_secondary_profile_uses_shared_groups(self):
        from app.profile2_resume import _tailored_skills, _reconcile_skills
        base = {"summary": "Implemented data validation.", "skills": {
            "Programming": ["Python", "Scala (Basic)", "Apache Spark"],
            "Cloud": ["Power BI", "Snowflake", "Azure Data Factory"]},
            "experience": [{"bullets": ["Implemented data validation."], "environment": ""}]}
        result = _tailored_skills(base, ["Python"])
        self.assertEqual(result[taxonomy.PROGRAMMING], ["Python", "Scala (Basic)"])
        self.assertEqual(result[taxonomy.PROCESSING], ["Apache Spark"])
        self.assertEqual(result[taxonomy.BI], ["Power BI"])
        self.assertEqual(result[taxonomy.WAREHOUSE], ["Snowflake"])
        result = _reconcile_skills(base, ["data validation"], {"Programming": ["data validation"]},
                                   [["Implemented data validation."]])
        self.assertIn("data validation", result[taxonomy.QUALITY])
        self.assertNotIn("data validation", result[taxonomy.PROGRAMMING])

    def test_combined_labels_are_split_without_breaking_known_compounds(self):
        raw = {"Other": ["Python, SQL Server", "Snowflake / Apache Spark",
                         "CI/CD", "ETL/ELT", "Scala (Basic)", "Spring Boot"]}
        grouped = taxonomy.regroup_skills(raw)
        self.assertEqual(grouped[taxonomy.PROGRAMMING], ["Python", "Scala (Basic)"])
        self.assertEqual(grouped[taxonomy.DATABASES], ["SQL Server"])
        self.assertEqual(grouped[taxonomy.WAREHOUSE], ["Snowflake"])
        self.assertEqual(grouped[taxonomy.PROCESSING], ["Apache Spark"])
        self.assertEqual(grouped[taxonomy.DEVOPS], ["CI/CD"])
        self.assertEqual(grouped[taxonomy.INTEGRATION], ["ETL/ELT"])
        self.assertEqual(grouped[taxonomy.SOFTWARE], ["Spring Boot"])

    def test_common_ambiguous_technologies(self):
        cases = {"Snowflake Schema": taxonomy.MODELING, "Azure SQL Database": taxonomy.AZURE,
                 "AWS Glue Data Catalog": taxonomy.AWS, "Microsoft Purview": taxonomy.QUALITY,
                 "Apache Iceberg": taxonomy.WAREHOUSE, "Change Data Capture (CDC)": taxonomy.INTEGRATION,
                 "pytest": taxonomy.TESTING, "HIPAA": taxonomy.SECURITY, "REST APIs": taxonomy.APIS,
                 "PowerShell": taxonomy.PROGRAMMING, "Azure OpenAI": taxonomy.AI, "Parquet": taxonomy.FORMATS,
                 "AWS Lambda": taxonomy.AWS, "Linux": taxonomy.SYSTEMS, "Jira": taxonomy.COLLABORATION,
                 "GenAI": taxonomy.AI, "dbt": taxonomy.INTEGRATION, "Pandas": taxonomy.PROCESSING}
        for label, expected in cases.items():
            with self.subTest(label=label):
                self.assertEqual(taxonomy.classify_skill(label), expected)
