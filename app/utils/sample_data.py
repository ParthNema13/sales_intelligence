"""Clearly-labelled FICTIONAL sample data for testing research before company
configuration and customer management exist. Domains use the reserved .example TLD."""
from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.research.repository import next_reference
from app.utils.time import utcnow

INSIGHTHUB = {
    "name": "InsightHub Analytics",
    "description": "Self-service analytics and dashboards for business teams.",
    "problems_solved": ["Reporting is assembled manually from spreadsheets",
                        "Leadership lacks a single trusted view of KPIs"],
    "key_features": ["Self-service dashboards", "Scheduled reports", "Role-based access control",
                     "SSO and SAML", "Audit logs", "Multi-region data residency", "API access"],
    "target_use_cases": ["Executive KPI dashboards", "Sales performance reporting",
                         "Operational reporting", "Customer behavior analytics"],
    "competitive_advantages": ["Setup in days, not months"],
    "integrations": ["Salesforce", "HubSpot", "Snowflake", "BigQuery", "PostgreSQL", "Google Sheets"],
}
PIPELINEIQ = {
    "name": "PipelineIQ Data Orchestration",
    "description": "Managed data pipelines with monitoring and quality checks.",
    "problems_solved": ["Unreliable data pipelines", "Data siloed across disconnected systems"],
    "key_features": ["Managed ETL connectors", "Pipeline monitoring and alerting", "Data quality checks",
                     "Schema change detection", "Role-based access control", "Multi-region deployment"],
    "target_use_cases": ["Data warehouse ingestion", "Data engineering workflow automation",
                         "Multi-system data synchronization"],
    "competitive_advantages": ["Alerts before downstream reports break"],
    "integrations": ["Snowflake", "BigQuery", "PostgreSQL", "Kafka", "Airflow", "AWS S3"],
}
_CONNECTORS_STARTER = ["Google Sheets connector", "PostgreSQL connector"]
_CONNECTORS_PRO = _CONNECTORS_STARTER + ["Salesforce connector", "HubSpot connector", "Snowflake connector", "BigQuery connector"]

SAMPLE_COMPANY = {
    "products": [INSIGHTHUB, PIPELINEIQ],
    "subscription_plans": [
        {"name": "Starter", "price": 199, "currency": "USD", "billing_frequency": "monthly",
         "included_features": ["Self-service dashboards", "Scheduled reports", "Email support"] + _CONNECTORS_STARTER,
         "usage_limits": {"max_users": 10, "max_data_sources": 5}, "min_employees": 1, "max_employees": 50,
         "intended_customer_size": "Small teams", "ideal_use_cases": ["Basic reporting"],
         "upgrade_conditions": "More than 10 users or more than 5 data sources",
         "included_products": ["InsightHub Analytics"]},
        {"name": "Professional", "price": 899, "currency": "USD", "billing_frequency": "monthly",
         "included_features": ["Self-service dashboards", "Scheduled reports", "Role-based access control", "API access",
                               "Managed ETL connectors", "Pipeline monitoring and alerting", "Data quality checks",
                               "Priority support"] + _CONNECTORS_PRO,
         "usage_limits": {"max_users": 200, "max_data_sources": 30}, "min_employees": 51, "max_employees": 1000,
         "intended_customer_size": "Growing businesses", "ideal_use_cases": ["Cross-team reporting", "Data pipelines"],
         "upgrade_conditions": "Need for SSO, audit logs or multi-region deployment",
         "included_products": []},
        {"name": "Enterprise", "price": 3999, "currency": "USD", "billing_frequency": "monthly",
         "included_features": ["Self-service dashboards", "Scheduled reports", "Role-based access control", "API access",
                               "Managed ETL connectors", "Pipeline monitoring and alerting", "Data quality checks",
                               "SSO and SAML", "Audit logs", "Multi-region data residency", "Dedicated support and SLA",
                               "Kafka connector", "AWS S3 connector"] + _CONNECTORS_PRO,
         "usage_limits": {}, "min_employees": 1001, "max_employees": None,
         "intended_customer_size": "Large organizations", "ideal_use_cases": ["Governed, multi-region analytics"],
         "upgrade_conditions": "", "included_products": []},
    ],
    "icp": {
        "target_industries": ["Software", "E-commerce", "Logistics", "Financial Services", "Healthcare"],
        "min_employees": 10, "max_employees": 10000,
        "target_regions": ["North America", "Europe", "India"],
        "target_business_models": ["B2B SaaS", "Direct-to-consumer", "Marketplace"],
        "target_business_maturity": ["growth", "scale-up", "established"],
        "decision_makers": ["Head of Data", "VP Operations", "CTO"],
        "pain_points": ["Reporting is manual and spread across spreadsheets",
                        "Data lives in disconnected systems",
                        "Data pipelines break without anyone noticing"],
    },
    "sales_strategy": {
        "value_proposition": "One trusted view of every KPI, with pipelines that do not break silently.",
        "desired_call_to_action": "Book a 20-minute walkthrough",
        "preferred_tone": "professional, concise",
    },
}

SAMPLE_CUSTOMERS = [
    {"company_name": "Brightleaf Studio (sample)", "domain": "brightleaf.example", "basic_information": {
        "industry": "Software", "employee_count": 12, "business_model": "B2B SaaS", "business_maturity": "early-stage",
        "description": "Small team building scheduling software for yoga and fitness studios. Studio bookings are reported on in spreadsheets.",
        "headquarters": "Austin, United States", "headquarters_country": "United States",
        "geographic_presence": ["United States"], "known_technologies": ["Google Sheets", "PostgreSQL"]}},
    {"company_name": "Meridian Retail Group (sample)", "domain": "meridianretail.example", "basic_information": {
        "industry": "E-commerce", "employee_count": 240, "business_model": "Direct-to-consumer", "business_maturity": "growth",
        "description": "Direct-to-consumer retailer selling home goods online through regional storefronts. Sales reporting is assembled manually from spreadsheets and exports from several systems.",
        "headquarters": "Columbus, United States", "headquarters_country": "United States",
        "geographic_presence": ["United States", "Canada"], "known_technologies": ["Salesforce", "Snowflake"]}},
    {"company_name": "Atlas Freight Systems (sample)", "domain": "atlasfreight.example", "basic_information": {
        "industry": "Logistics", "employee_count": 4800, "business_model": "Services", "business_maturity": "established",
        "description": "Global freight forwarding and warehousing operator. Shipment data pipelines between warehouse and finance systems are brittle across regional offices.",
        "headquarters": "Rotterdam, Netherlands", "headquarters_country": "Netherlands",
        "geographic_presence": ["Netherlands", "United States", "Germany", "India", "Singapore"],
        "known_technologies": ["Snowflake", "Kafka", "BigQuery"]}},
    {"company_name": "Quillbright Learning (sample)", "domain": "quillbright.example", "basic_information": {
        "industry": "Education"}},
]


async def seed_workspace(db: AsyncDatabase, workspace_id, reset: bool = False) -> dict:
    """Overwrites the workspace's products/plans/ICP/strategy with the sample configuration and
    inserts sample customers (flagged is_sample_data). Idempotent per customer domain."""
    now = utcnow()
    await db.companies.update_one({"_id": workspace_id}, {"$set": {**SAMPLE_COMPANY, "config_source": "sample_data", "updated_at": now}})
    if reset:
        old = await db.customers.find({"workspace_id": workspace_id, "is_sample_data": True}, {"_id": 1}).to_list(None)
        ids = [c["_id"] for c in old]
        await db.research_reports.delete_many({"workspace_id": workspace_id, "customer_id": {"$in": ids}})
        await db.customers.delete_many({"workspace_id": workspace_id, "_id": {"$in": ids}})

    created = []
    for c in SAMPLE_CUSTOMERS:
        if await db.customers.find_one({"workspace_id": workspace_id, "domain": c["domain"]}, {"_id": 1}):
            continue
        info = c["basic_information"]
        ref = await next_reference(db, workspace_id, "customer", "CUS")
        doc = {
            "_id": ObjectId(), "customer_reference_id": ref, "workspace_id": workspace_id,
            "company_name": c["company_name"], "domain": c["domain"], "external_company_id": None,
            "basic_information": info, "is_sample_data": True,
            "enrichment_status": {
                "status": "completed", "provider": "sample-seed", "source": "Seeded fictional sample data",
                "enriched_at": now, "fields_enriched": sorted(info), "fields_unavailable": [],
            },
            "created_at": now, "updated_at": now,
        }
        await db.customers.insert_one(doc)
        created.append({"id": str(doc["_id"]), "reference": ref, "name": c["company_name"]})
    return {"customers_created": created}
