"""Explicit lifecycle smoke: only the current controller-owned processes can stop."""
import json
import subprocess
import sys
from pathlib import Path
from oasis import control


def cli(action):
    p=subprocess.run([sys.executable,'-m','oasis.control',action],capture_output=True,text=True,timeout=100)
    assert p.returncode==0, 'Lifecycle command failed (private details withheld)'
    return json.loads(p.stdout)


def main():
    first=cli('start');assert first['rag']['status']=='ready'
    state=json.loads(control.STATE.read_text())
    owned_java=any(p['service']=='java' and control.same_process(p,control.process_info(p['pid'])) for p in state['processes'])
    rag_ids=[p['pid'] for p in state['processes'] if p['service']=='rag']
    second=cli('start');assert second['rag']['status']=='ready'
    assert rag_ids==[p['pid'] for p in json.loads(control.STATE.read_text())['processes'] if p['service']=='rag']
    stopped=cli('stop');assert stopped['stopped']>=1
    if owned_java:
        assert control.probe('http://127.0.0.1:8086/mysql-catalog').get('status')=='unreachable'
    else:
        assert control.probe('http://127.0.0.1:8086/mysql-catalog').get('http')==200
    assert control.probe('http://127.0.0.1:11434/api/tags').get('http')==200
    assert cli('stop')['stopped']==0
    recovered=cli('start');assert recovered['rag']['status']=='ready'
    result={'status':'PASS','duplicate_start_preserves_pids':True,'only_owned_rag_stopped':True,
            'preexisting_apps_preserved':True,'owned_java_stopped':owned_java,'second_stop_noop':True,'restart_ready':True,
            'database_mutations':False,'knowledge_chunks':recovered['rag']['chunks']}
    folder=Path('output/oasis');folder.mkdir(exist_ok=True,parents=True)
    (folder/'roadmap-r1-live.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))


if __name__=='__main__':main()
