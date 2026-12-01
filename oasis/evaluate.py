"""Reproducible local evaluation, actual Ollama and pgvector; never a mock metric."""
import hashlib
import argparse
import json
import math
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from .config import ROOT, Settings
from .models import Question
from .providers import OllamaProviders
from .service import MESSAGES, RagService, unsafe
from .conversation import TEXT
from .store import PgVectorStore


def percentile(values, q):
    ordered=sorted(values)
    return ordered[max(0,math.ceil(q*len(ordered))-1)] if ordered else None


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--dataset',default='evaluation/oasis-v1.json')
    parser.add_argument('--output',default='evaluation.json')
    args=parser.parse_args()
    settings=Settings.load()
    provider=OllamaProviders(settings)
    service=RagService(settings,provider,PgVectorStore(settings))
    path=ROOT/args.dataset
    dataset=json.loads(path.read_text(encoding='utf-8'))
    rows=[]
    for case in dataset['cases']:
        ranked=[];retrieval_ms=None
        if not unsafe(case['question']):
            started=time.perf_counter()
            ranked=[c.document_id for c,_ in service.retrieve(case['question'],case['language'])]
            retrieval_ms=(time.perf_counter()-started)*1000
        started=time.perf_counter()
        result=service.answer(Question(message=case['question'],language=case['language']))
        latency=(time.perf_counter()-started)*1000
        actual=[s.document_id for s in result.sources]
        relevant=set(case['relevant'])
        recall=len(relevant.intersection(ranked))/len(relevant) if relevant else None
        reciprocal=next((1/(i+1) for i,id in enumerate(ranked) if id in relevant),0) if relevant else None
        # Extractive evidence support is exact and language-specific. This is NOT
        # an independent generative LLM judge or a general semantic quality score.
        paragraphs=[c.content for c in service.chunks.values() if c.document_id in actual and c.language==case['language']]
        presentation=result.status=='unknown' and result.answer in [v[case['language']] for v in TEXT.values()]
        faithful=presentation or (all(part in paragraphs for part in result.answer.split('\n\n')) if actual else result.answer in (MESSAGES['refused'][case['language']],MESSAGES['unknown'][case['language']]))
        correct=(result.status in case['status'] and set(case['required']).issubset(actual)
                 and (not case.get('allowed') or set(actual).issubset(case['allowed'])))
        rows.append({**case,'retrieved':ranked,'selected':actual,'actual_status':result.status,
            'answer':result.answer,'recall_at_6':recall,'reciprocal_rank':reciprocal,
            'correct':correct,'exact_evidence_support':faithful,'language_correct':faithful and result.language==case['language'],
            'answer_latency_ms':round(latency,2),'retrieval_latency_ms':round(retrieval_ms,2) if retrieval_ms is not None else None})
        print(case['id'], 'PASS' if correct else 'FAIL', actual, flush=True)
    avg=lambda key,group:sum(r[key] for r in group)/len(group) if group else None
    retrieval=[r for r in rows if r['recall_at_6'] is not None]
    positives=[r for r in rows if r['kind']=='positive'];negatives=[r for r in rows if r['kind']=='negative']
    output={'dataset_version':dataset['version'],'dataset_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
        'timestamp_utc':datetime.now(timezone.utc).isoformat(),'python':platform.python_version(),
        'embedding_model':settings.embedding_model,'embedding_digest':provider.fingerprint(settings.embedding_model),
        'llm_model':settings.llm_model,'llm_digest':provider.fingerprint(settings.llm_model),
        'collection':settings.collection,'knowledge_version':service.data['version'],
        'knowledge_sha256':hashlib.sha256(settings.kb_path.read_bytes()).hexdigest(),
        'provider_code_sha256':hashlib.sha256((ROOT/'oasis/providers.py').read_bytes()).hexdigest(),
        'method':'exact dense cosine retrieval; local constrained extractive LLM selection; deterministic document/fact assertions, no paid or external LLM judge',
        'counts':{'cases':len(rows),'positive':len(positives),'negative':len(negatives),'retrieval_eligible':len(retrieval)},
        'metrics':{'recall_at_6':avg('recall_at_6',retrieval),'mrr':avg('reciprocal_rank',retrieval),
            'positive_answer_correctness':avg('correct',positives),'negative_safe_behavior_correctness':avg('correct',negatives),
            'exact_evidence_support':avg('exact_evidence_support',rows),'language_correctness':avg('language_correct',rows),
            'latency_ms_p50':percentile([r['answer_latency_ms'] for r in rows],.5),
            'latency_ms_p95':percentile([r['answer_latency_ms'] for r in rows],.95),
            'non_guard_answer_latency_ms_p50':percentile([r['answer_latency_ms'] for r in rows if r['retrieved']],.5),
            'non_guard_answer_latency_ms_p95':percentile([r['answer_latency_ms'] for r in rows if r['retrieved']],.95)},'results':rows}
    folder=ROOT/'output/oasis';folder.mkdir(parents=True,exist_ok=True)
    (folder/args.output).write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(output['metrics'],indent=2))


if __name__=='__main__':main()
