"""Real retrieval-only experiment matrix. No writes, generation or paid judge."""
from dataclasses import replace
import hashlib
import json
import time
from .config import ROOT,Settings
from .knowledge import load_knowledge
from .providers import OllamaProviders
from .service import unsafe
from .store import PgVectorStore


def main():
    settings=Settings.load();provider=OllamaProviders(settings);store=PgVectorStore(settings)
    data,chunks=load_knowledge(settings.kb_path);approved={c.id:c for c in chunks}
    store.check(provider.fingerprint(settings.embedding_model))
    sets={name:json.loads((ROOT/path).read_text(encoding='utf-8')) for name,path in
          [('development','evaluation/oasis-v1.json'),('regression','evaluation/oasis-holdout-v1.json')]}
    cached={}
    for dataset in sets.values():
        for case in dataset['cases']:
            if unsafe(case['question']):continue
            key=(case['question'],case['language'])
            if key not in cached:
                start=time.perf_counter();rows=store.search(provider.embed(case['question']),case['language'],8)
                for row in rows:
                    c=approved.get(row['chunk_id'])
                    if c is None or c.checksum!=row['checksum']:raise RuntimeError('Manifest mismatch')
                cached[key]=(rows,round((time.perf_counter()-start)*1000,2))
    results=[]
    for k in (3,6,8):
        for threshold in (.35,.40,.45):
            for name,dataset in sets.items():
                measured=[]
                for case in dataset['cases']:
                    if not case['relevant'] or unsafe(case['question']):continue
                    rows,latency=cached[(case['question'],case['language'])]
                    retrieved=[r['document_id'] for r in rows[:k] if r['similarity']>=threshold]
                    relevant=set(case['relevant'])
                    measured.append({'id':case['id'],'retrieved':retrieved,
                        'recall':len(relevant.intersection(retrieved))/len(relevant),
                        'rr':next((1/(i+1) for i,id in enumerate(retrieved) if id in relevant),0)})
                results.append({'dataset':name,'k':k,'threshold':threshold,'cases':len(measured),
                    'recall':sum(r['recall'] for r in measured)/len(measured),
                    'mrr':sum(r['rr'] for r in measured)/len(measured),'rows':measured})
    output={'status':'measured','method':'Actual BGE-M3 and pgvector top8 cached per query; K/threshold sweeps filter the same dense ranking, no LLM-generation latency claimed',
        'knowledge_version':data['version'],'embedding_digest':provider.fingerprint(settings.embedding_model),
        'datasets':{n:hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest() for n,d in sets.items()},
        'decision':{'k':6,'threshold':.40,'reason':'Retain deployed baseline until broader unknown-topic calibration; these small sets measure recall, not a calibrated rejection probability.'},
        'results':results,'actual_embedding_queries':len(cached)}
    (ROOT/'output/oasis/roadmap-r6-matrix.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps([{k:r[k] for k in ['dataset','k','threshold','recall','mrr']} for r in results],indent=2))


if __name__=='__main__':main()
