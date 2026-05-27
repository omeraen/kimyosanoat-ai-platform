import re


def extract_sql(text: str) -> str:
    """LLM javobidan faqat SQL queryni olish"""
    match = re.search(r"```sql\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return text.strip()