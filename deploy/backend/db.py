"""Conexión a MySQL con pool, mismo patrón que onpe-electoral."""
import os
import time
from contextlib import contextmanager

import mysql.connector
from mysql.connector import pooling

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "user": os.getenv("DB_USER", "siac_app"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "siac_jne_2026"),
    "charset": "utf8mb4",
    "use_unicode": True,
    "autocommit": False,
}

pool = pooling.MySQLConnectionPool(
    pool_name="siac_pool",
    pool_size=int(os.getenv("DB_POOL_SIZE", "10")),
    **DB_CONFIG,
)


@contextmanager
def get_connection():
    conn = None
    for _ in range(5):
        try:
            conn = pool.get_connection()
            break
        except Exception:
            time.sleep(0.2)
    if conn is None:
        conn = mysql.connector.connect(**DB_CONFIG)
    try:
        yield conn
    finally:
        try:
            conn.close()
        except Exception:
            pass


def execute_query(query, params=None):
    with get_connection() as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute(query, params or ())
        rows = cur.fetchall()
        cur.close()
        return rows


def execute_write(query, params=None):
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(query, params or ())
        conn.commit()
        last_id = cur.lastrowid
        cur.close()
        return last_id


def execute_many(query, seq_of_params):
    with get_connection() as conn:
        cur = conn.cursor()
        cur.executemany(query, seq_of_params)
        conn.commit()
        rowcount = cur.rowcount
        cur.close()
        return rowcount


def get_meta(clave, default=None):
    rows = execute_query("SELECT valor FROM metadata WHERE clave=%s", (clave,))
    return rows[0]["valor"] if rows else default


def set_meta(clave, valor):
    execute_write(
        "INSERT INTO metadata (clave, valor) VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE valor=VALUES(valor)",
        (clave, valor),
    )
