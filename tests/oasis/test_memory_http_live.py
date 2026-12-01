"""Three real multilingual conversations, in addition to 30 deterministic routing cases."""
import os
import json
import uuid
from pathlib import Path
import httpx
import pytest

pytestmark=pytest.mark.skipif(os.environ.get('OASIS_HTTP_TESTS')!='1',reason='Real local HTTP stack required')


FOLLOWUPS={
    'en':['And for four guests?','What about four adults?','How about two adults and two children?',
          'And a family of four?','What about a party of four people?','How about 4 adults together?',
          'And two parents with two children?','What about accommodation for four?',
          'And a group of 4 guests?','How about one adult and three children?'],
    'ro':['Dar pentru patru oaspeți?','Și patru adulți?','Dar doi adulți și doi copii?',
          'Și o familie de patru persoane?','Dar un grup de patru persoane?','Și 4 adulți împreună?',
          'Dar doi părinți cu doi copii?','Și cazarea pentru patru?',
          'Dar un grup de 4 oaspeți?','Și un adult cu trei copii?'],
    'ru':['А для четырёх человек?','А четверо взрослых?','А двое взрослых и двое детей?',
          'А семья из четырёх человек?','А группа из четырёх гостей?','А 4 взрослых вместе?',
          'А двое родителей с двумя детьми?','А размещение для четверых?',
          'А группа из 4 человек?','А один взрослый и трое детей?']}
FIRST={'en':'How many guests can stay in Deluxe?','ro':'Câți oaspeți încap în Deluxe?','ru':'Сколько гостей в Deluxe?'}


@pytest.mark.parametrize('lang,first,followup',[(lang,FIRST[lang],q) for lang,queries in FOLLOWUPS.items() for q in queries])
def test_real_contextual_retrieval(lang,first,followup):
    v=json.loads(Path(os.environ['OASIS_RAG_CONFIG']).read_text(encoding='utf-8-sig'))
    token=uuid.uuid4().hex
    with httpx.Client(base_url=v['url'],headers={'X-Oasis-Key':v['api_key']},timeout=45,trust_env=False) as c:
        one=c.post('/v1/answer',json={'message':first,'language':lang,'conversation_id':token})
        assert one.status_code==200 and any(s['document_id']=='deluxe' for s in one.json()['sources'])
        two=c.post('/v1/answer',json={'message':followup,'language':lang,'conversation_id':token})
        assert two.status_code==200 and two.json()['language']==lang
        assert any(s['document_id']=='suite' for s in two.json()['sources'])
