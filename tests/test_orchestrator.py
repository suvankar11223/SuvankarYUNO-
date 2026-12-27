import asyncio, json
from yuno.db import Database
from yuno.orchestrator import EventHub, Orchestrator
from yuno.store import Store

class FakeProvider:
    def __init__(self): self.calls=0; self.started=asyncio.Event(); self.release=asyncio.Event()
    async def stream_text(self,messages,*,max_tokens=1200):
        self.calls+=1
        payload=json.loads(messages[1]['content'].split('\n',1)[1])
        resolutions=[{'message_id':m['id'],'status':'answered','replaced_by':None} for m in payload['current_unresolved_messages']]
        raw=json.dumps({'response':'fresh response','resolutions':resolutions,'actions':[],'facts':[]})
        if self.calls==1:
            self.started.set()
            split=max(15,len(raw)//2)
            yield raw[:split]
            await self.release.wait()
            yield raw[split:]
        else:
            yield raw

class FakeHub(EventHub):
    def __init__(self): super().__init__(); self.events=[]
    async def send(self,conversation_id,event): self.events.append(event)

def test_new_message_cancels_old_generation_and_fences_commit(tmp_path):
    async def scenario():
        db=Database(tmp_path/'orchestrator.sqlite3'); db.migrate(); store=Store(db)
        user=store.create_user('UTC'); conversation=store.create_conversation(user)
        hub=FakeHub(); orchestrator=Orchestrator(store,hub); provider=FakeProvider()
        orchestrator.local=provider; orchestrator.cloud=None
        first=await orchestrator.submit(user,conversation,'client-request-0001','First question',False)
        await provider.started.wait()
        second=await orchestrator.submit(user,conversation,'client-request-0002','Correction',False)
        await orchestrator.tasks[conversation]
        assert first.generation.generation_id!=second.generation.generation_id
        assert store.responses(user,conversation)==['fresh response']
        assert len([e for e in hub.events if e['type']=='generation.completed'])==1
    asyncio.run(scenario())


def test_duplicate_http_retry_does_not_cancel_original_generation(tmp_path):
    async def scenario():
        db=Database(tmp_path/'duplicate.sqlite3'); db.migrate(); store=Store(db)
        user=store.create_user('UTC'); conversation=store.create_conversation(user)
        hub=FakeHub(); orchestrator=Orchestrator(store,hub); provider=FakeProvider()
        orchestrator.local=provider; orchestrator.cloud=None
        first=await orchestrator.submit(user,conversation,'same-client-request-0001','One request',False)
        await provider.started.wait()
        duplicate=await orchestrator.submit(user,conversation,'same-client-request-0001','One request',False)
        assert duplicate.duplicate
        assert orchestrator.tasks[conversation] is not None
        provider.release.set()
        await orchestrator.tasks[conversation]
        assert store.responses(user,conversation)==['fresh response']
        assert provider.calls==1
    asyncio.run(scenario())

def test_failed_pending_turn_can_be_retried(tmp_path):
    async def scenario():
        db=Database(tmp_path/'retry.sqlite3'); db.migrate(); store=Store(db)
        user=store.create_user('UTC'); conversation=store.create_conversation(user)
        accepted=store.accept_message(user,conversation,'retry-client-request-01','Retry this')
        store.fail_attempt(accepted.generation,'injected failure',retry=False)
        hub=FakeHub(); orchestrator=Orchestrator(store,hub); provider=FakeProvider()
        orchestrator.local=provider; orchestrator.cloud=None
        assert await orchestrator.retry_pending(user,conversation)
        await provider.started.wait(); provider.release.set()
        await orchestrator.tasks[conversation]
        assert store.responses(user,conversation)==['fresh response']
    asyncio.run(scenario())
