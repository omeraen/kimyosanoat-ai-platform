from langgraph.graph import StateGraph, END
from generate_table import format_table_raw, ai_table_meta
from nodes.chit_chat_answer import chit_chat_answer
from nodes.execute_sql import execute_sql
from nodes.generate_answer import generate_answer
from nodes.generate_sql import generate_sql
from nodes.is_db_question import is_db_question
from nodes.farmer_suggestion import farmer_suggestion
from core.state import State




workflow = StateGraph(State)
workflow.add_node("is_db_question", is_db_question)
workflow.add_node("generate_sql", generate_sql)
workflow.add_node("execute_sql", execute_sql)
workflow.add_node("generate_answer", generate_answer)
workflow.add_node("chit_chat_answer", chit_chat_answer)
workflow.add_node("format_table_raw", format_table_raw)
workflow.add_node("ai_table_meta", ai_table_meta)
workflow.add_node("farmer_suggestion", farmer_suggestion)

workflow.set_entry_point("is_db_question")

workflow.add_conditional_edges(
    "is_db_question",
    lambda state: "db" if state["is_db"] else ("farmer" if state.get("is_farmer") else "chat"),
    {
        "db": "generate_sql",
        "chat": "chit_chat_answer",
        "farmer": "farmer_suggestion"
    },
)

workflow.add_edge("generate_sql", "execute_sql")
workflow.add_edge("execute_sql", "format_table_raw")
workflow.add_edge("format_table_raw", "ai_table_meta")
workflow.add_edge("ai_table_meta", "generate_answer")
workflow.add_edge("generate_answer", END)
workflow.add_edge("chit_chat_answer", END)
workflow.add_edge("farmer_suggestion", END)

graph = workflow.compile()