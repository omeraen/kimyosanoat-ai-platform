import paramiko

if not hasattr(paramiko, 'DSSKey'):
    paramiko.DSSKey = paramiko.RSAKey

import psycopg2
from sshtunnel import SSHTunnelForwarder
from contextlib import contextmanager


# --- SSH KONFIGURATSIYA ---
SSH_PARAMS = {
    "ssh_address_or_host": ('198.163.207.58', 22),
    "ssh_username": 'kimyosanoatdb-user',
    "ssh_pkey": "./id_rsa.txt",
    "ssh_private_key_password": "10Xg^3k2_5Dd79a|vYfn",
    "remote_bind_address": ('192.168.1.24', 5432),
    "local_bind_address": ('127.0.0.1', 5433),
}
# --- RUN_QUERY UCHUN YANGI CREDENTIALS ---
READ_ONLY_DB_PARAMS = {
    "dbname": "kimyosanoatdb",
    "user": "read-user",
    "password": "read-user",
}

DEFAULT_DB_PARAMS = {
    "dbname": "kimyosanoataidb",
    "user": "kimyosanoatai-user",
    "password": "39uWfFEy4qt9orC0MuuJ",
}

_tunnel = None

def get_ssh_tunnel():
    global _tunnel
    if _tunnel is None or not _tunnel.is_active:
        _tunnel = SSHTunnelForwarder(**SSH_PARAMS)
        _tunnel.start()
        print(f"✅ SSH Tunnel ishga tushdi: localhost:{_tunnel.local_bind_port}")
    return _tunnel

@contextmanager
def get_connection(db_params=None):
    """
    Baza bilan ulanishni boshqarish uchun context manager.
    Agar db_params berilmasa, DEFAULT_DB_PARAMS ishlatiladi.
    """
    tunnel = get_ssh_tunnel()
    params = db_params if db_params else DEFAULT_DB_PARAMS
    
    conn = psycopg2.connect(
        **params,
        host=tunnel.local_bind_host,
        port=tunnel.local_bind_port,
        connect_timeout=10
    )
    try:
        yield conn
    finally:
        conn.close()

def run_query_finmodel_scenario(query: str):
    try:
        with get_connection(db_params=READ_ONLY_DB_PARAMS) as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
                conn.commit()
                return rows
    
    except Exception as e:
        return f"Xatolik yuz berdi {e}"
    

