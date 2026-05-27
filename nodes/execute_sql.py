import time
from db.connect_db_for_server import run_query
from core.extract_sql import extract_sql
from core.state import State

# SQL bajarish
def execute_sql(state: State):
    start = time.time()
    sql_query = extract_sql(state["sql_query"])
    res = run_query(sql_query)
    end = time.time()
    print(f"Databazadan {(end-start):.2f} sekundda javob olindi!")
    return {"sql_result": res}