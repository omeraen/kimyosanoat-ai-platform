import re
import json
import os
from time import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from google import genai

API_KEY = os.getenv("GEMINI_API_KEY", "AIzaSyB-Hl0bAtrpLz_yzjav_ofU3x-xdVwHzUI")
if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY is not set")

client = genai.Client(api_key=API_KEY)


def genai_response(prompt: str) -> str:
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config={"temperature": 0},
    )
    return (response.text or "").strip()


# -------------------- Pydantic Schemas --------------------
class TableColumnMeta(BaseModel):
    key: str
    title: str
    type: str = Field(default="string", description="string|number|int|date|percent")
    unit: Optional[str] = Field(default=None, description="so'm, USD, kg, tonna, m3, kWh, %, mln m3, ...")
    format: Optional[str] = Field(default=None, description="optional display format hint")


class TableMetaLLM(BaseModel):
    columns: List[TableColumnMeta]


# -------------------- Helpers --------------------
def _extract_select_aliases(sql: Optional[str]) -> List[str]:
    if not sql:
        return []
    m = re.search(r"select\s+(.*?)\s+from\s", sql, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return []
    select_part = m.group(1)
    return re.findall(r"\bas\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", select_part, flags=re.IGNORECASE)


def _safe_json_extract(text: str) -> Dict[str, Any]:
    text = (text or "").strip()

    # codeblock bo'lsa ichidan olamiz
    if text.startswith("```"):
        parts = text.split("```")
        if len(parts) >= 2:
            text = parts[1].strip()
            if text.lower().startswith("json"):
                text = text[4:].strip()

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("JSON topilmadi")
    return json.loads(text[start:end + 1])

def _is_scalar(x: Any) -> bool:
    return isinstance(x, (str, int, float, bool)) or x is None


def _prettify_title(s: Optional[str]) -> str:
    s = (s or "").strip()
    if "." in s:
        s = s.split(".")[-1]

    s = s.replace("_", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


# -------------------- Node: RAW PARSER --------------------
def format_table_raw(state: Dict[str, Any]) -> Dict[str, Any]:
    qr = state.get("sql_result") or state.get("query_result")
    if not qr:
        return {"table_raw": None}
    
    if _is_scalar(qr):
        return {"table_raw": None}

    # ✅ Yangi format: {"rows": [...], "columns": [...]}
    if isinstance(qr, dict) and "rows" in qr and "columns" in qr:
        raw_rows = qr.get("rows") or []
        raw_cols = qr.get("columns") or []

        columns = [{"key": c} for c in raw_cols]

        if raw_rows and isinstance(raw_rows[0], (list, tuple)):
            rows = [
                {raw_cols[i]: r[i] for i in range(min(len(raw_cols), len(r)))}
                for r in raw_rows
            ]
        elif raw_rows and isinstance(raw_rows[0], dict):
            rows = raw_rows
        else:
            rows = []
        
        if len(raw_cols) <= 1 and len(rows) <= 1:
            return {"table_raw": None}

        return {"table_raw": {"columns": columns, "rows": rows}}

    # (xohlasangiz qolgan eski branchlar ham qolsin)
    return {"table_raw": None}



# -------------------- Node: AI META (NO UI) --------------------
def ai_table_meta(state: Dict[str, Any]) -> Dict[str, Any]:
    start_ai_time = time()

    raw = state.get("table_raw")
    if not raw:
        return {"table": None}

    columns_keys = [c["key"] for c in raw.get("columns", [])]
    rows = raw.get("rows", [])
    sample_rows = rows[:10]

    # fallback: LLM ishlamasa ham jadval qaytsin
    fallback_columns = [
        {"key": k, "title": _prettify_title(k), "type": "string", "unit": None, "format": None}
        for k in columns_keys
    ]

    prompt = f"""
    Sizdan vazifa: SQL natijasi uchun COLUMN METADATA tayyorlash.
    FAqat ustun nomi (title), type, unit, format.
    DATA'ni o'zgartirmang, yangi ustun qo'shmang, key'larni almashtirmang.

    Kontekst:
    - User question: {state.get("question")}
    - SQL query: {state.get("sql_query")}
    - Columns keys (o'zgartirmasdan ishlating): {columns_keys}
    - Sample rows (faqat tushunish uchun): {sample_rows}

    Qaytariladigan natija STRICT JSON bo'lsin (hech qanday izohsiz).
    Schema:
    {{
    "columns": [
        {{
        "key": "<MAVJUD KEY>",
        "title": "<Userga tushunarli nom (odatda Uzbekcha)>",
        "type": "string|number|int|date|percent",
        "unit": "<so'm, USD, kg, tonna, m3, mln m3, kWh, %, ... yoki null>",
        "format": "<ixtiyoriy: '0.00', '0,0', 'money', 'compact' yoki null>"
        }}
    ]
    }}

    Qoidalar:
    - "columns" ro'yxatida hamma key bo'lsin va aynan columns_keys dagi keylar ishlasin.
    - Agar col_0, col_1 bo'lsa, title'da ma'nosini chiqarib bering (masalan: "Tashkilot", "Gaz sarfi").
    - Unit'ni savol va SQLga qarab qo'ying:
    * gaz/suv -> "m3" yoki "mln m3" (agar SUM/1e6 bo'lsa)
    * elektr -> "kWh" yoki "MWh"
    * pul -> "so'm" yoki "USD"
    * vazn -> "kg" yoki "tonna"
    * foiz -> "%"
    """

    try:
        response_text = genai_response(prompt)
        meta_dict = _safe_json_extract(response_text)
        meta = TableMetaLLM.model_validate(meta_dict)

        # keylar 1:1 mos bo'lishini tekshiramiz
        meta_keys = [c.key for c in meta.columns]
        if set(meta_keys) != set(columns_keys):
            # LLM keyni buzsa -> fallback
            columns_out = fallback_columns
            mode = "fallback_bad_keys"
        else:
            # LLM columns ni columns_keys tartibida qayta tartiblaymiz
            by_key = {c.key: c.model_dump() for c in meta.columns}
            columns_out = [by_key[k] for k in columns_keys]
            mode = "ai_meta"

    except Exception:
        columns_out = fallback_columns
        mode = "fallback_exception"
    
    for c in columns_out:
        c["title"] = _prettify_title(c.get("title")) or c.get("key")

    table = {
        "columns": columns_out,
        "rows": rows,
        "meta": {
            "row_count": len(rows),
            "source": "sql",
            "mode": mode
        }
    }

    print(f"{time() - start_ai_time:.2f} sekunnda ai table metadata yaratdi")
    return {"table": table}
