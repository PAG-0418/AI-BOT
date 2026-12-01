"""Actual local pipeline, with provider call counters and private diagnostic reasons."""
import json
import hashlib
import time
from .config import ROOT,Settings
from .providers import OllamaProviders
from .store import PgVectorStore
from .service import RagService
from .models import Question
from .conversation import TEXT


def main():
    settings=Settings.load();provider=OllamaProviders(settings)
    counters={'embedding':0,'llm':0}
    embed,select=provider.embed,provider.select
    def measured_embed(text):counters['embedding']+=1;return embed(text)
    def measured_select(*args):counters['llm']+=1;return select(*args)
    provider.embed,provider.select=measured_embed,measured_select
    service=RagService(settings,provider,PgVectorStore(settings))
    path=ROOT/'evaluation/conversation-v1.json';dataset=json.loads(path.read_text(encoding='utf-8'))
    rows=[]
    for case in dataset['cases']:
        before=dict(counters);start=time.perf_counter()
        answer=service.answer(Question(message=case['message'],language=case['lang']))
        calls={key:counters[key]-before[key] for key in counters}
        passed=answer.language==case['lang']
        if case.get('intent'):
            passed=passed and answer.diagnostic==case['intent'] and not any(calls.values())
            if case['intent']!='safety':passed=passed and answer.answer==TEXT[case['intent']][case['lang']]
        elif case.get('document'):
            passed=passed and calls['embedding']==1 and case['document'] in [s.document_id for s in answer.sources]
        else:passed=passed and answer.status==case['status']
        rows.append({**case,'passed':passed,'answer':answer.answer,'status':answer.status,
            'diagnostic_reason':answer.diagnostic,'calls':calls,'sources':[s.document_id for s in answer.sources],
            'latency_ms':round((time.perf_counter()-start)*1000,2)})
    result={'dataset_version':dataset['version'],'dataset_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'actual_local_pipeline':True,'cases':len(rows),'passed':sum(r['passed'] for r in rows),
            'provider_calls':counters,'results':rows}
    (ROOT/'output/oasis/conversation-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'cases':result['cases'],'passed':result['passed'],'provider_calls':counters}))
    if result['passed']!=result['cases']:raise SystemExit(1)


if __name__=='__main__':main()
