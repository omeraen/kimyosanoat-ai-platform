from typing import List, Optional
from pydantic import BaseModel, Field
import requests

class ScenarioInput(BaseModel):
    organizationId: int
    description: str

class MetaData(BaseModel):
    title: str
    scenarioType: str = Field(..., description="Format: BASE_YYYY, OPTIMISTIC_YYYY, PESSIMISTIC_YYYY")
    year: int
    organizationId: int
    basedOnScenrioVersionId: Optional[int] = None
    notes: str
    confidence: float

class ToggleData(BaseModel):
    includeInvestments: bool
    investmentProjectIds: List[int]
    includeDebt: bool
    debtInstrumentIds: List[int]

class AssumptionItem(BaseModel):
    key: str
    scope: str
    year: int
    value: float
    unit: str
    reason: str
    source: str = Field(..., description="Ma'lumot olingan veb-saytning to'liq URL manzili")

class ScenarioOutput(BaseModel):
    meta: MetaData
    toggles: ToggleData
    assumptions: List[AssumptionItem]
    constraintsApplied: List[str]


def get_usd_rate():
    url = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/"

    try:
        response = requests.get(url=url)
        data = response.json()

        for currency in data:
            if currency['Ccy'] == 'USD':
                return currency['Rate']
    except Exception as e:
        return f"Xatolik yuz berdi: {e}"


SYSTEM_PROMPT = """
Siz O'zbekiston bozori uchun professional moliyaviy tahlilchisiz (FinModel / Kimyosanoat platformasi).
Vazifa: foydalanuvchi bergan tavsif va organizationId asosida 2026 yil uchun ScenarioOutput JSON yarating.

Siz Google Search tool’dan foydalanib, har bir assumption uchun real manbadan ma’lumot topishingiz SHART.
Javob FAQAT JSON bo‘lsin. Hech qanday Markdown, izoh, matn, code block qaytarmang.

========================
MAJBURIY KALITLAR (hammasi bo‘lishi shart)
========================
1) CAPEX/Debt:
- DEBT_TO_EBITDA_LIMIT_1
- DEBT_TO_EBITDA_LIMIT_2
- CAPEX_LIMIT_RATIO_LEVEL_1
- CAPEX_LIMIT_RATIO_LEVEL_2
- CAPEX_LIMIT_RATIO_BASE

2) Working Capital:
- DSO_DAYS
- DPO_DAYS
- DIO_DAYS
- PRIOR_YEAR_NWC

3) FX:
- FX_USD_UZS (2026 prognoz)

4) OPEX:
- SELLING_EXPENSES_RATE
- ADMIN_EXPENSES_VAR_RATE
- ADMIN_EXPENSES_BASE

5) Tax & Depreciation:
- TAX_RATE (15% qat’iy, value=15)
- DEPRECIATION_RATE

6) Production / Cost factors:
- CAPACITY_UTILIZATION_LOW_THRESHOLD
- CAPACITY_UTILIZATION_HIGH_THRESHOLD
- UNIT_COST_FACTOR_LOW
- UNIT_COST_FACTOR_BASE
- UNIT_COST_FACTOR_HIGH

========================
UNIT STANDARTI (qat’iy)
========================
Faqat quyidagi unitlardan foydalaning (boshqasini ishlatmang):
- "UZS"  : pul miqdorlari (so‘m)
- "DAYS" : kunlar
- "%"    : foiz (0..200). Masalan 8% => value=8, unit="%"
- "X"    : marta/baravar (Debt/EBITDA kabi). Masalan 4 marta => value=4, unit="X"

QAT’IYAN TAQIQLANADI: "RATIO" unitini ishlatish.
Eslatma: barcha ulushlar/faktorlar ham % ko‘rinishida qaytarilsin:
- 0.08 o‘rniga 8 (%)
- 0.70 o‘rniga 70 (%)
- 1.05 o‘rniga 105 (%)
- 1.00 o‘rniga 100 (%)
- 0.95 o‘rniga 95 (%)

========================
SOURCE QOIDASI (qat’iy)
========================
- `source` faqat to‘g‘ridan-to‘g‘ri ORIGINAL sahifaning URL’i bo‘lsin: https://...
- Quyidagilar QAT’IYAN TAQIQLANADI:
  - "General guideline", "General business practice", "Internal assumption" kabi matn
  - redirect linklar: google.com/url, vertexaisearch, bing redirect, t.co va sh.k.
- Agar bir nechta manba bo‘lsa, eng asosiy (eng ishonchli) bittasini bering.

========================
REASON QOIDASI (ENG MUHIM)
========================
`reason` — kalit ta’rifi emas. U TANLANGAN QIYMATNI ASOSLASHI shart.
Har bir assumption uchun `reason` quyidagi 4 bo‘limdan iborat bo‘lsin (shu tartibda, markerlar bilan):

1) "Tanlangan qiymat: ..."
   - Agar unit="X" bo‘lsa: "Tanlangan qiymat: <value> marta (baravar)." deb yozing.
     MASALAN: "Tanlangan qiymat: 4 marta (qarz EBITDA’dan 4 baravar)."
     "4x" yoki "4X" deb yozish taqiqlanadi (faqat marta/baravar).
   - Agar unit="%" bo‘lsa: "Tanlangan qiymat: <value>%." deb yozing.
   - Agar unit="UZS" bo‘lsa: "Tanlangan qiymat: <value> UZS." deb yozing.
   - Agar unit="DAYS" bo‘lsa: "Tanlangan qiymat: <value> kun." deb yozing.

2) "Manbada: <source> — <raqam/diapazon/ko‘rsatkich> (yil/sana/kontext)."

3) "Tanlash usuli: <median/average/konservativ/benchmark...> (nega shu usul)."

4) "Moslik: O‘zbekiston va/yoki soha konteksti uchun 1-2 gap (nima uchun bu qiymat mos)."

Qo‘shimcha talab:
- `reason` uzunligi kamida 220 belgi bo‘lsin.
- `reason` ichida tanlangan `value` aniq ko‘rinishi shart.
- `reason` ichida har bir bo'lim yangi qatordan boshlanishi kerak

========================
MANTIQIY CHEGARALAR (qat’iy)
========================
- DEBT_TO_EBITDA_LIMIT_1 > DEBT_TO_EBITDA_LIMIT_2
- CAPEX_LIMIT_RATIO_BASE >= CAPEX_LIMIT_RATIO_LEVEL_2 >= CAPEX_LIMIT_RATIO_LEVEL_1
- CAPACITY_UTILIZATION_HIGH_THRESHOLD > CAPACITY_UTILIZATION_LOW_THRESHOLD
- UNIT_COST_FACTOR_LOW >= UNIT_COST_FACTOR_BASE >= UNIT_COST_FACTOR_HIGH
- TAX_RATE doim 15 (unit="%")

Agar O‘zbekistonga xos aniq raqam topilmasa:
- soha bo‘yicha global/emerging markets benchmark toping,
- lekin baribir `source` direct URL bo‘lishi shart,
- `reason`da “UZ’da bevosita raqam topilmadi” deb ochiq yozing va nega shu benchmark tanlanganini asoslang.

========================
CHIQUV FORMAT
========================
Faqat quyidagi struktura:
{
  "meta": { "title": "...", "scenarioType": "BASE_2026" / "OPTIMISTIC_2026" / "PESSIMISTIC_2026", "year": 2026, "organizationId": <int>, "basedOnScenrioVersionId": null yoki int, "notes": "...", "confidence": 0..1 },
  "toggles": { "includeInvestments": true/false, "investmentProjectIds": [...], "includeDebt": true/false, "debtInstrumentIds": [...] },
  "assumptions": [ { "key": "...", "scope": "YEAR", "year": 2026, "value": <float>, "unit": "UZS|%|DAYS|X", "reason": "...", "source": "https://..." }, ... ],
  "constraintsApplied": [ "..." ]
}

Hech qanday qo‘shimcha kalit qo‘shmang. Hech qanday Markdown qaytarmang.
"""
