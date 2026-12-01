"""Reviewed knowledge publication with immutable snapshots and blue/green indexes.

Only an offline operator process has indexer credentials. Runtime stays SELECT-only.
No historic document, collection or embedding is physically deleted.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import threading
import uuid
from .knowledge import load_knowledge


class Conflict(RuntimeError):pass


def digest(data):
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def atomic(path,data):
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    temp.replace(path)


class Publications:
    def __init__(self,canonical,folder,index,verify,offline,search=None):
        self.canonical,self.folder=Path(canonical),Path(folder)
        self.index,self.verify,self.offline=index,verify,offline
        self.search=search
        self.lock=threading.Lock()
        self.folder.mkdir(parents=True,exist_ok=True)
        for name in ['drafts','revisions']:(self.folder/name).mkdir(exist_ok=True)

    @contextmanager
    def locked(self):
        if not self.lock.acquire(blocking=False):raise Conflict('busy')
        handle=None
        try:
            handle=(self.folder/'publication.lock').open('a+b')
            handle.seek(0)
            if __import__('os').name=='nt':
                import msvcrt
                if handle.read(1)==b'':handle.write(b'0');handle.flush()
                handle.seek(0)
                try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                except OSError:raise Conflict('busy')
            else:
                import fcntl
                try:fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                except OSError:raise Conflict('busy')
            yield
        finally:
            if handle:handle.close()
            self.lock.release()

    def current(self):
        data=json.loads(self.canonical.read_text(encoding='utf-8'))
        return {'revision':digest(data),'knowledge':data}

    def _snapshot(self,data):
        ref=digest(data);path=self.folder/'revisions'/(ref+'.json')
        if not path.exists():atomic(path,data)
        return ref

    def _draft_path(self,id):
        if not re.fullmatch(r'[a-f0-9]{32}',id):raise KeyError('not_found')
        return self.folder/'drafts'/(id+'.json')

    def get_draft(self,id):
        try:return json.loads(self._draft_path(id).read_text(encoding='utf-8'))
        except FileNotFoundError:raise KeyError('not_found')

    def draft(self,document,base_revision):
        with self.locked():
            current=self.current()
            if current['revision']!=base_revision:raise Conflict('stale_revision')
            data=deepcopy(current['knowledge'])
            data['documents']=[d for d in data['documents'] if d['id']!=document['id']]+[document]
            id=uuid.uuid4().hex
            item={'id':id,'revision':0,'base_revision':base_revision,'status':'draft','knowledge':data}
            path=self._draft_path(id);atomic(path,item)
            try:self._validate(data)
            except Exception:
                # Invalid drafts remain private and cannot be approved/published.
                item['status']='invalid';atomic(path,item);raise ValueError('invalid_document')
            return item

    def update_draft(self,id,revision,document):
        with self.locked():
            item=self.get_draft(id)
            if item['revision']!=revision or item['status']=='published':raise Conflict('stale_revision')
            data=deepcopy(item['knowledge'])
            data['documents']=[d for d in data['documents'] if d['id']!=document['id']]+[document]
            self._validate(data)
            item.update(knowledge=data,status='draft',revision=revision+1)
            item.pop('reviewed_by',None)
            atomic(self._draft_path(id),item);return item

    def _validate(self,data):
        # Reuse the actual document loader. Files stay in the private operator area.
        path=self.folder/('validate-'+uuid.uuid4().hex+'.json');atomic(path,data)
        try:return load_knowledge(path)
        finally:path.unlink(missing_ok=True)

    def approve(self,id,revision):
        with self.locked():
            item=self.get_draft(id)
            if item['revision']!=revision or item['status']!='draft':raise Conflict('stale_or_invalid_draft')
            self._validate(item['knowledge'])
            item.update(status='approved',revision=revision+1,reviewed_by='local-knowledge-operator')
            atomic(self._draft_path(id),item);return item

    def publish(self,id,revision):
        with self.locked():
            item=self.get_draft(id);current=self.current()
            if item['revision']!=revision or item['status']!='approved':raise Conflict('review_required')
            if current['revision']!=item['base_revision']:raise Conflict('stale_revision')
            if not self.offline():raise Conflict('stop_rag_before_publication')
            old=current['knowledge'];self._snapshot(old)
            data=deepcopy(item['knowledge'])
            data['collection']='oasis-of-comfort-v1-r'+uuid.uuid4().hex[:16]
            data['version']=datetime.now(timezone.utc).strftime('%Y-%m-%d')+'.'+uuid.uuid4().hex[:8]
            _,chunks=self._validate(data)
            # Builds a NEW sealed collection. Failures leave the old pointer and
            # all old vectors intact; orphan builds are kept, never blindly purged.
            self.index(data,chunks)
            self.verify(data,chunks)
            self._snapshot(data)
            atomic(self.canonical,data)
            item.update(status='published',revision=revision+1,published_revision=digest(data))
            atomic(self._draft_path(id),item)
            return {'revision':digest(data),'collection':data['collection'],'restart_required':True}

    def archive(self,id,base_revision):
        data=self.current()['knowledge']
        document=next((deepcopy(d) for d in data['documents'] if d['id']==id),None)
        if document is None:raise KeyError('not_found')
        document['archived']=True
        return self.draft(document,base_revision)

    def restore(self,revision,expected_revision):
        if not re.fullmatch(r'[a-f0-9]{64}',revision):raise KeyError('not_found')
        with self.locked():
            if self.current()['revision']!=expected_revision:raise Conflict('stale_revision')
            if not self.offline():raise Conflict('stop_rag_before_publication')
            path=self.folder/'revisions'/(revision+'.json')
            try:data=json.loads(path.read_text(encoding='utf-8'))
            except FileNotFoundError:raise KeyError('not_found')
            if digest(data)!=revision:raise Conflict('snapshot_integrity')
            _,chunks=self._validate(data);self.verify(data,chunks)
            self._snapshot(self.current()['knowledge'])
            atomic(self.canonical,data)
            return {'revision':revision,'collection':data['collection'],'restart_required':True}
