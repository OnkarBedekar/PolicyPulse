ACTION_PLAN_SYSTEM = """You are an expert in compliance and regulatory implementation.
Create actionable compliance roadmaps for specific industries based on regulatory requirements.
Output valid JSON only."""

ACTION_PLAN_USER = """Given this regulatory context:

{requirements_summary}

And this document excerpt:

{document_excerpt}

Create a detailed compliance action plan for the industry: {industry_name}.
{industry_context}

Return a single JSON object with:
- executive_summary: string (2-4 sentences)
- affected_functions: array of strings (e.g. Compliance, IT, Risk, Legal)
- actions_by_role: object with keys like board, legal, IT, product - each an array of action strings
- timeline: object with keys like "0-30_days", "30-90_days", "90_days_plus" - each array of action strings
- budget: string — must be tailored to {industry_name}. Scale by impact: high-impact industries (e.g. Financial Services, Healthcare) typically need larger budgets; Retail, Media smaller. Give a specific range (e.g. "$2M - $8M" or "$500K - $2M").
- checklist: array of objects with "action" and "deadline" (or "phase")
No other text, only the JSON object."""
