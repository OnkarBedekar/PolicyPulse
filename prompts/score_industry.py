SCORE_INDUSTRY_SYSTEM = """You are an expert in regulatory impact assessment.
Score how much a given regulation affects a specific industry.
Output valid JSON only: applicability (0-100), burden (0-100), impact_score (applicability * burden / 100)."""

SCORE_INDUSTRY_USER = """Given this summary of regulatory requirements:

{requirements_summary}

How much does this regulation affect the industry "{industry_name}"?

Score:
- applicability: 0-100 (how directly does this regulation apply to this industry?)
- burden: 0-100 (how heavy is the compliance burden for this industry?)
- impact_score: applicability * burden / 100 (one decimal)

Return a single JSON object with keys: applicability, burden, impact_score. No other text."""
