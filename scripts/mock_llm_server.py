"""Offline stand-in for an OpenAI-compatible chat API, for demos and tests WITHOUT an API key.

    python scripts/mock_llm_server.py
    # then in .env: LLM_PROVIDER=groq  LLM_BASE_URL=http://127.0.0.1:8765  LLM_API_KEY=x  LLM_MODEL=mock

It is NOT an AI. It returns fixed, schema-valid answers chosen by the task marker in the prompt, so you can see the
whole flow (hook selection, drafting, checks, review). With a real key, leave LLM_BASE_URL empty and ignore this file.
"""
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer


def answer(system: str, user: str) -> str:
    if "TASK: EXTRACT" in system:
        return json.dumps({
            "company_name": "Demo Analytics", "company_description": "Analytics software for business teams.",
            "products": [{"name": "InsightHub Analytics", "description": "Self-service dashboards.",
                          "problems_solved": ["Reporting is manual"], "key_features": ["Scheduled reports", "Role-based access control"],
                          "target_use_cases": ["Operational reporting"], "integrations": ["Snowflake"]}],
            "subscription_plans": [{"name": "Starter", "price": 199, "currency": "USD", "billing_frequency": "monthly",
                                    "min_employees": 1, "max_employees": 50, "included_features": ["Scheduled reports"]}],
            "icp": {"target_industries": ["Logistics"], "min_employees": 50, "max_employees": 5000,
                    "pain_points": ["Reporting is manual"]},
            "sales_strategy": {"value_proposition": "One trusted view of every KPI.",
                               "desired_call_to_action": "Book a 20-minute walkthrough"}})
    if "TASK: HOOK" in system:
        signals = json.loads(re.search(r"<signals>(.*?)</signals>", user, re.S).group(1))
        if not signals:
            return json.dumps({"hook_id": None, "why_it_matters": "", "product_name": None, "feature": None, "angle": "general_fit"})
        return json.dumps({"hook_id": signals[0]["id"], "product_name": "InsightHub Analytics", "feature": "Scheduled reports",
                           "why_it_matters": "A change like this may increase the reporting work teams have to coordinate.",
                           "angle": "recent_event"})
    if "TASK: DRAFT" in system:
        hook = json.loads(re.search(r"<hook>(.*?)</hook>", user, re.S).group(1) or "null")
        if hook and hook.get("category") == "profile":
            opening = f"I read that your business works like this: {hook['description'][:110].rstrip('. ')}. {hook['why_it_matters']}"
        elif hook:
            opening = f"I noticed {hook['title']}. {hook['why_it_matters']}"
        else:
            opening = "I wanted to introduce what we do."
        return json.dumps({"subject": "A thought on reporting",
                           "body": f"Hi there,\n\n{opening}\n\nInsightHub Analytics can help with scheduled reports. "
                                   "Would a 20-minute walkthrough next week be useful?"})
    return "{}"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        msgs = body.get("messages", [])
        system = next((m["content"] for m in msgs if m["role"] == "system"), "")
        user = next((m["content"] for m in reversed(msgs) if m["role"] == "user"), "")
        out = json.dumps({"choices": [{"message": {"role": "assistant", "content": answer(system, user)}}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print("Mock LLM listening on http://127.0.0.1:8765 (not a real AI)")
    HTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
