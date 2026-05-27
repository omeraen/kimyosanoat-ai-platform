import os
import re
import json
import time
import asyncio
import secrets
import shutil
import mimetypes
import httpx
from typing import Optional
from pydantic import BaseModel
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi import FastAPI, HTTPException, UploadFile, File, Depends, Form, status
from fastapi.middleware.cors import CORSMiddleware
from core.graph import graph
from core.chat_memory import get_last_chats, save_chat_to_db
from core.extract_sql import extract_sql
from core.gemini_client import client
from finmodel.finmodel import ScenarioInput, ScenarioOutput, SYSTEM_PROMPT
from google import genai
from google.genai import types
from finmodel.finmodel_db import run_query_finmodel_scenario
from finmodel.finmodel_url_sanitize import sanitize_source_url, is_banned_or_redirect
from bank_analysis.main import ContractAnalyzer


security = HTTPBasic()



app = FastAPI(title="LLM-SQL API", version="1.4 (Session Memory + ChitChat)")

class UserCrerds(BaseModel):
    role: str  # ROLE_USER = PUBLIC; ROLE_ORGANIZATION = ORG;
    organization_id: Optional[int]  # null if PUBLIC
    inn: Optional[str]  # null if PUBLIC
    name: Optional[str]  # null if PUBLIC


class QueryRequest(BaseModel):
    session_id: str
    question: str
    usercreds: Optional[UserCrerds] = None


BASIC_AUTH_USERNAME = os.getenv("BASIC_AUTH_USERNAME", "ai-admin")
BASIC_AUTH_PASSWORD = os.getenv("BASIC_AUTH_PASSWORD", "admin123")

def basic_auth(credentials: HTTPBasicCredentials = Depends(security)):
    ok_user = secrets.compare_digest(credentials.username, BASIC_AUTH_USERNAME)
    ok_pass = secrets.compare_digest(credentials.password, BASIC_AUTH_PASSWORD)

    if not (ok_user and ok_pass):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized"
        )
    
    return credentials.username

# @app.post("/stt")
# async def speech_to_text(file: UploadFile = File(...), _:str = Depends(basic_auth)):
#     start = time.time()

#     ALLOWED_MIME_TYPES = ["audio/mpeg", "audio/wav", "audio/ogg", "audio/x-wav"]

#     mime_type = file.content_type

#     if not mime_type or mime_type not in ALLOWED_MIME_TYPES:
#         mime_type, _  = mimetypes.guess_type(file.filename)

#     if mime_type not in ALLOWED_MIME_TYPES:
#         raise HTTPException(
#             status_code=400,
#             detail=f"Noto'g'ri fayl formati: {mime_type}. Faqat MP3, WAV va OGG qabul qilinadi."
#         )

#     temp_path = f"temp_{file.filename}"

#     try:
#         with open(temp_path, "wb") as buffer:
#             shutil.copyfileobj(file.file, buffer)
        
#         upload_file = client.files.upload(
#             file=temp_path,
#             config={'mime_type': mime_type}
#         )

#         response = client.models.generate_content(
#             model="gemini-2.0-flash",
#             contents=[
#                 "Ushbu audio faylni matnga o'girib ber (Transkripsiya). Faqat matnni o'zini qaytar.",
#                 upload_file
#             ]
#         )
        
#         end = time.time()
#         print(f"STT uchun ketgan vaqt: {(end - start):.2f}")
#         return {
#             "filename": file.filename,
#             "mime_type": mime_type,
#             "text": response.text,
#             "time": f"{(end - start):.2f}"
#         }
    
#     except Exception as e:
#         raise HTTPException(status_code=500, detail=f"Serverda xatolik: {str(e)}")
    
#     finally:
#         if os.path.exists(temp_path):
#             os.remove(temp_path)


STT_URL = "https://084f-213-230-74-74.ngrok-free.app/transcribe"

@app.post("/stt")
async def stt_proxy(file: UploadFile = File(...), _: str = Depends(basic_auth)):
    # oddiy validatsiya
    if not file:
        raise HTTPException(status_code=400, detail="audio file majburiy")

    # ko'p STT servislari audio/* kutadi
    if file.content_type and not file.content_type.startswith("audio/"):
        # baribir yuborib ko'rsa ham bo'ladi, lekin xatoni oldinroq chiqaramiz
        raise HTTPException(status_code=400, detail=f"Noto'g'ri content-type: {file.content_type}")

    try:
        audio_bytes = await file.read()

        # STT API multipart/form-data kutadi deb hisoblaymiz.
        # Field nomi ko'pincha "file" bo'ladi.
        files = {
            "file": (file.filename or "audio.wav", audio_bytes, file.content_type or "application/octet-stream")
        }

        timeout = httpx.Timeout(connect=10.0, read=120.0, write=120.0, pool=10.0)

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(STT_URL, files=files)

        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"STT service xatolik qaytardi: {resp.status_code} | {resp.text[:300]}"
            )

        data = resp.json()

        # Siz aytgan format:
        # { "transkript": str, "time": int }
        transkript = data.get("transkript")
        t = data.get("time")

        if not transkript:
            raise HTTPException(status_code=502, detail=f"STT response'da 'transkript' topilmadi: {data}")

        return {"transkript": transkript, "time": t}

    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"STT servicega ulanishda xatolik: {str(e)}")
    except ValueError:
        raise HTTPException(status_code=502, detail="STT service JSON qaytarmadi")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"STT proxy xatolik: {str(e)}")


@app.post("/ask")
async def ask_llm(req: QueryRequest, _:str = Depends(basic_auth)):
    start = time.time()

    org = req.usercreds
    if org is None:
        raise HTTPException(status_code=400, detail="usercreds kerak")

    role = org.role
    if role not in ["ROLE_USER", "ROLE_ORGANIZATION", "ROLE_FARMER"]:
        raise HTTPException(status_code=400, detail="Noto'g'ri role qiymati")

    if role == "ROLE_ORGANIZATION":
        if org.organization_id is None:
            raise HTTPException(status_code=400, detail="organization_id talab qilinadi")
        if org.inn is None:
            raise HTTPException(status_code=400, detail="INN talab qilinadi")
        if org.name is None:
            raise HTTPException(status_code=400, detail="Tashkilot nomi talab qilinadi")

    organization_id = org.organization_id if role == "ROLE_ORGANIZATION" else 0

    history = get_last_chats(
        session_id=req.session_id,
        organization_id=organization_id
    )

    if role == "ROLE_ORGANIZATION":
        user_question_for_graph = f"""
    Tashkilot haqida ma'lumot:
    - Nomi: {org.name}
    - Organization ID: {org.organization_id}
    - INN: {org.inn}
    - Foydalanuvchi roli: {org.role}

    Ish jarayoni:
    - Har doimgidek odatiy graphlarni bajarish kerak.
    - is_db_question orqali savol db ga aloqadorligi tekshiriladi
    - agar aloqador bo'lsa: generate_sql -> execute_sql -> generate_answer
    - agar aloqador bo'lmasa: chit_chat_answer

    Qat'iy qoidalar:
    1) Faqat ushbu tashkilotga tegishli ma'lumotlar bo'yicha javob bering.
    2) Agar savol umumiy bo'lsa, uni ushbu tashkilot kontekstida deb qabul qiling.
    3) Hech qachon boshqa tashkilotlar ma'lumotlari bo‘yicha javob bermang.
    4) Kontekstdan chiqmay ishlang.

    Oldingi suhbatlar:
    {history}

    Foydalanuvchi savoli:
    {req.question}
    """.strip()
    else:
        user_question_for_graph = req.question

    try:
        result = await asyncio.to_thread(
            graph.invoke,
            {
                "session_id": req.session_id,
                "question": user_question_for_graph,
                "organization_id": organization_id
            }
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Graph invoke xatosi: {e}")

    answer = result.get("final_answer")

    save_chat_to_db(
        session_id=req.session_id,
        organization_id=organization_id,
        question=req.question,
        answer=answer
    )

    end = time.time()
    print(f"⌛ AI umumiy javob bergan vaqt: {(end - start):.2f} sekund")

    return {
        "query": extract_sql(result.get("sql_query")) if result.get("sql_query") else None,
        "answer": answer,
        "organization": org.name if role == "ROLE_ORGANIZATION" else None,
        "query_result": result.get("sql_result"),
        "table": result.get("table"),
        "time": end - start
    }




app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # Yoki aniq domeningiz
    allow_credentials=True,
    allow_methods=["*"], # Bu barcha metodlarga, jumladan OPTIONS'ga ham ruxsat beradi
    allow_headers=["*"],
)


def make_unique_codes(new_code, existing_codes):
    if new_code not in existing_codes:
        return new_code
    
    counter = 1
    original_code = new_code

    while f"{original_code}_{counter}" in existing_codes:
        counter += 1
    
    return f"{original_code}_{counter}"

@app.post("/generate-scenario", response_model=ScenarioOutput)
async def generate_scenario(input_data: ScenarioInput, _:str = Depends(basic_auth)):
    raw_codes = run_query_finmodel_scenario("SELECT code FROM finmodel_scenario;")
    existing_codes = [c[0] for c in raw_codes] if raw_codes else []
    print(f"Existing codes: {existing_codes}")

    example_schema = {
        "meta": {
            "title": "",
            "scenarioType": "",
            "year": 2026,
            "organizationId": input_data.organizationId,
            "notes": "",
            "confidence": 0.0
        },
        "toggles": {
            "includeInvestments": True,
            "investmentProjectIds": [],
            "includeDebt": True,
            "debtInstrumentIds": []
        },
        "assumptions": [
            {
            "key": "FX_USD_UZS",
            "scope": "YEAR",
            "year": 2026,
            "value": 13500.0,
            "unit": "UZS",
            "reason": "1) Tanlangan qiymat: 13500 UZS. 2) Manbada: ... 3) Tanlash usuli: ... 4) Moslik: ...",
            "source": "https://cbu.uz/uz/..."
            },
            {
            "key": "TAX_RATE",
            "scope": "YEAR",
            "year": 2026,
            "value": 15,
            "unit": "%",
            "reason": "1) Tanlangan qiymat: 15%. 2) Manbada: ... 3) Tanlash usuli: ... 4) Moslik: ...",
            "source": "https://..."
            },
            {
            "key": "DEBT_TO_EBITDA_LIMIT_1",
            "scope": "YEAR",
            "year": 2026,
            "value": 4,
            "unit": "X",
            "reason": "1) Tanlangan qiymat: 4 marta (qarz EBITDA’dan 4 baravar). 2) Manbada: ... 3) Tanlash usuli: ... 4) Moslik: ...",
            "source": "https://..."
            },
            {
            "key": "UNIT_COST_FACTOR_LOW",
            "scope": "YEAR",
            "year": 2026,
            "value": 105,
            "unit": "%",
            "reason": "1) Tanlangan qiymat: 105%. 2) Manbada: ... 3) Tanlash usuli: ... 4) Moslik: ...",
            "source": "https://..."
            }
        ],
        "constraintsApplied": []
        }


    schema_json_str = json.dumps(example_schema, indent=2)

    user_prompt = f"""
    Quyidagilar uchun moliyaviy JSON stsenariysini yarating:
    Tashkilot identifikatori: {input_data.organizationId}
    Tavsif: {input_data.description}

    Javobingizni quyidagi sxema asosida to'ldiring:
    {schema_json_str}

    Talab:
    1. Javob FAQAT JSON formatida bo'lsin.
    2. ScenarioOutput sxemasiga qat'iy amal qiling.
    3. scenarioType ni "BASE_YYYY", "OPTIMISTIC_YYYY", "PESSIMISTIC_YYYY" formatida aniqlang.
    4. Har bir raqamni asoslash uchun Google Search orqali internetdan qidiring.
    5. Har bir assumption uchun 'unit' (o'lchov birligi) maydonini aniqlang. 
       - Masalan: kurslar uchun "UZS", nisbatlar (ratio) uchun "%" yoki "RATIO", 
       - Muddatlar uchun "DAYS", qarz koeffitsientlari uchun "X".
    6. **MUHIM** 'source' maydoniga faqatgina original saytning TO'G'RIDAN-TO'G'RI URL manzilini (direct link) yozing. 
    7. 'vertexaisearch' bilan boshlanadigan redirect linklarni ishlatish QAT'IYAN TAQIQLANADI. Faqat yakuniy maqsadli URL yozilsin
    """

    try:
        start = time.time()
        google_search_tool = types.Tool(
            google_search=types.GoogleSearch()
        )

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=user_prompt,
            config=genai.types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                tools=[google_search_tool],
                temperature=0.5
            )
        )

        text = response.text
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0]
        elif "```" in text:
            text = text.split("```")[1].split("```")[0]
        
        json_data = json.loads(text.strip())

        ai_code = json_data.get("meta", {}).get("scenarioType")
        if ai_code:
            unique_code = make_unique_codes(ai_code, existing_codes)
            json_data["meta"]["scenarioType"] = unique_code
            print(f"Original Code: {ai_code} -> Unique Code: {unique_code}")

        for a in json_data.get("assumptions", []):
            raw = a.get("source", "")
            cleaned = sanitize_source_url(raw, resolve_redirects=False)
            a["source"] = cleaned

            if not cleaned or is_banned_or_redirect(raw):
                pass

        print(f"ketgan vaqt: {time.time() - start}")
        
        # Pydantic validatsiyadan o'tkazish
        return ScenarioOutput(**json_data)
    
    except Exception as e:
        print(f"Xatolik yuz berdi: {e}")
        raise HTTPException(status_code=500, detail=str(e))




try:
    analyzer = ContractAnalyzer()
except Exception as e:
    analyzer = None
    _init_error = str(e)

@app.post("/analyze-contract")
async def analyze_multipart(
    org_name: str = Form(...),
    org_inn: str = Form(...),
    file: UploadFile = File(...),
    output_lang: str = Form("uz"),
    _: str = Depends(basic_auth)
):
    if analyzer is None:
        raise HTTPException(status_code=500, detail=f"Analyzer init error: {_init_error}")

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Empty file")

    result = analyzer.analyze_file_bytes(
        file_bytes=file_bytes,
        filename=file.filename or "document",
        content_type=file.content_type,
        org_name=org_name,
        org_inn=org_inn,
        output_lang=output_lang,
    )

    out = result.model_dump()
    out["org_name"] = org_name
    out["org_inn"] = org_inn
    return out
