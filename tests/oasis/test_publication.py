from copy import deepcopy
import json
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from oasis.config import ROOT
from oasis.knowledge import load_knowledge
from oasis.publication import Publications,Conflict,digest
from oasis.operator_api import create_app


@pytest.fixture
def rig(tmp_path):
    data=json.loads((ROOT/'knowledge/oasis/v1/documents.json').read_text(encoding='utf-8'))
    data['documents']=data['documents'][:2]
    path=tmp_path/'canonical.json';path.write_text(json.dumps(data),encoding='utf-8')
    initial,chunks=load_knowledge(path)
    collections={initial['collection']:{c.id:c.checksum for c in chunks}}
    def index(data,chunks):collections[data['collection']]={c.id:c.checksum for c in chunks}
    def verify(data,chunks):assert collections[data['collection']]=={c.id:c.checksum for c in chunks}
    offline=[True]
    repo=Publications(path,tmp_path/'operator',index,verify,lambda:offline[0])
    doc=deepcopy(data['documents'][0]);doc['text']['en']+=' This is verified portfolio information.'
    with TestClient(create_app(repo,'o'*64)) as client:
        client.headers['X-Oasis-Operator-Key']='o'*64
        yield repo,client,doc,collections,offline


def draft_and_approve(rig):
    repo,c,doc,_,_=rig
    r=c.post('/operator/drafts',json={'document':doc,'expected_revision':repo.current()['revision']})
    assert r.status_code==201
    id=r.json()['id']
    a=c.post(f'/operator/drafts/{id}/approve',json={'revision':0,'reviewed':True})
    assert a.status_code==200
    return id,a.json()['revision']


def test_private_key_and_no_public_docs(rig):
    repo,c,doc,_,_=rig
    assert c.get('/operator/documents',headers={'X-Oasis-Operator-Key':'wrong'}).status_code==401
    assert c.get('/operator/documents').status_code==200
    assert c.get('/docs').status_code==404
    assert c.delete('/operator/documents/identity').status_code==405
    assert c.get('/operator/documents/identity').json()['document']['id']=='identity'


def test_draft_review_publish_and_restore_preserve_indexes(rig):
    repo,c,doc,collections,_=rig
    original=repo.current();id,revision=draft_and_approve(rig)
    assert repo.current()==original
    r=c.post(f'/operator/drafts/{id}/publish',json={'revision':revision})
    assert r.status_code==200 and r.json()['restart_required']
    assert len(collections)==2 and original['knowledge']['collection'] in collections
    current=repo.current();assert current['revision']!=original['revision']
    assert c.post('/operator/revisions/'+original['revision']+'/restore',json={'expected_revision':current['revision']}).status_code==200
    assert repo.current()==original and len(collections)==2


def test_archive_is_reviewed_and_does_not_delete_old_data(rig):
    repo,c,doc,collections,_=rig;original=repo.current()
    r=c.post('/operator/documents/identity/archive',json={'expected_revision':original['revision']})
    assert r.status_code==201;id=r.json()['id']
    assert len(repo.current()['knowledge']['documents'])==2
    assert c.post(f'/operator/drafts/{id}/publish',json={'revision':0}).status_code==409
    assert c.post(f'/operator/drafts/{id}/approve',json={'revision':0,'reviewed':True}).status_code==200
    assert c.post(f'/operator/drafts/{id}/publish',json={'revision':1}).status_code==200
    assert len(collections[repo.current()['knowledge']['collection']])==3
    assert len(collections[original['knowledge']['collection']])==6
    assert next(d for d in repo.current()['knowledge']['documents'] if d['id']=='identity')['archived']


def test_edit_invalidates_approval_and_stale_update_is_rejected(rig):
    repo,c,doc,_,_=rig;id,revision=draft_and_approve(rig)
    r=c.put(f'/operator/drafts/{id}',json={'revision':revision,'document':doc})
    assert r.status_code==200 and r.json()['status']=='draft'
    assert c.post(f'/operator/drafts/{id}/publish',json={'revision':revision+1}).status_code==409
    assert c.put(f'/operator/drafts/{id}',json={'revision':revision,'document':doc}).status_code==409


def test_optimistic_concurrent_publish_rejects_second_draft(rig):
    repo,c,doc,_,_=rig
    one,rev1=draft_and_approve(rig);two,rev2=draft_and_approve(rig)
    assert c.post(f'/operator/drafts/{one}/publish',json={'revision':rev1}).status_code==200
    assert c.post(f'/operator/drafts/{two}/publish',json={'revision':rev2}).status_code==409


def test_embedding_failure_keeps_original_pointer(rig):
    repo,c,doc,collections,_=rig;original=repo.current();id,revision=draft_and_approve(rig)
    repo.index=Mock(side_effect=RuntimeError('SECRET-PROVIDER-DETAILS'))
    r=c.post(f'/operator/drafts/{id}/publish',json={'revision':revision})
    assert r.status_code==503 and 'SECRET' not in r.text
    assert repo.current()==original and len(collections)==1


def test_publication_and_rollback_require_rag_offline(rig):
    repo,c,doc,_,offline=rig;id,revision=draft_and_approve(rig);offline[0]=False
    r=c.post(f'/operator/drafts/{id}/publish',json={'revision':revision})
    assert r.status_code==409 and r.json()['code']=='stop_rag_before_publication'


def test_invalid_input_missing_language_stale_revision_and_path_traversal(rig):
    repo,c,doc,_,_=rig
    bad=deepcopy(doc);bad['id']='../../files'
    assert c.post('/operator/drafts',json={'document':bad,'expected_revision':repo.current()['revision']}).status_code==422
    bad=deepcopy(doc);bad['text'].pop('ru')
    assert c.post('/operator/drafts',json={'document':bad,'expected_revision':repo.current()['revision']}).status_code==422
    assert c.post('/operator/drafts',json={'document':doc,'expected_revision':'0'*64}).status_code==409
    assert c.get('/operator/drafts/not-a-uuid').status_code==404


def test_existing_publication_lock_rejects_overlapping_operation(rig):
    repo,c,doc,_,_=rig
    with repo.locked():
        with pytest.raises(Conflict):repo.draft(doc,repo.current()['revision'])


def test_diagnostics_are_private_bounded_and_do_not_return_vectors(rig):
    repo,c,_,_,_=rig
    repo.search=Mock(return_value={'results':[{'document_id':'identity','score':.9}]})
    r=c.post('/operator/search',json={'message':'Hotel name?','language':'en','limit':3})
    assert r.status_code==200 and 'embedding' not in r.text
    assert c.post('/operator/search',json={'message':'Hotel name?','limit':99}).status_code==422
    assert c.post('/operator/search',json={'message':'My email is guest@example.invalid'}).status_code==422
    assert c.post('/operator/search',json={'message':'Hotel name?'},headers={'X-Oasis-Operator-Key':'wrong'}).status_code==401
