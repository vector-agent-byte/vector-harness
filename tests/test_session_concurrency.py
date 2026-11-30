import asyncio
import threading
from pathlib import Path

import httpx

from tests.test_task_http import api
from vector_harness.agent.types import ProviderEvent
from vector_harness.agent.infrastructure.sessions import create_session, session_skills, set_session_skills


def create_module_sessions(client):
    agent = client.post('/api/sessions').json()['id']
    research = client.post('/api/deepresearch/tasks', json={'topic': 'concurrency'}).json()['id']
    config = client.get('/api/autoresearch/options').json()['defaults']
    config.update(dataPath='train.csv', target='label', description='concurrency')
    modeling = client.post('/api/autoresearch/tasks', json={'config': config}).json()['id']
    return agent, research, modeling


def test_running_lists_are_scoped_to_the_requested_module(tmp_path):
    with api(tmp_path) as (server, client):
        session_ids = create_module_sessions(client)
        for session_id in session_ids:
            assert server.runs.acquire(session_id)
        try:
            for endpoint, session_id in zip(
                ['/api/sessions?kind=agent', '/api/deepresearch/tasks', '/api/autoresearch/tasks'],
                session_ids,
            ):
                listed = client.get(endpoint).json()
                assert listed['running_ids'] == [session_id]
                assert listed['running_id'] == session_id
            assert set(client.get('/api/sessions').json()['running_ids']) == set(session_ids)
        finally:
            for session_id in session_ids:
                server.runs.release(session_id)


def test_concurrent_modules_and_same_module_runs_stop_independently(tmp_path):
    class WaitingProvider:
        async def stream(self, *, system, messages, tools):
            yield ProviderEvent(kind='text_delta', text='independent partial output')
            await asyncio.Event().wait()

    with api(tmp_path, WaitingProvider()) as (server, client):
        agent, research, modeling = create_module_sessions(client)
        second_agent = client.post('/api/sessions').json()['id']
        requests = [
            (agent, f'/api/sessions/{agent}/messages', {'text': 'first'}),
            (research, f'/api/deepresearch/tasks/{research}/run', {}),
            (modeling, f'/api/autoresearch/tasks/{modeling}/run', {}),
            (second_agent, f'/api/sessions/{second_agent}/messages', {'text': 'second'}),
        ]
        ready = {session_id: threading.Event() for session_id, _, _ in requests}
        responses = {}

        def run(session_id, endpoint, body):
            with httpx.Client(base_url=client.base_url, trust_env=False, timeout=10) as worker_client:
                with worker_client.stream('POST', endpoint, json=body) as response:
                    responses[session_id] = response.status_code
                    ready[session_id].set()
                    response.read()

        workers = [threading.Thread(target=run, args=request) for request in requests]
        try:
            for worker in workers:
                worker.start()
            for signal in ready.values():
                assert signal.wait(5)
            assert set(server.runs.running_ids) == set(ready)
            assert set(responses.values()) == {200}
            assert client.post(f'/api/sessions/{agent}/messages', json={'text': 'duplicate'}).status_code == 409
            assert client.post('/api/deepresearch/tasks', json={'topic': 'created while all run'}).status_code == 201
            assert client.post(f'/api/sessions/{agent}/stop').json() == {'stopped': True}
            workers[0].join(5)
            assert not workers[0].is_alive()
            assert set(server.runs.running_ids) == set(ready) - {agent}
            assert all(worker.is_alive() for worker in workers[1:])
        finally:
            for session_id in ready:
                server.runs.stop(session_id)
            for worker in workers:
                worker.join(5)


def test_session_file_updates_wait_only_for_their_own_readers(tmp_path, monkeypatch):
    first = create_session(tmp_path)
    second = create_session(tmp_path)
    reading = threading.Event()
    release_reader = threading.Event()
    writing = threading.Event()
    finished = threading.Event()
    failures = []
    original_read = Path.read_text
    original_replace = Path.replace

    def read(path, *args, **kwargs):
        if path.name == f'{first}.skills.json':
            reading.set()
            assert release_reader.wait(5)
        return original_read(path, *args, **kwargs)

    def replace(path, target):
        if Path(target).name == f'{first}.skills.json' and not release_reader.is_set():
            raise PermissionError('Windows file is open by another thread')
        return original_replace(path, target)

    def write():
        writing.set()
        try:
            set_session_skills(tmp_path, first, ['updated'])
        except Exception as error:
            failures.append(error)
        finally:
            finished.set()

    monkeypatch.setattr(Path, 'read_text', read)
    monkeypatch.setattr(Path, 'replace', replace)
    reader = threading.Thread(target=lambda: session_skills(tmp_path, first))
    writer = threading.Thread(target=write)
    reader.start()
    try:
        assert reading.wait(5)
        writer.start()
        assert writing.wait(5)
        set_session_skills(tmp_path, second, ['independent'])
        assert session_skills(tmp_path, second) == ['independent']
        assert not finished.wait(0.1)
    finally:
        release_reader.set()
        reader.join(5)
        if writer.ident is not None:
            writer.join(5)
    assert not failures
    assert session_skills(tmp_path, first) == ['updated']
