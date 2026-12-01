import json
from unittest.mock import Mock
import pytest
from oasis import control


def test_pid_reuse_and_modified_process_are_not_owned():
    row={'pid':100,'created':'1','path':'python','command':'oasis'}
    assert control.same_process(row,dict(row))
    assert not control.same_process(row,None)
    for key in row:
        changed=dict(row);changed[key]='different'
        assert not control.same_process(row,changed)


def test_stop_without_journal_never_stops_external_processes(monkeypatch,tmp_path):
    monkeypatch.setattr(control,'STATE',tmp_path/'missing')
    fn=Mock();monkeypatch.setattr(control,'powershell',fn)
    assert control.stop()['stopped']==0
    fn.assert_not_called()


def test_stop_only_exact_owned_identities_in_reverse_service_order(monkeypatch,tmp_path):
    rows=[dict(pid=i,created=str(i),path='path',command='command',service=s)
          for i,s in [(1,'ollama'),(2,'rag'),(3,'java'),(4,'rag')]]
    path=tmp_path/'state.json';path.write_text(json.dumps({'processes':rows}))
    monkeypatch.setattr(control,'STATE',path)
    # The former parent has exited/reused its PID. Its child remains owned.
    monkeypatch.setattr(control,'process_info',lambda pid:None if pid==2 else next(r for r in rows if r['pid']==pid))
    stop=Mock(return_value={});monkeypatch.setattr(control,'powershell',stop)
    assert control.stop()['stopped']==3
    commands=[c.args[0] for c in stop.call_args_list]
    assert 'Stop-Process -Id 3 ' in commands[0]
    assert 'Stop-Process -Id 4 ' in commands[1]
    assert 'Stop-Process -Id 1 ' in commands[2]
    assert json.loads(path.read_text())['processes']==[]


def test_start_does_not_take_over_wrong_container(monkeypatch):
    monkeypatch.setattr(control,'runtime',lambda:{'url':'http://127.0.0.1:8008','api_key':'x'*48})
    monkeypatch.setattr(control.subprocess,'run',Mock(return_value=Mock(returncode=0,stdout='mysql|true')))
    spawn=Mock();monkeypatch.setattr(control,'launch',spawn)
    with pytest.raises(RuntimeError):control.start()
    spawn.assert_not_called()


def test_reused_old_parent_pid_cannot_adopt_foreign_children(monkeypatch,tmp_path):
    old={'pid':10,'parent':1,'created':'old','path':'python','command':'oasis','service':'rag'}
    rows=[dict(old,created='new'),dict(old,pid=20,parent=10,created='child',command='other project')]
    monkeypatch.setattr(control,'powershell',lambda code:rows)
    monkeypatch.setattr(control,'STATE',tmp_path/'journal.json')
    state={'processes':[old]};control.capture_children(state)
    assert state['processes']==[old]


def test_unknown_website_is_not_reported_healthy(monkeypatch):
    response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
    response.read.return_value=b'<html>unrelated application</html>';response.status=200
    opener=Mock();opener.open.return_value=response
    monkeypatch.setattr(control.urllib.request,'build_opener',lambda *args:opener)
    assert control.probe('http://127.0.0.1:8086/mysql-catalog',expected_marker='Oasis of Comfort')['status']=='unexpected_service'


def test_pause_rag_keeps_java_ollama_owned_records(monkeypatch,tmp_path):
    rows=[dict(pid=i,created=str(i),path='path',command='command',service=s)
          for i,s in [(1,'ollama'),(2,'rag'),(3,'java')]]
    path=tmp_path/'state.json';path.write_text(json.dumps({'processes':rows}))
    monkeypatch.setattr(control,'STATE',path)
    monkeypatch.setattr(control,'process_info',lambda pid:next(r for r in rows if r['pid']==pid))
    stop=Mock(return_value={});monkeypatch.setattr(control,'powershell',stop)
    assert control.stop({'rag'})['stopped']==1
    assert [p['service'] for p in json.loads(path.read_text())['processes']]==['ollama','java']
    assert stop.call_count==1 and 'Stop-Process -Id 2 ' in stop.call_args.args[0]
