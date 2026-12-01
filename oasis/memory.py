"""Bounded, ephemeral topic memory. Never stores user messages, PII or LLM prose."""
from collections import OrderedDict
from threading import Lock
import time


class TopicMemory:
    def __init__(self,ttl=600,capacity=1000,clock=time.monotonic):
        self.ttl,self.capacity,self.clock=ttl,capacity,clock
        self.rows=OrderedDict();self.lock=Lock()

    def _expire(self):
        now=self.clock()
        for key in list(self.rows):
            if self.rows[key][0]<=now:del self.rows[key]

    def get(self,conversation,language):
        if not conversation:return ()
        with self.lock:
            self._expire()
            row=self.rows.get((str(conversation),language))
            return row[1] if row else ()

    def put(self,conversation,language,ids):
        if not conversation:return
        with self.lock:
            self._expire();key=(str(conversation),language)
            self.rows.pop(key,None)
            if not ids:return
            while len(self.rows)>=self.capacity:self.rows.popitem(last=False)
            self.rows[key]=(self.clock()+self.ttl,tuple(dict.fromkeys(ids))[:4])
