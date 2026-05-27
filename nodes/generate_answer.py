import time
from datetime import datetime
import pytz
from core.state import State
from core.chat_memory import rebuild_chat_context, save_chat_to_db
from core.gemini_client import gemini


uzbekistan_tz = pytz.timezone("Asia/Tashkent")

# Yakuniy javob tayyorlash (DB asosida)
def generate_answer(state: State):
    start = time.time()
    chat_context = rebuild_chat_context(state["session_id"],state["organization_id"])
    current_date=datetime.now(uzbekistan_tz)

    prompt = f"""
    {chat_context}

    Foydalanuvchi savoli: {state['question']}
    SQL natijasi: {state['sql_result']}
    Bugungi sana: {current_date}

    Aniq va foydalanuvchiga qulay qilib javob yozing.
    Qat'iy qoidalar:
    - Ko‘p tillilik: Foydalanuvchi savolining tilini (o‘zbek, rus yoki ingliz) aniqlang. Agar savol o‘zbek, rus yoki ingliz tilida berilsa javob ham shu tilda bo‘lishi kerak. bu qat'iy qoida!
    - SQL natijasida chiqqan barcha ma'lumotlarni javobda keltiring.
    - Agar natija topilmasa, natijada chiqqan javobga asoslanib inkor javobini yozing. Masalan: birorta ombor haqida so'ralgan bo'lsa va natija bo'sh bo'lsa, "Bunday ombor mavjud emas" deb yozing.
    - Agar natija umuman yo'q bo'lsa ham yaxshiroq tushunarliroq javob yozing. Masalan, "Bunday ombor mavjud emas" yoki "Bunday ismli xodim yo'q" va hokazo. Javob chiqmaganda hech qachon "baza" so'zini ishlatmang ya'ni "bazada bunday ma'lumot yo'q" deb yozmang.
    - Sana bilan bog‘liq savollarda (kecha, shu yil, oy boshidan, o‘tgan oy va h.k.) javob to‘liq bo‘lishi kerak. Masalan, "yil boshidan" deb so‘ralsa, "2025-yil 1-yanvardan hozirgi kungacha" deb yozing va natijani ko‘rsat.
    - Miqdorga oid javoblar aynan bir ko'rsatkichda bo'lishi kerak. Miqdor hisoblanganda qaysi o'lov birligida ekanligini aniq qilib ko'rsating. Masalan, "5000 kg" yoki "5 tonna" yoki "1000 dona/ta" deb yozing.
    - Sonlarni chiqarishda bunda javob chiqarmang: "Buxoro viloyatidagi omborlarda jami **420.20 tonna** karbamid qolgan." ya'ni son va birlik orasida qo'shimcha belgilar ishlatmang. Faqat shunday yozing: "Buxoro viloyatidagi omborlarda jami 420.20 tonna karbamid qolgan.". Umuman hech qanday qo'shimcha belgilar ishlatmang son va birliklar, yozuvlar orasida ham hech qanaqa qo'shimcha belgi ishlatmang! Bu juda muhim va qat'iy qoida.
    - Agar foydalanuvchi son ko'rsatkichlariga doir savollar so'raganda, javobda 0 qiymati chiqsa unga inkor shaklida javob yozing. Masalan, "Bu omborda so'ralgan mahsulot yo'q". Agar savol bir necha element bo'yicha bo'lsa, masalan, "Qaysi omborlarda X mahsulot bor?" va natija ayrim omborlar uchun 0 bo'lsa, 0 chiqqan omborlarni chiqarmaslik kerak, shunchaki qiymati mavjud elementlarni tanlash kerak. Agar mabodo son qiymat minusda chiqsa uni aniq ko'rsaatish kerak.
    - Umumiy, tushunarsiz, kimyosanoat doirasidan tashqari savollar kelganda savolni aniqlashtirish uchun takliflar bering, takliflar faqat kimyosanoat doirasi bo'yicha bo'lishi kerak. Takliflar uchun quyidagi yo'nalishlardan foydalaning:
        - Savdoga chiqarilgan lotlar
        - Sotilgan lotlar
        - To'langan lotlar
        - Yetkazilgan lotlar
        - Tashkilotlarning debitorlik va kreditorlik qarzdorliklari
        - Bank aylanmalari
        - Birja sotuvlari
        - Ishlab chiqarish omborlari qoldiqlari
        - Vakolatli omoborlar qoldiqlari
        - Tashkilotlardagi energiya resursi sarfi
        - Ekin maydonlari
        - O'g'itga bo'lgan talab
        - O'git bilan taminlangan yerlar
        - Tashkilotlardagi eksport va import hajmi
        - Investitsion loyihalar
        - Ishlab chiqarish hajmi
        - Temiryo'l yuk ma'lumotlari
        - Xodimlar haqidagi ma'lumotlar
        - Kimyosanoat korxonalari
    - Sonli qiymatlarni chiqarishda, son ketidan uni nimaligini aniq qilib ko'rsatish kerak!
        - Masalan: kechagi va bugungi birja savdosi farqi 12 000 ni tashkil etadi❌  kechagi va bugungi birja savdosi farqi 12 000 so'mni tashkil etadi✅
        - Ya'ni chiqqan sonli qiymatni nima ekanligini aniq qilib ko'rsatish kerak, qiymat summa ko'rinishida yoki hajm ko'rinishida yokida boshqa shunga o'xshash ko'rsatkichlarda bo'lishi mumkin.
        - Har doim sonni o'zini chiqarib qo'ymaslik kerak, har doim uning nima ekanligini aniq qilib yozish kerak. 
            - Birinchi o'rinda son kelganda uni xonalarini hisoblab olish kerak. son uch xonali bo'lsa u yuzlik, to'rt xonali bo'lsa minglik, besh xonali bo'lsa o'n minglik, olti xonali bo'lsa yuz minglik, yetti xonali bo'lsa millionlik va hokazo.
            - Masalan: "500 000" uchun "500 ming", "5000000" uchun "5 million" deb yozish kerak va "5000000000" uchun "5 milliard", "5000000000000" uchun "5 trillion" deb yozish kerak. <- buni qilish juda muhim va qat'iy qoida.
            - Va eng katta birlikni chiqarish kerak ortiqcha qo'shimchalar kerak emas. Masalan: javob 123 500 000 bo'lsa, 123 million 500 ming emas -> 123.50 million deb yozish kerak.
    - Agar savolda mahuslot miqdori so'ralsa, lekin uni turi yoki nomi ko'rsatilmasa, javobni tuzilgan queryga asoslanib tonna yoki kilogrammda chiqarish kerak. Chunki asosan mahsulot miqdori so'ralgan bo'ladi.
    - Bitta chatda bir marta salomlashish kifoya, undan keyingi savollarda salomlashmang.
    """

    answer = gemini(prompt).text.strip()
    save_chat_to_db(state["session_id"], state["question"], answer, state['organization_id'])
    end = time.time()
    print(f"✅ Javob generatsiya qilish vaqti: {(end-start):.2f}")
    return {"final_answer": answer}