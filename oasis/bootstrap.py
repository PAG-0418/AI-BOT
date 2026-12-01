"""Explicit, additive local provisioning on the existing AI pgvector server only.

Does not connect to MySQL or read/write any legacy document table.
"""
import hashlib
import json
import secrets
import subprocess
from pathlib import Path
from psycopg2.extensions import adapt, make_dsn

WORKSPACE = Path(__file__).resolve().parents[2]
PRIVATE = WORKSPACE / ".local/oasis-rag/services.private.json"


def psql(database, sql):
    result = subprocess.run(["docker", "exec", "-i", "-u", "postgres", "at_postgres",
        "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "alex", "-d", database, "-At"],
        input=sql, text=True, encoding="utf-8", capture_output=True)
    if result.returncode:
        raise RuntimeError("Isolated AI PostgreSQL provisioning failed (details withheld)")
    return result.stdout.strip()


def main():
    if PRIVATE.exists():
        print("Private Oasis configuration already exists; provisioning not replayed.")
        return
    inventory = {"database": "at_data_db", "tables": psql("at_data_db",
        "SELECT schemaname||'.'||tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema');"),
        "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in sorted((WORKSPACE / "AI-BOT/files").glob("*.md"))}}
    if psql("postgres", "SELECT count(*) FROM pg_database WHERE datname='oasis_rag_v1'") != "0":
        raise RuntimeError("Database already exists without matching private config; refusing takeover")
    owner, reader = secrets.token_urlsafe(36), secrets.token_urlsafe(36)
    q = lambda s: adapt(s).getquoted().decode()
    psql("postgres", f"CREATE ROLE oasis_rag_indexer LOGIN PASSWORD {q(owner)};\n"
          f"CREATE ROLE oasis_rag_reader LOGIN PASSWORD {q(reader)};\n"
          "CREATE DATABASE oasis_rag_v1 OWNER oasis_rag_indexer;\n"
          "REVOKE ALL ON DATABASE oasis_rag_v1 FROM PUBLIC;\n"
          "GRANT CONNECT ON DATABASE oasis_rag_v1 TO oasis_rag_indexer,oasis_rag_reader;")
    psql("oasis_rag_v1", """
        CREATE EXTENSION vector;
        REVOKE CREATE ON SCHEMA public FROM PUBLIC;
        GRANT USAGE ON SCHEMA public TO oasis_rag_reader;
        SET ROLE oasis_rag_indexer;
        CREATE TABLE oasis_index(collection text PRIMARY KEY,model text NOT NULL,dimension int NOT NULL,digest text NOT NULL);
        CREATE TABLE oasis_chunks(
            collection text NOT NULL REFERENCES oasis_index(collection),
            chunk_id text NOT NULL,document_id text NOT NULL,language text NOT NULL CHECK(language IN ('en','ro','ru')),
            title text NOT NULL,content text NOT NULL,source text NOT NULL,checksum text NOT NULL,
            embedding vector(1024) NOT NULL,PRIMARY KEY(collection,chunk_id));
        GRANT SELECT ON oasis_index,oasis_chunks TO oasis_rag_reader;
    """)
    PRIVATE.parent.mkdir(parents=True, exist_ok=True)
    principal=subprocess.run(['whoami'],capture_output=True,text=True,check=True).stdout.strip()
    subprocess.run(['icacls',str(PRIVATE.parent),'/inheritance:r','/grant:r',principal+':(OI)(CI)F'],
                   capture_output=True,check=True)
    PRIVATE.write_text(json.dumps({"runtime_dsn": make_dsn(host="127.0.0.1",port=5433,
        dbname="oasis_rag_v1",user="oasis_rag_reader",password=reader),
        "indexer_dsn": make_dsn(host="127.0.0.1",port=5433,dbname="oasis_rag_v1",
        user="oasis_rag_indexer",password=owner), "api_key":secrets.token_urlsafe(48),
        "url":"http://127.0.0.1:8008", "embedding_model":"bge-m3:latest", "llm_model":"qwen3:4b"}, indent=2), encoding="utf-8")
    (PRIVATE.parent / "legacy-preservation.json").write_text(json.dumps(inventory,indent=2),encoding="utf-8")
    value = json.loads(PRIVATE.read_text(encoding="utf-8"))
    value.pop("indexer_dsn")
    (PRIVATE.parent / "runtime.private.json").write_text(json.dumps(value,indent=2),encoding="utf-8")
    print("Created isolated oasis_rag_v1 and least-privilege runtime reader. Old data untouched.")


if __name__ == "__main__":
    main()
