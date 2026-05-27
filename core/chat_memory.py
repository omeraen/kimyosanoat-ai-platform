from db.connect_db_for_server import get_connection
from psycopg2.extras import RealDictCursor



def save_chat_to_db(session_id: str, question: str, answer: str, organization_id: int):
    if not organization_id:
        organization_id=0
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO chat_history1 (session_id, user_question, assistant_answer, organization_id)
                VALUES (%s, %s, %s, %s)
            """, (session_id, question, answer, organization_id))
            conn.commit()



def get_last_chats(session_id: str, organization_id: int, limit: int = 10):
    if not organization_id:
        organization_id=0
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT user_question, assistant_answer
                FROM chat_history1
                WHERE session_id = %s AND organization_id=%s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (session_id, organization_id, limit)
            )
            rows = cur.fetchall()
    return rows


def rebuild_chat_context(session_id: str, organization_id: int, limit: int = 10) -> str:
    rows = get_last_chats(session_id, organization_id, limit)
    if not organization_id:
        organization_id=0
    if not rows:
        return ""

    # eng eski → eng yangi tartibda
    rows = list(reversed(rows))
    context_lines = []
    for i, r in enumerate(rows, 1):
        context_lines.append(f"User{i}: {r['user_question']}")
        context_lines.append(f"Assistant{i}: {r['assistant_answer']}")

    context_text = "\n".join(context_lines).strip()
    return f"Oldingi suhbat tarixi:\n{context_text}\n\nEndi tabiiy ravishda javob bering, ushbu kontekst bilan davomiylikni saqlang."
