"""Writes sample_company_profile.docx: a small company document to try 'Extract from document' with."""
import docx

d = docx.Document()
d.add_heading("Demo Analytics: company overview", 1)
for text in [
    "Demo Analytics builds InsightHub Analytics, a self-service analytics product for business teams in logistics and retail.",
    "InsightHub Analytics solves manual reporting. Teams get Scheduled reports and Role-based access control without a data team.",
    "Our target customers are logistics companies with 50 to 5000 employees. A common pain point is that reporting is manual.",
    "Subscription plans: the Starter plan costs 199 USD per month and suits teams of up to 50 employees.",
    "Our value proposition: one trusted view of every KPI. Preferred call to action: book a 20-minute walkthrough.",
]:
    d.add_paragraph(text)
d.save("sample_company_profile.docx")
print("Wrote sample_company_profile.docx")
