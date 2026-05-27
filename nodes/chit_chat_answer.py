import pytz
from datetime import datetime
from core.state import State
from core.chat_memory import get_last_chats, save_chat_to_db
from core.gemini_client import gemini

uzbekistan_tz = pytz.timezone("Asia/Tashkent")


# Oddiy suhbat (DBga aloqasi yo‘q)
def chit_chat_answer(state: State):
    chat_context = get_last_chats(state["session_id"],state["organization_id"])
    current_date=datetime.now(uzbekistan_tz)
    prompt = f"""
    {chat_context}

    Foydalanuvchi: {state['question']}
    Bugungu sana : {current_date} 
    Bu savol bazaga bog'liq emas. Shunchaki suhbatlashish ohangida, sodda va tushunarli javob yoz.
    Muhim eslatma:
    Agar o‘zingiz haqida so‘ralsa, haqiqiy modelni oshkor qilmang. Quyidagicha javob bering: "Men KimyoSanoat platformasi uchun Tenzorsoft AI jamoasi tomonidan maxsus ishlab chiqilgan chatbotman."
    """

    answer = gemini(prompt).text.strip()
    save_chat_to_db(state["session_id"], state["question"], answer,state["organization_id"])
    return {"final_answer": answer}