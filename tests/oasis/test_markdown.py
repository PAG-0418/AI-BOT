import json
from pathlib import Path
import pytest
from oasis.knowledge import load_knowledge,semantic_parts
from oasis.markdown import parse_markdown,import_bundle
from oasis.config import ROOT
from oasis.operator_api import Document


def markdown(language,body='Verified hotel knowledge.'):
    return f'+++\nid="example"\nlanguage="{language}"\nsource="reviewed local record"\ntitle="Example"\n+++\n# Topic\n\n'+body


def test_complete_bundle_is_validated_and_sources_preserved():
    d=Document.model_validate(import_bundle({lang:markdown(lang) for lang in ['en','ro','ru']}))
    assert d.id=='example' and d.source=='reviewed local record'
    assert all(text.startswith('Topic\n') for text in d.text.values())


@pytest.mark.parametrize('variant',['missing_language','wrong_id','wrong_language','script','missing_source'])
def test_malformed_or_unreviewable_bundle_rejected(variant):
    files={lang:markdown(lang) for lang in ['en','ro','ru']}
    if variant=='missing_language':del files['ru']
    elif variant=='wrong_id':files['ro']=files['ro'].replace('id="example"','id="foreign"')
    elif variant=='wrong_language':files['ru']=markdown('en')
    elif variant=='script':files['ru']=markdown('ru','<script>steal()</script>')
    else:files['ru']=files['ru'].replace('source="reviewed local record"','')
    with pytest.raises(ValueError):import_bundle(files)


def test_long_document_keeps_unchanged_paragraph_anchors_and_qualifications():
    a='A capacity rule and its qualification. '*30
    b='A different reviewed paragraph. '*30
    c='Another distinct paragraph and caveat. '*30
    first=semantic_parts(a+'\n\n'+b+'\n\n'+c)
    second=semantic_parts(a+'\n\n'+c+'\n\n'+b)
    assert len(first)==3 and dict(first)==dict(second)
    assert all('qualification' in text or 'paragraph' in text for _,text in first)


def test_oversized_single_rule_is_not_arbitrarily_cut():
    with pytest.raises(ValueError):semantic_parts('rule '*500)


def test_current_short_facts_keep_original_ids_and_archive_is_not_loaded(tmp_path):
    data=json.loads((ROOT/'knowledge/oasis/v1/documents.json').read_text(encoding='utf-8'))
    path=tmp_path/'kb.json';path.write_text(json.dumps(data),encoding='utf-8')
    _,before=load_knowledge(path);assert len(before)==45
    assert all(c.id.endswith(':0') for c in before)
    data['documents'][0]['archived']=True;path.write_text(json.dumps(data),encoding='utf-8')
    _,after=load_knowledge(path);assert len(after)==42
    assert all(c.document_id!='identity' for c in after)


def test_long_document_becomes_multiple_unique_chunks(tmp_path):
    data=json.loads((ROOT/'knowledge/oasis/v1/documents.json').read_text(encoding='utf-8'))
    doc=data['documents'][0]
    for language in ['en','ro','ru']:
        doc['text'][language]='First section with context. '*35+'\n\n'+'Second section with caveat. '*35
    path=tmp_path/'kb.json';path.write_text(json.dumps(data),encoding='utf-8')
    _,chunks=load_knowledge(path);selected=[c for c in chunks if c.document_id=='identity']
    assert len(selected)==6 and len({c.id for c in selected})==6


def test_long_chunk_selection_renders_only_that_approved_paragraph(tmp_path):
    from unittest.mock import Mock
    from dataclasses import replace
    from oasis.config import Settings
    from oasis.models import Question
    from oasis.service import RagService
    data=json.loads((ROOT/'knowledge/oasis/v1/documents.json').read_text(encoding='utf-8'))
    data['documents'][0]['text']['en']='First fact and qualification. '*35+'\n\n'+'Second independent fact. '*45
    path=tmp_path/'kb.json';path.write_text(json.dumps(data),encoding='utf-8')
    provider,store=Mock(),Mock();service=RagService(Settings(dsn='',api_key='',kb_path=path),provider,store)
    chunks=[c for c in service.chunks.values() if c.document_id=='identity' and c.language=='en']
    store.search.return_value=[{'chunk_id':c.id,'checksum':c.checksum,'similarity':.9} for c in chunks]
    provider.select.return_value=[chunks[1].id]
    answer=service.answer(Question(message='Second fact?'))
    assert answer.answer==chunks[1].content
    assert answer.sources[0].document_id=='identity'
