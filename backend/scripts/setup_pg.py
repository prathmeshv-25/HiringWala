"""
Local PostgreSQL Setup Script using Psycopg 3.
Initializes local dev user and database if running a local PostgreSQL instance.
"""

import os
import sys
from pathlib import Path
import psycopg

pg_host = os.environ.get("LOCAL_PG_HOST", "127.0.0.1")
pg_port = int(os.environ.get("LOCAL_PG_PORT", "5433"))
pg_admin_user = os.environ.get("LOCAL_PG_ADMIN_USER", "postgres")
pg_app_user = os.environ.get("LOCAL_PG_USER", "hiringwala_user")
pg_app_password = os.environ.get("LOCAL_PG_PASSWORD", "").strip()
pg_db_name = os.environ.get("LOCAL_PG_DB", "hiringwala_db")

if not pg_app_password:
    print("LOCAL_PG_PASSWORD must be set in environment variables (never hardcode passwords).")
    sys.exit(1)

try:
    with psycopg.connect(
        host=pg_host,
        port=pg_port,
        user=pg_admin_user,
        dbname="postgres",
        autocommit=True,
    ) as conn:
        with conn.cursor() as cur:
            # Check and create user
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s;", (pg_app_user,))
            if not cur.fetchone():
                cur.execute(
                    f'CREATE USER "{pg_app_user}" WITH PASSWORD %s;',
                    (pg_app_password,),
                )
                print(f"Created user {pg_app_user}")
            else:
                cur.execute(
                    f'ALTER USER "{pg_app_user}" WITH PASSWORD %s;',
                    (pg_app_password,),
                )
                print(f"Updated user {pg_app_user}")

            # Check and create database
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (pg_db_name,))
            if not cur.fetchone():
                cur.execute(f'CREATE DATABASE "{pg_db_name}" OWNER "{pg_app_user}";')
                print(f"Created database {pg_db_name}")
            else:
                print(f"Database {pg_db_name} already exists")

            cur.execute(f'GRANT ALL PRIVILEGES ON DATABASE "{pg_db_name}" TO "{pg_app_user}";')
            print("Granted privileges")
except Exception as e:
    print(f"Local PostgreSQL setup note: Could not connect to local port {pg_port} ({type(e).__name__}).")
    print("If you are using managed Supabase PostgreSQL, this local setup step is not required.")
