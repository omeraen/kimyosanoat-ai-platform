
class State(dict):
    question: str
    sql_query: str
    sql_result: list
    final_answer: str
    session_id: str
    is_db: bool
    organization_id:int
    table: dict
    table_raw: dict
