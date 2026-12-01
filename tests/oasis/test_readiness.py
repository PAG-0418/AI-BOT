from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from oasis.api import create_app
from oasis.config import Settings
from oasis.service import RagService
from oasis.providers import DependencyUnavailable


@pytest.fixture
def rig():
    provider,store=Mock(),Mock()
    provider.fingerprint.return_value='digest'
    service=RagService(Settings(dsn='',api_key='x'*48),provider,store)
    return service,provider,store


def test_readiness_checks_manifest_models_without_generating(rig):
    service,provider,store=rig
    with TestClient(create_app(service,'x'*48)) as client:
        assert client.get('/ready').status_code==401
        result=client.get('/ready',headers={'X-Oasis-Key':'x'*48})
        assert result.status_code==200 and result.json()['chunks']==45
    store.verify_manifest.assert_called_once()
    assert provider.fingerprint.call_count==2
    provider.embed.assert_not_called();provider.select.assert_not_called()


@pytest.mark.parametrize('component',['model','index','manifest'])
def test_dependencies_fail_closed_without_breaking_liveness(rig,component):
    service,provider,store=rig
    target={'model':provider.fingerprint,'index':store.check,'manifest':store.verify_manifest}[component]
    target.side_effect=DependencyUnavailable('private host credentials MUST NOT LEAK')
    with TestClient(create_app(service,'x'*48)) as client:
        headers={'X-Oasis-Key':'x'*48}
        assert client.get('/health',headers=headers).status_code==200
        result=client.get('/ready',headers=headers)
        assert result.status_code==503 and result.json()=={'status':'not_ready'}
        assert 'private' not in result.text


def test_changed_published_snapshot_requires_restart(rig,monkeypatch,tmp_path):
    from dataclasses import replace
    import json
    service,provider,store=rig
    path=tmp_path/'knowledge.json'
    changed=dict(service.data);changed['version']='next'
    path.write_text(json.dumps(changed),encoding='utf-8')
    service.settings=replace(service.settings,kb_path=path)
    with TestClient(create_app(service,'x'*48)) as client:
        assert client.get('/ready',headers={'X-Oasis-Key':'x'*48}).status_code==503
    provider.embed.assert_not_called()
