"""Local lifecycle control: no provisioning, migrations, indexing or foreign process kills.

python -m oasis.control status|start|stop
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request
import urllib.error
import uuid

ROOT=Path(__file__).resolve().parents[1]
WORKSPACE=ROOT.parent
PRIVATE=WORKSPACE/'.local/oasis-rag'
STATE=PRIVATE/'owned-processes.private.json'


def powershell(code):
    p=subprocess.run(['pwsh','-NoProfile','-Command',code],capture_output=True,text=True,
                     encoding='utf-8',timeout=20)
    if p.returncode:
        raise RuntimeError('Process inspection/control failed; no other action taken')
    return json.loads(p.stdout or 'null')


def process_info(pid):
    if not isinstance(pid,int) or pid<1:raise ValueError('Invalid PID')
    return powershell(f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'; if($p){{"
        "@{pid=[int]$p.ProcessId;parent=[int]$p.ParentProcessId;path=$p.ExecutablePath;"
        "command=$p.CommandLine;created=$p.CreationDate.ToUniversalTime().Ticks.ToString()}|ConvertTo-Json -Compress}")


def same_process(expected,current):
    return bool(current and all(expected.get(k)==current.get(k) for k in ('pid','path','command','created')))


def probe(url,key=None,expected_marker=None):
    try:
        headers={'X-Oasis-Key':key} if key else {}
        # These are loopback endpoints. Never route private service keys through
        # an OS/enterprise proxy inherited from the developer's environment.
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(urllib.request.Request(url,headers=headers),timeout=5) as r:
            body=r.read(32769)
            if len(body)>32768 and key:return {'status':'invalid_response'}
            if expected_marker and expected_marker.encode() not in body:return {'status':'unexpected_service'}
            return json.loads(body) if key else {'status':'up','http':r.status}
    except urllib.error.HTTPError as exc:
        return {'status':'not_ready' if exc.code==503 else 'http_error','http':exc.code}
    except Exception:
        return {'status':'unreachable'}


def runtime():
    value=json.loads((PRIVATE/'runtime.private.json').read_text(encoding='utf-8-sig'))
    if value['url']!='http://127.0.0.1:8008':raise RuntimeError('Unexpected local API URL')
    return value


def status():
    value=runtime()
    return {'api':probe(value['url']+'/health',value['api_key']),
            'rag':probe(value['url']+'/ready',value['api_key']),
            'website':probe('http://127.0.0.1:8086/mysql-catalog',expected_marker='Oasis of Comfort')}


def save(state):
    temp=STATE.with_suffix('.tmp')
    temp.write_text(json.dumps(state,indent=2),encoding='utf-8')
    temp.replace(STATE)


def launch(state,name,args,cwd):
    folder=ROOT/'output/oasis';folder.mkdir(exist_ok=True,parents=True)
    stamp=state['run_id']
    with (folder/f'{name}-{stamp}.log').open('ab') as out:
        child=subprocess.Popen(args,cwd=cwd,stdout=out,stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)
    # Journal the launcher immediately; child python processes are captured below.
    record=process_info(child.pid)
    if record:state['processes'].append(dict(record,service=name));save(state)
    return child


def capture_children(state):
    # The Windows venv python launcher may start a base-interpreter child.
    rows=powershell("@(Get-CimInstance Win32_Process | Where-Object {$_.Name -in 'python.exe','java.exe','ollama.exe'} | ForEach-Object {"
        "@{pid=[int]$_.ProcessId;parent=[int]$_.ParentProcessId;path=$_.ExecutablePath;command=$_.CommandLine;"
        "created=$_.CreationDate.ToUniversalTime().Ticks.ToString()}})|ConvertTo-Json -Compress") or []
    if isinstance(rows,dict):rows=[rows]
    current={row['pid']:row for row in rows}
    # Old journal PIDs may have been reused. A live, matching parent identity is
    # required before we can claim any of its children as our own.
    known={p['pid'] for p in state['processes'] if same_process(p,current.get(p['pid']))}
    for _ in range(3):
        for row in rows:
            if row['parent'] in known and row['pid'] not in known:
                parent=next(p for p in state['processes'] if p['pid']==row['parent'])
                state['processes'].append(dict(row,service=parent['service']));known.add(row['pid'])
    save(state)


def wait_for(check,seconds=60):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if check():return
        time.sleep(.5)
    raise RuntimeError('Readiness deadline exceeded; inspect Status and local logs. No cleanup performed.')


def start():
    if STATE.exists():
        state=json.loads(STATE.read_text(encoding='utf-8'))
    else:state={'run_id':uuid.uuid4().hex,'processes':[]}
    value=runtime()
    # Existing AI container only. Never docker run/up, reset a volume or touch MySQL.
    p=subprocess.run(['docker','inspect','--format','{{.Config.Image}}|{{.State.Running}}','at_postgres'],
                     capture_output=True,text=True,timeout=10)
    if p.returncode or 'pgvector' not in p.stdout:raise RuntimeError('Expected existing AI pgvector container required')
    if not p.stdout.strip().endswith('|true'):
        subprocess.run(['docker','start','at_postgres'],check=True,capture_output=True,timeout=20)
    if probe('http://127.0.0.1:11434/api/tags')['status']=='unreachable':
        ollama=Path(os.environ['LOCALAPPDATA'])/'Programs/Ollama/ollama.exe'
        launch(state,'ollama',[str(ollama),'serve'],ROOT)
    wait_for(lambda:probe('http://127.0.0.1:11434/api/tags').get('http')==200)
    health=probe(value['url']+'/health',value['api_key'])
    if health.get('status')=='unreachable':
        env_old=os.environ.get('OASIS_RAG_CONFIG')
        os.environ['OASIS_RAG_CONFIG']=str(PRIVATE/'runtime.private.json')
        os.environ['PYTHONUTF8']='1'
        try:launch(state,'rag',[str(ROOT/'venv/Scripts/python.exe'),'-m','uvicorn','oasis.api:app',
            '--host','127.0.0.1','--port','8008','--no-access-log'],ROOT)
        finally:
            if env_old is None:os.environ.pop('OASIS_RAG_CONFIG',None)
            else:os.environ['OASIS_RAG_CONFIG']=env_old
    elif not __import__('re').fullmatch(r'oasis-of-comfort-v1(?:-r[a-f0-9]{16})?',health.get('collection','')):
        raise RuntimeError('Port 8008 is occupied by another service; refusing takeover')
    try:
        wait_for(lambda:probe(value['url']+'/ready',value['api_key']).get('status')=='ready')
        if probe('http://127.0.0.1:8086/mysql-catalog',expected_marker='Oasis of Comfort').get('status')=='unreachable':
            # Existing launcher pins the MySQL identity and refuses duplicate ports.
            # Windows grandchildren can inherit anonymous PIPE handles even when
            # their stdout is redirected. Use a file and wait for pwsh itself,
            # otherwise communicate() may wait for the entire Java lifetime.
            log=ROOT/'output/oasis'/('java-launch-'+state['run_id']+'.log')
            with log.open('w',encoding='utf-8') as output:
                p=subprocess.Popen(['pwsh','-NoProfile','-File',str(WORKSPACE/'hotel-site/hotel-site/Start-OasisJava.ps1')],
                    stdout=output,stderr=output,creationflags=subprocess.CREATE_NO_WINDOW)
                code=p.wait(timeout=20)
            if code:raise RuntimeError('Java launcher failed; private details withheld')
            import re
            match=re.search(r'Java PID (\d+)',log.read_text(encoding='utf-8-sig'))
            if match:
                info=process_info(int(match.group(1)))
                if info:state['processes'].append(dict(info,service='java'));save(state)
        wait_for(lambda:probe('http://127.0.0.1:8086/mysql-catalog',expected_marker='Oasis of Comfort').get('http')==200)
    finally:capture_children(state)
    return status()


def stop(services=None):
    if not STATE.exists():return {'status':'nothing_owned','stopped':0}
    state=json.loads(STATE.read_text(encoding='utf-8'));stopped=0
    # Do not adopt any pre-existing listener. PID reuse is guarded by creation time,
    # executable and command line; stopped DB containers are deliberately untouched.
    ordered=sorted(enumerate(state['processes']),key=lambda item:({'java':0,'rag':1,'ollama':2}.get(item[1]['service'],3),-item[0]))
    for _,record in ordered:
        if services is not None and record['service'] not in services:continue
        if same_process(record,process_info(record['pid'])):
            pid=record['pid'];ticks=record['created']
            powershell(f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId={pid}';"
                f"if($p -and $p.CreationDate.ToUniversalTime().Ticks.ToString() -eq '{ticks}')"
                f"{{Stop-Process -Id {pid} -ErrorAction Stop}};@{{stopped=$true}}|ConvertTo-Json -Compress")
            stopped+=1
    state['processes']=[p for p in state['processes'] if services is not None and p['service'] not in services];save(state)
    return {'status':'stopped_owned_apps_only','stopped':stopped}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['start','status','stop','pause-rag']);args=parser.parse_args()
    try:print(json.dumps({'start':start,'status':status,'stop':stop,'pause-rag':lambda:stop({'rag'})}[args.action](),indent=2))
    except Exception as exc:
        # Never print arbitrary subprocess/provider/config exception strings.
        print(json.dumps({'status':'failed','code':'local_control_failed','hint':'Check prerequisite files, service readiness and output/oasis logs.'}))
        raise SystemExit(1) from None


if __name__=='__main__':main()
