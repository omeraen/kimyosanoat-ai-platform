import time
from core.state import State
from core.gemini_client import gemini
from db.metadata_schema import METADATA_SCHEMA


def is_db_question(state: State):
    start = time.time()

    user_q = state['question']

    prompt = f"""
    Siz O'zbekiston Kimyosanoat platformasi uchun AI yordamchisiz.
    Sizning vazifangiz: foydalanuvchi savolini 3 toifadan biriga aniq ajratish.

    TOIFALAR:
    1) DB   — savol ma'lumotlar bazasi, jadvallar, schema, hisobot, zavodlar, qarzdorlik, tashkilot bo'limlari, INN, SQL natijalar, ombor/kontrakt/plan/fakt kabi platforma ma'lumotlariga aloqador bo'lsa.
    2) FARMER — savol fermerlar uchun agronomiya: ekin ekish, o'g'it tavsiya, gektar/maydon, hosil, sug'orish, urug', zararkunanda, agrotexnika kabi mavzu bo'lsa.
    3) CHAT — oddiy suhbat yoki umumiy savol bo'lib, na DB na FARMERga aniq kirmasa.

    QUYIDAGI DB SXEMA MAVJUD (faqat DB savollarni aniqlash uchun):
    {METADATA_SCHEMA}

    FOYDALANUVCHI SAVOLI:
    {user_q}

    QAT'IY TALAB:
    - Javob sifatida faqat bitta so'z qaytaring: DB yoki FARMER yoki CHAT
    - Hech qanday izoh yozmang.
    """.strip()

    response = gemini(prompt).text.strip().upper()

    if "FARMER" in response:
        out = {"is_db": False, "is_farmer": True}
    if "DB" in response:
        out = {"is_db": True, "is_farmer": False}
    if "CHAT" in response:
        out = {"is_db": False, "is_farmer": False}
    
    end = time.time()
    print(f"Savol routing aniqlash vaqti: {(end-start):.2f} | response={response}")

    return out

