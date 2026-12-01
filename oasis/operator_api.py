"""Separate local operator API. Never mounted on the guest RAG or Java application."""
from contextlib import asynccontextmanager
from dataclasses import replace
import hmac
import json
import os
from typing import Literal
from pathlib import Path
from fastapi import FastAPI,Header,Depends,HTTPException,Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel,ConfigDict,Field,field_validator
from .config import Settings
from .providers import OllamaProviders
from .store import PgVectorStore,index_documents
from .publication import Publications,Conflict
from .markdown import import_bundle


class Document(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id:str=Field(pattern=r'^[a-z][a-z0-9-]{0,60}$')
    source:str=Field(min_length=1,max_length=1000)
    title:dict[str,str]
    text:dict[str,str]
    archived:bool=False

    @field_validator('title','text')
    @classmethod
    def three_languages(cls,value,info):
        limit=200 if info.field_name=='title' else 16000
        if set(value)!={'en','ro','ru'} or any(not s.strip() or len(s)>limit for s in value.values()):
            raise ValueError('Three nonempty bounded translations required')
        return value


class DraftRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    document:Document
    expected_revision:str=Field(pattern=r'^[a-f0-9]{64}$')


class Revision(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:int=Field(ge=0)


class Edit(Revision):document:Document


class Approval(Revision):
    reviewed:bool


class Expected(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_revision:str=Field(pattern=r'^[a-f0-9]{64}$')


class MarkdownImport(Expected):
    files:dict[str,str]


class Search(BaseModel):
    model_config=ConfigDict(extra='forbid')
    message:str=Field(min_length=1,max_length=1000)
    language:Literal['en','ro','ru']='en'
    limit:int=Field(default=6,ge=1,le=8)


def load_operator():
    from .control import PRIVATE,probe
    path=Path(os.environ['OASIS_OPERATOR_CONFIG']).resolve()
    if path!=PRIVATE/'operator.private.json':raise ValueError('Owner-only operator configuration required')
    config=json.loads(path.read_text(encoding='utf-8'))
    if len(config['operator_key'])<48:raise ValueError('Operator key required')
    settings=Settings.load(indexer=True)
    if hmac.compare_digest(settings.api_key.encode(),config['operator_key'].encode()):raise ValueError('Separate key required')
    provider=OllamaProviders(settings)
    def index(data,chunks):
        index_documents(replace(settings,collection=data['collection']),provider,chunks,require_new=True)
    def verify(data,chunks):
        store=PgVectorStore(replace(settings,collection=data['collection']))
        store.check(provider.fingerprint(settings.embedding_model));store.verify_contents(chunks)
    repo=Publications(settings.kb_path,PRIVATE/'operator-data',index,verify,
                      lambda:probe('http://127.0.0.1:8008/health')['status']=='unreachable')
    def search(message,language,limit):
        from .service import RagService
        runtime=replace(Settings.load(),top_k=limit)
        service=RagService(runtime,OllamaProviders(runtime),PgVectorStore(runtime))
        return {'knowledge_version':service.data['version'],'collection':runtime.collection,
                'results':[{'rank':i+1,'document_id':c.document_id,'chunk_id':c.id,
                    'score':score,'source':c.source,'title':c.title,'language':c.language}
                    for i,(c,score) in enumerate(service.retrieve(message,language))]}
    repo.search=search
    return repo,config['operator_key']


def create_app(repo=None,key=None):
    @asynccontextmanager
    async def lifespan(app):
        if repo is None:app.state.repo,app.state.key=load_operator()
        yield
    app=FastAPI(title='Oasis local knowledge operator',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.state.repo,app.state.key=repo,key
    def authorized(x_oasis_operator_key:str=Header(default='')):
        expected=app.state.key
        if not expected or not hmac.compare_digest(x_oasis_operator_key.encode(),expected.encode()):raise HTTPException(401,'unauthorized')
    @app.middleware('http')
    async def bounded(request,call_next):
        body=bytearray()
        async for part in request.stream():
            body.extend(part)
            if len(body)>262144:return JSONResponse({'code':'invalid_request'},status_code=413)
        request._body=bytes(body)
        try:response=await call_next(request)
        except Exception:return JSONResponse({'code':'publication_unavailable'},status_code=503)
        response.headers['Cache-Control']='no-store';return response
    @app.exception_handler(RequestValidationError)
    async def invalid(request,exc):return JSONResponse({'code':'invalid_request'},status_code=422)
    @app.exception_handler(Conflict)
    async def conflict(request,exc):return JSONResponse({'code':str(exc)},status_code=409)
    @app.exception_handler(KeyError)
    async def missing(request,exc):return JSONResponse({'code':'not_found'},status_code=404)
    @app.exception_handler(ValueError)
    async def value_error(request,exc):return JSONResponse({'code':'invalid_document'},status_code=422)
    @app.exception_handler(Exception)
    async def unavailable(request,exc):return JSONResponse({'code':'publication_unavailable'},status_code=503)
    @app.get('/operator/documents',dependencies=[Depends(authorized)])
    def documents():return app.state.repo.current()
    @app.post('/operator/search',dependencies=[Depends(authorized)])
    def search(body:Search):
        from .service import unsafe
        if not body.message.strip() or unsafe(body.message):raise ValueError('invalid_query')
        if app.state.repo.search is None:raise HTTPException(503,'search_unavailable')
        return app.state.repo.search(body.message,body.language,body.limit)
    @app.get('/operator/documents/{id}',dependencies=[Depends(authorized)])
    def document(id:str):
        state=app.state.repo.current();doc=next((d for d in state['knowledge']['documents'] if d['id']==id),None)
        if doc is None:raise KeyError('not_found')
        return {'revision':state['revision'],'document':doc}
    @app.post('/operator/drafts',dependencies=[Depends(authorized)],status_code=201)
    def draft(body:DraftRequest):return app.state.repo.draft(body.document.model_dump(),body.expected_revision)
    @app.post('/operator/import-markdown',dependencies=[Depends(authorized)],status_code=201)
    def markdown(body:MarkdownImport):
        doc=Document.model_validate(import_bundle(body.files))
        return app.state.repo.draft(doc.model_dump(),body.expected_revision)
    @app.get('/operator/drafts/{id}',dependencies=[Depends(authorized)])
    def get_draft(id:str):return app.state.repo.get_draft(id)
    @app.put('/operator/drafts/{id}',dependencies=[Depends(authorized)])
    def edit(id:str,body:Edit):return app.state.repo.update_draft(id,body.revision,body.document.model_dump())
    @app.post('/operator/drafts/{id}/approve',dependencies=[Depends(authorized)])
    def approve(id:str,body:Approval):
        if not body.reviewed:raise Conflict('explicit_review_required')
        return app.state.repo.approve(id,body.revision)
    @app.post('/operator/drafts/{id}/publish',dependencies=[Depends(authorized)])
    def publish(id:str,body:Revision):return app.state.repo.publish(id,body.revision)
    @app.post('/operator/documents/{id}/archive',dependencies=[Depends(authorized)],status_code=201)
    def archive(id:str,body:Expected):return app.state.repo.archive(id,body.expected_revision)
    @app.post('/operator/revisions/{id}/restore',dependencies=[Depends(authorized)])
    def restore(id:str,body:Expected):return app.state.repo.restore(id,body.expected_revision)
    return app


app=create_app()
