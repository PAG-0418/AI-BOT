from contextlib import contextmanager
import psycopg2
from .config import COLLECTION
from .providers import DependencyUnavailable


def vector_literal(vector):
    return "[" + ",".join(str(float(x)) for x in vector) + "]"


class PgVectorStore:
    """Runtime role has SELECT only on this DB. No at_data or cross-tenant search."""
    def __init__(self, settings):
        self.settings = settings

    @contextmanager
    def connect(self):
        conn=psycopg2.connect(self.settings.dsn,connect_timeout=3,options="-c statement_timeout=4000")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def check(self, fingerprint):
        try:
            with self.connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT model,dimension,digest FROM oasis_index WHERE collection=%s", (self.settings.collection,))
                row = cur.fetchone()
                if row != (self.settings.embedding_model, self.settings.dimension, fingerprint):
                    raise ValueError("Index/model mismatch; explicit reindex required")
        except Exception as exc:
            raise DependencyUnavailable("index_incompatible") from exc

    def verify_manifest(self, chunks):
        """Read-only readiness audit of the whole active collection, not a write probe."""
        try:
            with self.connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT current_database(),current_user")
                database,user=cur.fetchone()
                if database!='oasis_rag_v1' or user!='oasis_rag_reader':
                    raise ValueError('Unexpected runtime identity')
                cur.execute("""SELECT has_table_privilege(current_user,'oasis_chunks','SELECT'),
                    has_table_privilege(current_user,'oasis_chunks','INSERT,UPDATE,DELETE,TRUNCATE'),
                    has_table_privilege(current_user,'oasis_index','INSERT,UPDATE,DELETE,TRUNCATE')""")
                if cur.fetchone() != (True,False,False):
                    raise ValueError('Unexpected runtime permissions')
                cur.execute("SELECT chunk_id,checksum FROM oasis_chunks WHERE collection=%s",(self.settings.collection,))
                if dict(cur.fetchall()) != {c.id:c.checksum for c in chunks}:
                    raise ValueError('Published manifest mismatch')
        except Exception as exc:
            raise DependencyUnavailable('knowledge_not_ready') from exc

    def verify_contents(self,chunks):
        with self.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT chunk_id,checksum FROM oasis_chunks WHERE collection=%s',(self.settings.collection,))
            if dict(cur.fetchall())!={c.id:c.checksum for c in chunks}:
                raise DependencyUnavailable('knowledge_integrity')

    def search(self, vector, language, k):
        try:
            with self.connect() as conn, conn.cursor() as cur:
                literal = vector_literal(vector)
                # Exact dense cosine search. With 45 small chunks an approximate
                # ANN index would add complexity and could lower measured recall.
                cur.execute("""SELECT chunk_id,document_id,checksum,1-(embedding <=> %s::vector) similarity
                    FROM oasis_chunks WHERE collection=%s AND language=%s
                    ORDER BY embedding <=> %s::vector,chunk_id LIMIT %s""",
                    (literal, self.settings.collection, language, literal, k))
                return [{"chunk_id": r[0], "document_id": r[1], "checksum": r[2], "similarity": float(r[3])}
                        for r in cur.fetchall()]
        except Exception as exc:
            raise DependencyUnavailable("retrieval_unavailable") from exc


def index_documents(settings, provider, chunks, document_ids=None,require_new=False):
    store = PgVectorStore(settings)
    collection=settings.collection
    digest = provider.fingerprint(settings.embedding_model)
    chosen = [c for c in chunks if document_ids is None or c.document_id in document_ids]
    if document_ids and set(document_ids) != {c.document_id for c in chosen}:
        raise ValueError("Unknown document id")
    # Compute before opening transaction: embedding failure leaves old index intact.
    with store.connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT model,dimension,digest FROM oasis_index WHERE collection=%s", (collection,))
        previous = cur.fetchone()
        if require_new and previous:raise ValueError('Immutable collection already exists')
        if previous and previous != (settings.embedding_model, settings.dimension, digest):
            raise ValueError("Index/model mismatch: create a new explicitly versioned collection")
        cur.execute("SELECT chunk_id,checksum FROM oasis_chunks WHERE collection=%s", (collection,))
        existing = dict(cur.fetchall())
    changed = [(c, provider.embed(c.title + ". " + c.content)) for c in chosen if existing.get(c.id) != c.checksum]
    with store.connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(627006)")
        cur.execute("INSERT INTO oasis_index VALUES(%s,%s,%s,%s)"+('' if require_new else ' ON CONFLICT(collection) DO NOTHING'),
                    (collection, settings.embedding_model, settings.dimension, digest))
        cur.execute("SELECT model,dimension,digest FROM oasis_index WHERE collection=%s",(collection,))
        if cur.fetchone() != (settings.embedding_model,settings.dimension,digest):
            raise ValueError("Concurrent index/model change rejected")
        for c, vec in changed:
            cur.execute("""INSERT INTO oasis_chunks(collection,chunk_id,document_id,language,title,content,source,checksum,embedding)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)
                ON CONFLICT(collection,chunk_id) DO UPDATE SET title=EXCLUDED.title,content=EXCLUDED.content,
                source=EXCLUDED.source,checksum=EXCLUDED.checksum,embedding=EXCLUDED.embedding""",
                (collection,c.id,c.document_id,c.language,c.title,c.content,c.source,c.checksum,vector_literal(vec)))
        # Removed chunks of updated documents only. Never delete another collection.
        ids = sorted({c.document_id for c in chosen})
        cur.execute("DELETE FROM oasis_chunks WHERE collection=%s AND document_id=ANY(%s) AND NOT(chunk_id=ANY(%s))",
                    (collection, ids, [c.id for c in chosen]))
        cur.execute("SELECT count(*) FROM oasis_chunks WHERE collection=%s", (collection,))
        count = cur.fetchone()[0]
    return {"collection": collection,"documents": len({c.document_id for c in chunks}),
            "chunks": count,"embedded": len(changed),"embedding_model":settings.embedding_model,
            "dimension":settings.dimension,"model_digest":digest}
