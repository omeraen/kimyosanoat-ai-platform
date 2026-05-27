import psycopg2

DB_HOST = "192.168.1.24"
DB_PORT = 5432
DB_NAME = "kimyosanoatdb"
DB_USER = "read-user"
DB_PASS = "read-user"

def run_query(query: str):
    """SQL so‘rovni bajaradi va natijani qaytaradi (SELECT bo‘lsa rows + columns)."""
    try:
        with psycopg2.connect(
            dbname=DB_NAME,
            user=DB_USER,
            password=DB_PASS,
            host=DB_HOST,
            port=DB_PORT
        ) as conn:
            with conn.cursor() as cur:
                cur.execute(query)

                if query.strip().lower().startswith("select"):
                    rows = cur.fetchall()
                    columns = [desc[0] for desc in (cur.description or [])]
                    return {
                        "columns": columns,
                        "rows": rows
                    }

                conn.commit()
                return None

    except Exception as e:
        print(f"❌ Xatolik yuz berdi: {e}")
        return None


def get_connection():
    return psycopg2.connect(
        dbname="kimyosanoataidb",
        user="kimyosanoatai-user",
        password="39uWfFEy4qt9orC0MuuJ",
        host="192.168.1.24",
        port=5432,
    )