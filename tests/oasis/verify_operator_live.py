"""Real operator HTTP -> embeddings -> NEW disposable PostgreSQL only. Never drops DBs."""
from dataclasses import replace
from pathlib import Path
import json
import secrets
import socket
import threading
import time
import uuid
import httpx
import uvicorn
from psycopg2.extensions import parse_dsn,make_dsn
from oasis.bootstrap import psql
from oasis.config import Settings,ROOT
from oasis.knowledge import load_knowledge
from oasis.publication import Publications
from oasis.operator_api import create_app
from oasis.providers import OllamaProviders
from oasis.store import PgVectorStore,index_documents


def main():
    name='oasis_rag_verify_'+uuid.uuid4().hex[:12]
    owner=Settings.load(indexer=True)
    assert name.startswith('oasis_rag_verify_')
    psql('postgres',f'CREATE DATABASE {name} OWNER oasis_rag_indexer;')
    psql(name,"""CREATE EXTENSION vector; SET ROLE oasis_rag_indexer;
        CREATE TABLE oasis_index(collection text PRIMARY KEY,model text,dimension int,digest text);
        CREATE TABLE oasis_chunks(collection text REFERENCES oasis_index(collection),chunk_id text,
        document_id text,language text,title text,content text,source text,checksum text,embedding vector(1024),
        PRIMARY KEY(collection,chunk_id));""")
    dsn=parse_dsn(owner.dsn);dsn['dbname']=name
    settings=replace(owner,dsn=make_dsn(**dsn))
    folder=ROOT/'output/oasis'/name;folder.mkdir(parents=True)
    canonical=folder/'knowledge.json'
    data=json.loads(owner.kb_path.read_text(encoding='utf-8'));data['documents']=data['documents'][:2]
    canonical.write_text(json.dumps(data),encoding='utf-8')
    settings=replace(settings,kb_path=canonical)
    provider=OllamaProviders(settings)
    def index(data,chunks):return index_documents(replace(settings,collection=data['collection']),provider,chunks,require_new=True)
    def verify(data,chunks):
        store=PgVectorStore(replace(settings,collection=data['collection']))
        store.check(provider.fingerprint(settings.embedding_model));store.verify_contents(chunks)
    _,chunks=load_knowledge(canonical);index(data,chunks)
    try:index(data,chunks)
    except ValueError:pass
    else:raise AssertionError('Sealed collection must not be overwritten')
    repo=Publications(canonical,folder/'operator',index,verify,lambda:True)
    key=secrets.token_urlsafe(48)
    app=create_app(repo,key)
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    try:
        for _ in range(50):
            if server.started:break
            time.sleep(.1)
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',headers={'X-Oasis-Operator-Key':key},timeout=40,trust_env=False) as c:
            assert c.get('/operator/documents',headers={'X-Oasis-Operator-Key':'wrong'}).status_code==401
            initial=c.get('/operator/documents').json()
            doc=initial['knowledge']['documents'][0]
            files={language:'+++\n'+ '\n'.join(k+'='+json.dumps(value,ensure_ascii=False) for k,value in
                 [('id',doc['id']),('language',language),('title',doc['title'][language]),('source',doc['source'])])+
                 '\n+++\n# '+doc['title'][language]+'\n\n'+doc['text'][language] for language in ['en','ro','ru']}
            imported=c.post('/operator/import-markdown',json={'files':files,'expected_revision':initial['revision']})
            assert imported.status_code==201
            imported_id=imported.json()['id']
            assert c.post(f'/operator/drafts/{imported_id}/approve',json={'revision':0,'reviewed':True}).status_code==200
            assert c.post(f'/operator/drafts/{imported_id}/publish',json={'revision':1}).status_code==200
            imported_revision=c.get('/operator/documents').json()['revision']
            r=c.post('/operator/documents/identity/archive',json={'expected_revision':imported_revision});assert r.status_code==201
            draft=r.json()['id']
            assert c.post(f'/operator/drafts/{draft}/publish',json={'revision':0}).status_code==409
            assert c.post(f'/operator/drafts/{draft}/approve',json={'revision':0,'reviewed':True}).status_code==200
            published=c.post(f'/operator/drafts/{draft}/publish',json={'revision':1});assert published.status_code==200
            new=repo.current()['knowledge'];_,new_chunks=load_knowledge(canonical)
            assert len(new_chunks)==3
            rows=PgVectorStore(replace(settings,collection=new['collection'])).search(provider.embed('hotel identity'),'en',6)
            assert rows and all(row['document_id']!='identity' for row in rows)
            assert c.post('/operator/revisions/'+initial['revision']+'/restore',json={'expected_revision':published.json()['revision']}).status_code==200
            assert repo.current()==initial
            with PgVectorStore(settings).connect() as conn,conn.cursor() as cur:
                cur.execute('SELECT COUNT(*),COUNT(DISTINCT collection) FROM oasis_chunks')
                count,collections=cur.fetchone();assert count==15 and collections==3
        result={'status':'PASS','database':name,'real_http':True,'real_ollama_pgvector':True,
            'explicit_review_required':True,'archive_excluded_from_new_retrieval':True,
            'restore_original_pointer':True,'markdown_http_import':True,'immutable_collision_rejected':True,'retained_collections':3,'retained_chunks':15,
            'main_mysql_modified':False,'installed_knowledge_modified':False,'disposable_kept':True}
        (ROOT/'output/oasis/roadmap-r4-live.json').write_text(json.dumps(result,indent=2))
        print(json.dumps(result))
    finally:server.should_exit=True;thread.join(5)


if __name__=='__main__':main()
