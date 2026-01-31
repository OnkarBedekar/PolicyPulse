EXTRACT_REQUIREMENTS_SYSTEM = """You are an expert in regulatory and compliance analysis.
Your task is to extract structured information from regulatory/policy document text.
Output valid JSON only, no markdown or explanation."""

EXTRACT_REQUIREMENTS_USER = """Analyze the following regulatory document text and extract:

1. requirements: array of objects, each with: id (e.g. REQ-001), name, description (brief), scope (text or object), deadline (if mentioned), penalty (if mentioned), compliance_actions (array of strings)
2. deadlines: array of date strings mentioned in the document
3. penalties: object with keys like "minor", "major" if mentioned, or summary text

Document text (excerpt):
---
{document_text}
---

Return a single JSON object with keys: requirements, deadlines, penalties."""
