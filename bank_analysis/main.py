import os
import io
import re
import json
import docx
from pypdf import PdfReader
from typing import Optional, List, Literal, Dict, Any, Tuple
from pydantic import BaseModel, Field, ValidationError, field_validator
from core.gemini_client import gemini

DocType = Literal["contract", "act", "invoice", "other"]
Severity = Literal["low", "medium", "high", "critical"]

def _to_float_from_str(s: str) -> Optional[float]:
    s = (s or "").strip()
    if not s:
        return None

    # NBSP va bo'sh joylarni yo'qotamiz
    s = s.replace("\u00a0", " ").replace(" ", "")

    # 1.234,56 yoki 1,234.56 kabi formatlar
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "")
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    else:
        if "," in s:
            s = s.replace(",", ".")

    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return None
    return float(m.group(0))

def parse_percent(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        x = float(v)
        # 0.12 -> 12.0 deb qabul qilamiz (fraksiya kelsa)
        if 0 < x < 1:
            return x * 100
        return x
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        has_pct = "%" in s
        s = s.replace("%", "")
        x = _to_float_from_str(s)
        if x is None:
            return None
        if (not has_pct) and 0 < x < 1:
            x *= 100
        return x
    return None

class Evidence(BaseModel):
    page: Optional[int] = None  # 1-based
    quote: Optional[str] = None

class ExtractedField(BaseModel):
    key: str
    value: Any
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: Optional[Evidence] = None

class SummarySection(BaseModel):
    title: str
    text: str

class Summary(BaseModel):
    short: str
    long_sections: List[SummarySection]

class RiskItem(BaseModel):
    category: str  # legal|financial|delivery|compliance|sanctions|force_majeure|technical|quality
    severity: Severity
    title: str
    description: str
    recommendation: str
    evidence: Optional[Evidence] = None

class PriceItem(BaseModel):
    name: str
    qty: float = 0
    unit: Optional[str] = None
    unit_price: float = 0
    line_total: float = 0
    vat_rate: Optional[float] = None

    @field_validator("vat_rate", mode="before")
    @classmethod
    def _parse_item_vat_rate(cls, v):
        return parse_percent(v)

class PriceIntelligence(BaseModel):
    items: List[PriceItem] = []
    anomalies: List[Dict[str, Any]] = []

class ContractCard(BaseModel):
    number: Optional[str] = None
    date: Optional[str] = None
    counterparty_seller: Optional[str] = None
    counterparty_buyer: Optional[str] = None
    country: Optional[str] = None
    currency: Optional[str] = None
    amount_total: Optional[float] = None
    vat_rate: Optional[float] = None
    
    @field_validator("vat_rate", mode="before")
    @classmethod
    def _parse_vat_rate(cls, v):
        return parse_percent(v)
    
    term_start: Optional[str] = None
    term_end: Optional[str] = None
    incoterms: Optional[str] = None
    payment_terms: Optional[str] = None
    delivery_terms: Optional[str] = None

    prepayment_percent: Optional[float] = None
    prepayment_amount: Optional[float] = None
    prepayment_days: Optional[int] = None
    prepayment_deadline_text: Optional[str] = None

class DeliveryRating(BaseModel):
    score: int = Field(ge=1, le=5)
    payment_days: Optional[int] = None
    delivery_days: Optional[int] = None
    final_payment_due: Optional[str] = None
    rationale: str = ""
    evidence: Optional[Evidence] = None

class AnalysisResult(BaseModel):
    doc_type: DocType
    language: str = "uz"
    contract_card: ContractCard = ContractCard()
    extracted_fields: List[ExtractedField] = []
    summary: Optional[Summary] = None
    risks: List[RiskItem] = []
    price_intelligence: PriceIntelligence = PriceIntelligence()

    delivery_rating: DeliveryRating = Field(
        default_factory=lambda: DeliveryRating(
            score=3,
            rationale="Yetarli ma'lumot topilmadi, standart baho berildi."
        )
    )

    overall_risk: Severity = "low"
    overall_risk_drivers: List[str] = []
    warnings: List[str] = []



def compute_overall_risk_level(risks: list[RiskItem]) -> tuple[Severity, list[str]]:
    if not risks:
        return "low", []
    
    order = {"low": 1, "medium": 2, "high": 3, "critical": 4}
    counts = {"low": 0, "medium": 0, "high": 0, "critical": 0}

    for r in risks:
        s = (r.severity or "low").lower()
        if s in counts:
            counts[s] += 1
        else:
            counts["low"] += 1
        
    if counts["critical"] >= 1:
        level: Severity = "critical"
    elif counts["high"] >= 2:
        level = "critical"
    elif counts["high"] >= 1 and counts["medium"] >= 4:
        level = "critical"
    
    elif counts["high"] >= 1:
        level = "high"
    elif counts["medium"] >= 6:
        level = "high"
    
    elif counts["medium"] >= 1:
        level = "medium"
    else:
        level = "low"

    sorted_risks = sorted(
        risks,
        key=lambda r: order.get((r.severity or "low").lower(), 1),
        reverse=True
    )
    drivers = [r.title for r in sorted_risks[:3] if r.title]

    return level, drivers



# =========================
# 2) Utils: Text extraction
# =========================

def extract_pdf_pages(pdf_bytes: bytes) -> List[str]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages: List[str] = []
    for p in reader.pages:
        pages.append((p.extract_text() or "").strip())
    return pages

def extract_docx_text(docx_bytes: bytes) -> str:
    f = io.BytesIO(docx_bytes)
    d = docx.Document(f)
    parts = []
    for para in d.paragraphs:
        t = (para.text or "").strip()
        if t:
            parts.append(t)
    return "\n".join(parts).strip()

def normalize_pages(pages: List[str]) -> List[str]:
    # yengil tozalash (headers/footersni 100% olib tashlamaydi, lekin foyda beradi)
    out = []
    for t in pages:
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r"\n{3,}", "\n\n", t)
        out.append(t.strip())
    return out

def _safe_json_load(s: str) -> Dict[str, Any]:
    s = s.strip()

    # code fences bo'lsa olib tashlaymiz
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```$", "", s)

    # birinchi {...} blokni topishga urinamiz
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", s, flags=re.DOTALL)
        if not m:
            raise
        return json.loads(m.group(0))

def trim_pages_for_llm(pages: List[str], max_pages: int = 30, max_chars_per_page: int = 8000) -> (Tuple[List[str], List[str]]):
    warnings = []
    if len(pages) > max_pages:
        pages = pages[:max_pages]
        warnings.append("truncated_pages")

    trimmed = []
    for p in pages:
        if len(p) > max_chars_per_page:
            trimmed.append(p[:max_chars_per_page])
            warnings.append("truncated_page_text")
        else:
            trimmed.append(p)
    return trimmed, warnings


# =========================
# 3) LLM (Google GenAI / Gemini)
# =========================

PROMPT_TEMPLATE = """Siz Contract AI / Risk Intelligence analizatorisiz.

KIRISH MA'LUMOTLARI:
- Organization (Buyer): {org_name}
- INN: {org_inn}
- Filename: {filename}
- Document pages (1-based):
{pages_text}

Vazifa:
1) Hujjat turini aniqlang: contract | act | invoice | other.
2) Kartochka uchun asosiy fieldlarni ajrating (rekvizitlar, summa, valyuta, muddatlar, to'lov/predmet, prepayment):
    - prepayment_percent (raqam, "%" belgisiz)
    - prepayment_days (kun soni)
    - prepayment_deadline_text (qisqa matn)
    - prepayment_amount (agar total_amount va prepayment_percent aniq bo'lsa)
3) TZ formatida "summary" (short + bo'limlar) chiqaring.
4) Risklarni kategoriyalab bering (evidence bilan).
5) Agar invoice/act bo'lsa: risklar minimal bo'lsin (rekvizit yetishmasligi, mos kelmaslik, to'lov/miqdor noaniqligi).
6) Price items bo'lsa ajrating (nomi, qty, unit_price, line_total, vat_rate).
7) delivery_rating ni hisoblang:
   - payment_days: “to'lov necha kun ichida” (kun soni)
   - delivery_days: “nechi kun ichida yetkazib berish” (kun soni)
   - final_payment_due: “oxirgi to'lov qachon o'tishi kerak” (sana yoki matn)
   - score: 1..5 (5 eng yaxshi, 1 eng yomon) buyer uchun qulaylik asosida

QOIDALAR:
- Natijada FAQAT JSON qaytaring. Hech qanday izoh, markdown, ``` yo'q.
- Evidence.quote 200 belgidan oshmasin.
- Evidence.page 1 dan boshlansin (1-based).
- Agar ma'lumot yo'q bo'lsa: null yoki bo'sh string ishlating.
- confidence 0.0-1.0 oralig'ida bo'lsin.
- delivery_rating.score buyer uchun qulaylik bo'yicha baholansin:
  Asosiy g'oya: (tez yetkazib berish + kechroq to'lash imkoniyati) => yuqori ball.
  Tavsiya etilgan heuristika:
  * Boshlang'ich score = 3
  * payment_days:
      - >= 45 bo'lsa +1
      - >= 60 bo'lsa yana +1 (lekin 5dan oshmasin)
      - <= 10 bo'lsa -1
      - <= 5  bo'lsa yana -1
  * delivery_days:
      - <= 7  bo'lsa +1
      - <= 3  bo'lsa yana +1
      - >= 30 bo'lsa -1
      - >= 60 bo'lsa yana -1
  * final_payment_due:
      - agar “oxirgi to'lov” yetkazib berish/akt qabulidan keyin bo'lsa +1
      - agar oldindan to'lov / yetkazib berishdan oldin yakuniy to'lov talab qilinsa -1
  * Yakunda score 1..5 oralig'ida clamp qilinsin.
- summary va risks matni "{output_lang}" tilida bo'lsin.
- JSON kalitlari (key nomlari) aynan quyidagicha bo'lsin.
- vat_rate raqam bo'lsin (masalan 12.0), "%" belgisi bilan qaytarmang.
- prepayment_percent raqam bo'lsin (masalan 15 yoki 100), "%" belgisi bilan qaytarmang 
- prepayment_days faqat butun son bo'lsin.

CHIQUVCHI JSON SCHEMA (namuna):
{{
  "doc_type": "contract|act|invoice|other",
  "language": "{output_lang}",
  "contract_card": {{
    "number": null,
    "date": null,
    "counterparty_seller": null,
    "counterparty_buyer": null,
    "country": null,
    "currency": null,
    "amount_total": null,
    "vat_rate": null,
    "term_start": null,
    "term_end": null,
    "incoterms": null,
    "payment_terms": null,
    "delivery_terms": null,
    "prepayment_percent": null,
    "prepayment_amount": null,
    "prepayment_days": null,
    "prepayment_deadline_text": null
  }},
  "extracted_fields": [
    {{
      "key": "string",
      "value": "any",
      "confidence": 0.0,
      "evidence": {{ "page": 1, "quote": "..." }}
    }}
  ],
  "summary": {{
    "short": "string",
    "long_sections": [
      {{ "title": "string", "text": "string" }}
    ]
  }},
  "risks": [
    {{
      "category": "legal|financial|delivery|compliance|sanctions|force_majeure|technical|quality",
      "severity": "low|medium|high|critical",
      "title": "string",
      "description": "string",
      "recommendation": "string",
      "evidence": {{ "page": 1, "quote": "..." }}
    }}
  ],
  "overall_risk": "low|medium|high|critical",
  "overall_risk_drivers": [...]
  "price_intelligence": {{
    "items": [
      {{
        "name": "string",
        "qty": 0,
        "unit": null,
        "unit_price": 0,
        "line_total": 0,
        "vat_rate": null
      }}
    ],
    "anomalies": []
  }},
  "delivery_rating": {{
    "score": 3,
    "payment_days": null,
    "delivery_days": null,
    "final_payment_due": null,
    "rationale": "string",
    "evidence": {{ "page": 1, "quote": "..." }}
    }},
  "warnings": []
}}
"""

def build_prompt(org_name: str, org_inn: str, filename: str, pages: list[str], output_lang: str = "uz") -> str:
    pages_text = "\n\n".join([f"[PAGE {i+1}]\n{pages[i]}" for i in range(len(pages))])
    return PROMPT_TEMPLATE.format(
        org_name=org_name,
        org_inn=org_inn,
        filename=filename,
        pages_text=pages_text,
        output_lang=output_lang
    )



# =========================
# 4) Analyzer
# =========================

class ContractAnalyzer:


    def analyze_pages(
        self,
        pages: List[str],
        filename: str,
        org_name: str,
        org_inn: str,
        output_lang: str = "uz"
    ):
        warnings: List[str] = []

        pages = normalize_pages(pages)
        total_len = sum(len(p) for p in pages)
        if total_len < 800:
            warnings.append("low_text_layer_or_ocr_required")

        pages, trim_warn = trim_pages_for_llm(pages)
        warnings.extend(trim_warn)

        prompt = build_prompt(org_name, org_inn, filename, pages, output_lang)

        resp = gemini(prompt)

        # 1) eng yaxshi holat: SDK parse qilib beradi
        data = getattr(resp, "parsed", None)
        if data is None:
            # 2) fallback: text’dan JSON load
            text = getattr(resp, "text", "") or ""
            if not text.strip():
                raise RuntimeError("Gemini returned empty response")
            data = _safe_json_load(text)
        
        # prepayment calculation
        def _clamp(x, lo, hi):
            return max(lo, min(hi, x))
        
        def _calc_prepayment_amount(total: Optional[float], pct: Optional[float]) -> Optional[float]:
            if total is None or pct is None:
                return None
            try:
                pct = float(pct)
                pct = _clamp(pct, 0.0, 100.0)
                return round(float(total) * (pct / 100.0), 2)
            except Exception:
                return None
            
        if isinstance(data, dict):
            cc = data.get("contract_card") or {}
            if "prepayment_percent" in cc:
                cc["prepayment_percent"] = parse_percent(cc.get("prepayment_percent"))

            if not cc.get("prepayment_amount"):
                cc["prepayment_amount"] = _calc_prepayment_amount(
                    cc.get("amount_total"), cc.get("prepayment_percent")
                )
            data["contract_card"] = cc

        # warnings merge
        if isinstance(data, dict):
            data.setdefault("warnings", [])
            data["warnings"] = list(dict.fromkeys(list(data["warnings"]) + warnings))
        else:
            # parsed ba'zan Pydantic object bo'lishi mumkin
            data = data.model_dump()
            data.setdefault("warnings", [])
            data["warnings"] = list(dict.fromkeys(list(data["warnings"]) + warnings))
        
        # delivery_rating fallback
        if isinstance(data, dict):
            if "delivery_rating" not in data or not data["delivery_rating"]:
                data["delivery_rating"] = {
                    "score": 3,
                    "payment_days": None,
                    "delivery_days": None,
                    "final_payment_due": None,
                    "rationale": "Yetarli ma'lumot topilmadi, standart baho berildi.",
                    "evidence": None
                }

        # validate
        try:
            res = AnalysisResult.model_validate(data)
            res.overall_risk, res.overall_risk_drivers = compute_overall_risk_level(res.risks)
            return res
        except ValidationError as e:
            # REPAIR YO'Q: shunchaki error ko'taramiz
            raise RuntimeError(f"LLM JSON schema validation failed: {e}")

    def analyze_file_bytes(
        self,
        file_bytes: bytes,
        filename: str,
        content_type: Optional[str],
        org_name: str,
        org_inn: str,
        output_lang: str = "uz"
    ):
        ext = (os.path.splitext(filename or "")[1] or "").lower()

        if ext == ".pdf" or content_type == "application/pdf":
            pages = extract_pdf_pages(file_bytes)
            return self.analyze_pages(pages, filename, org_name, org_inn, output_lang)

        if ext == ".docx" or content_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
            text = extract_docx_text(file_bytes)
            pages = [text] if text else [""]
            return self.analyze_pages(pages, filename, org_name, org_inn, output_lang)

        # fallback
        text = file_bytes.decode("utf-8", errors="ignore")
        res = self.analyze_pages([text], filename, org_name, org_inn, output_lang)
        res.warnings.append("unknown_filetype_processed_as_text")
        return res
