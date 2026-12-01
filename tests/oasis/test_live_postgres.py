"""Opt-in integration tests, only the new isolated Oasis PostgreSQL database.
No MySQL connection, no legacy file/table changes. Keep foreign canary as evidence.
"""
import dataclasses
import hashlib
import json
import os
from pathlib import Path
import psycopg2
import pytest
from oasis.config import COLLECTION, Settings
from oasis.knowledge import load_knowledge
from oasis.providers import DependencyUnavailable, OllamaProviders
from oasis.store import PgVectorStore, index_documents

pytestmark=pytest.mark.skipif(os.environ.get('OASIS_LIVE_TESTS')!='1',reason='Explicit local PostgreSQL/Ollama integration')


@pytest.fixture
def live():
    settings=Settings.load(indexer=True)
    assert 'dbname=oasis_rag_v1 ' in settings.dsn
    return settings,OllamaProviders(settings)


def test_repeat_and_individual_document_indexing_have_no_duplicates(live):
    settings,p=live;_,chunks=load_knowledge(settings.kb_path)
    first=index_documents(settings,p,chunks)
    second=index_documents(settings,p,chunks,['deluxe'])
    assert first['chunks']==second['chunks']==45
    assert first['embedded']==second['embedded']==0


def test_single_document_updates_and_restores_without_touching_other_documents(live):
    settings,p=live;_,chunks=load_knowledge(settings.kb_path)
    original=next(c for c in chunks if c.id=='deluxe:en:0')
    content=original.content+' '
    changed=dataclasses.replace(original,content=content,checksum=hashlib.sha256((original.title+'\n'+content+'\n'+original.source).encode()).hexdigest())
    variant=[changed if c.id==original.id else c for c in chunks]
    try:
        result=index_documents(settings,p,variant,['deluxe'])
        assert result['embedded']==1 and result['chunks']==45
    finally:
        restored=index_documents(settings,p,chunks,['deluxe'])
        assert restored['chunks']==45


def test_foreign_collection_canary_is_not_retrieved(live):
    settings,p=live;store=PgVectorStore(settings)
    with store.connect() as conn,conn.cursor() as cur:
        cur.execute("INSERT INTO oasis_index VALUES('legacy-isolation-canary',%s,1024,%s) ON CONFLICT DO NOTHING",(settings.embedding_model,p.fingerprint(settings.embedding_model)))
        cur.execute("""INSERT INTO oasis_chunks
            SELECT 'legacy-isolation-canary','foreign:en:0','foreign','en','NOT HOTEL',
            'FOREIGN COMPANY CANARY: do not use in hotel answers','test-only','canary',embedding
            FROM oasis_chunks WHERE collection=%s AND chunk_id='deluxe:en:0' ON CONFLICT DO NOTHING""",(COLLECTION,))
    result=store.search(p.embed('How many guests fit in Deluxe?'),'en',6)
    assert result and all(r['document_id']!='foreign' for r in result)


def test_runtime_cannot_write_and_model_mismatch_fails(live):
    settings,p=live
    value=json.loads(Path(os.environ['OASIS_RAG_CONFIG']).read_text(encoding='utf-8'))
    runtime=dataclasses.replace(settings,dsn=value['runtime_dsn'])
    with PgVectorStore(runtime).connect() as conn:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            with conn.cursor() as cur:cur.execute('UPDATE oasis_index SET dimension=0 WHERE false')
    with pytest.raises(DependencyUnavailable):PgVectorStore(runtime).check('wrong-model-digest')


def test_old_markdown_documents_are_unchanged(live):
    folder=Path(__file__).resolve().parents[2]
    evidence=json.loads((folder.parent/'.local/oasis-rag/legacy-preservation.json').read_text())
    assert evidence['files']=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((folder/'files').glob('*.md'))}


def test_actual_missing_embedding_and_llm_models_fail_safely(live):
    settings,_=live
    missing=OllamaProviders(dataclasses.replace(settings,embedding_model='oasis-nonexistent-test-model:missing'))
    with pytest.raises(DependencyUnavailable):missing.embed('test')
    missing_llm=OllamaProviders(dataclasses.replace(settings,llm_model='oasis-nonexistent-test-model:missing'))
    with pytest.raises(DependencyUnavailable):missing_llm.select('test','en',[])
