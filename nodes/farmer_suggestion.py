import json
import re
from typing import Any, Dict, Optional

from core.state import State
from core.gemini_client import gemini  # sizdagi wrapper bo'lsa importni moslang


# Siz bergan ombordagi haqiqiy mahsulotlar ro'yxati (DB'dan olingan)
WAREHOUSE_PRODUCTS = [
    "азот",
    "азотное удобрение",
    "аммиак",
    "аммиакли селитра",
    "аммоний сулфат",
    "аммоний фосфат (аммофос)",
    "двуокись углерода",
    "калий хлорид",
    "комплексное удобрение",
    "комплекс ўғитлар (супрефос)",
    "мочевина (карбамид)",
    "натрий",
    "поливинилхлорид",
    "раствор аммиачной селитры",
    "серная кислота",
    "сода кальцинированная",
    "суперфосфат",
    "фосфорли ўғитлар",
]


def _extract_user_question(full_text: str) -> str:
    marker = "Foydalanuvchi savoli:"
    if marker in full_text:
        return full_text.split(marker, 1)[1].strip()
    return full_text.strip()


def _try_parse_area_ha(text: str) -> Optional[float]:
    """
    10 gektar / 10 га / 10ga / 10 ha kabi formatlardan maydonni ajratib oladi.
    Bu majburiy emas, lekin promptga yordam beradi.
    """
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(gektar|га|ga|ha)\b", text.lower())
    if not m:
        return None
    val = m.group(1).replace(",", ".")
    try:
        return float(val)
    except:
        return None


def _strip_md_fences(s: str) -> str:
    # ```json ... ``` yoki ``` ... ``` ni olib tashlash
    s = s.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z0-9]*\n?", "", s)
        s = re.sub(r"\n?```$", "", s)
    return s.strip()


def _safe_json_load(text: str) -> Optional[Dict[str, Any]]:
    t = _strip_md_fences(text)
    try:
        return json.loads(t)
    except:
        # ba'zida LLM JSON'dan oldin/ketin gap qo'shib yuboradi — JSON blokni topishga urinamiz
        m = re.search(r"\{.*\}", t, re.DOTALL)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except:
            return None


def farmer_suggestion(state: State):
    """
    Output:
      - /ask endpointi answer = result['final_answer'] bo'ladi (sizda shunaqa).
      - shu node DB pipeline'ga tegmaydi.
    """
    user_q = _extract_user_question(state["question"])
    area_ha = _try_parse_area_ha(user_q)

    # Gemini'dan STRICT JSON qaytaramiz
    prompt = f"""
    Siz O'zbekiston Kimyosanoat platformasi uchun "Fermer AI yordamchisi"siz.

    FOYDALANUVCHI SAVOLI:
    {user_q}

    OMBORDA BOR MAHSULOTLAR (faqat shularni tavsiya qila olasiz):
    {json.dumps(WAREHOUSE_PRODUCTS, ensure_ascii=False)}

    MUHIM QOIDALAR (XAVFSIZLIK):
    1) Faqat o'g'it sifatida ishlatiladigan mahsulotlarni tavsiya qiling.
    - Quyidagilarni o'g'it sifatida tavsiya QILMANG (ular sanoat kimyoviylari yoki xavfli):
        поливинилхлорид, сода кальцинированная, серная кислота, натрий.
    2) "аммиак" xavfli: oddiy fermer uchun tavsiya qilinmaydi. Agar azot manbasi kerak bo'lsa,
    "мочевина (карбамид)", "аммиакли селитра", "раствор аммиачной селитры", "аммоний сулфат" ni afzal ko'ring.
    3) Agar savolda ekin turi yoki maydon (gektar) aniq bo'lmasa, avval aniqlashtiruvchi savol bering va hisob-kitob qilmang.

    HISOB-KITOB TALABI:
    - Foydalanuvchi maydoni (ha) bo'yicha o'g'it miqdorini hisoblab bering.
    - Aniq tuproq analizi yo'q bo'lsa, "diapazon" (min–max) ko'rinishida norma bering va jami miqdorni ham diapazon qilib hisoblang.
    - Hisob formulasi:
    jami_kg = norma_kg_ha * maydon_ha

    NUTRIENT MA'LUMOT (hisobda ishlatishingiz mumkin):
    - мочевина (карбамид): ~46% N
    - аммиакли селитра / раствор аммиачной селитры: ~34% N (eritma bo'lsa konsentratsiya farq qilishi mumkin — ehtiyotkor yozing)
    - аммоний сулфат: ~21% N
    - аммоний фосфат (аммофос): ~12% N va ~52% P2O5
    - суперфосфат: ~18–20% P2O5
    - калий хлорид: ~60% K2O

    CROP DEFAULT NORM (tuproq analizisiz, o'rtacha diapazon sifatida):
    - g'alla/bug'doy: N 120–180 kg/ha, P2O5 60–90 kg/ha, K2O 40–60 kg/ha
    - paxta: N 180–250 kg/ha, P2O5 100–150 kg/ha, K2O 60–100 kg/ha
    Agar boshqa ekin bo'lsa: ekinni aniqlashtirishni so'rang yoki "umumiy tavsiya" sifatida minimal xavfsiz diapazon yozing.

    NIMA CHIQARISHINGIZ KERAK (STRICT JSON):
    JSON quyidagi formatda bo'lsin va faqat JSON chiqaring:

    {{
    "status": "ok" yoki "need_more_info",
    "crop": "<aniqlangan ekin yoki null>",
    "area_ha": <son yoki null>,
    "final_answer": "<foydalanuvchiga chiroyli, tushunarli Uzbek javob>",
    "items": [
        {{
        "product": "<ombordagi mahsulot nomi>",
        "purpose": "<masalan: azot / fosfor / kaliy / kompleks>",
        "rate_kg_ha": "<masalan: 100-150 kg/ha>",
        "total_kg": "<masalan: 1000-1500 kg (maydon bo'yicha)>",
        "notes": "<qachon berish, bo'lib berish, ehtiyot choralari>"
        }}
    ],
    "warnings": ["<1-3 ta ogohlantirish>"]
    }}

    ESLATMA:
    - Siz chiqargan "final_answer" ichida items'dagi hisob-kitoblar va miqdorlar mos bo'lsin.
    - "items" faqat WAREHOUSE_PRODUCTS ro'yxatidagi nomlardan iborat bo'lsin.
    """.strip()

    raw = gemini(prompt).text.strip()

    data = _safe_json_load(raw)

    if not data:
        # fallback: LLM JSONni buzsa ham, userga biror javob qaytarib qo'yamiz
        state["final_answer"] = (
            "Fermer tavsiyasini tayyorlashda format xatosi yuz berdi. "
            "Iltimos, ekin turini va maydonni aniq yozing (masalan: “10 gektar g‘alla”)."
        )
        return {"is_db": False, "final_answer": state["final_answer"]}

    status = (data.get("status") or "").lower()

    # area_ha ni promptdan yoki regexdan to'ldirishga yordam:
    if data.get("area_ha") is None and area_ha is not None:
        data["area_ha"] = area_ha

    final_answer = data.get("final_answer")
    if not final_answer:
        # agar JSON bor-u final_answer bo'sh bo'lsa:
        final_answer = "Tavsiya tayyor. Ekin turi va maydon bo'yicha hisob-kitob qilindi."

    # /ask "answer" kalitiga shu qaytadi
    return {
        "is_db": False,
        "final_answer": final_answer
    }
