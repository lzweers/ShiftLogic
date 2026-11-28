"""Single-process, temporary public demo. Never starts the local DB lifespan."""
import asyncio
import os
import secrets
import tempfile
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.routing import APIRoute
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles

from . import main as local
from .database import Base
from .management import ensure_skill_catalog
from .models import Worker, Shift, Event, Skill, LeaveRequest
from .seed import seed_demo

VERSION = '1.0.0'
COOKIE = 'shiftlogic_demo'
UNSAFE = {'POST', 'PUT', 'PATCH', 'DELETE'}
MAX_BODY = 16 * 1024
MAX_SESSIONS = 12
MAX_ACTIVE = 24
MAX_WRITES = 80
MAX_REQUESTS = 600
TTL = 30 * 60


@dataclass
class Demo:
    engine: object
    path: Path
    expires: float
    active: int = 0
    writes: int = 0
    requests: int = 0
    solves: int = 0


def new_demo(directory, ttl):
    path = Path(directory) / (secrets.token_hex(24) + '.sqlite')
    engine = create_engine(f'sqlite:///{path}', poolclass=NullPool,
                           connect_args={'check_same_thread': False, 'timeout': 5})
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            seed_demo(db)
            ensure_skill_catalog(db)
        return Demo(engine, path, monotonic() + ttl)
    except BaseException:
        engine.dispose()
        path.unlink(missing_ok=True)
        raise


def sandbox_db(request: Request):
    # Only the middleware can choose a session. No fallback to DATABASE_URL.
    demo = request.state.demo
    with Session(demo.engine, autoflush=False, expire_on_commit=False) as db:
        if request.method == 'POST':
            limits = {'/api/manage/workers': (Worker, 20), '/api/manage/shifts': (Shift, 24),
                      '/api/manage/events': (Event, 5), '/api/manage/skills': (Skill, 12),
                      '/api/leave/requests': (LeaveRequest, 40), '/api/leave/demo-2027': (LeaveRequest, 32)}
            if request.url.path in limits:
                model, limit = limits[request.url.path]
                if db.scalar(select(func.count()).select_from(model)) >= limit:
                    raise HTTPException(429, 'Demo-Datenlimit erreicht. Bitte Demo zurücksetzen.')
        yield db


class Store:
    def __init__(self, ttl, max_sessions):
        self.ttl, self.max_sessions = ttl, max_sessions
        self.sessions = {}
        self.created = deque()
        self.active = 0
        self.writing = False
        self.init_lock = asyncio.Lock()
        self.directory = None

    def remove(self, token):
        demo = self.sessions.pop(token)
        demo.engine.dispose()
        demo.path.unlink(missing_ok=True)
        for suffix in ('-journal', '-wal', '-shm'):
            Path(str(demo.path) + suffix).unlink(missing_ok=True)

    def sweep(self):
        now = monotonic()
        for token, demo in list(self.sessions.items()):
            if demo.expires <= now and not demo.active:
                self.remove(token)
        while self.created and self.created[0] <= now - 60:
            self.created.popleft()

    def get(self, token):
        demo = self.sessions.get(token)
        return demo if demo and demo.expires > monotonic() else None


def create_app(*, origin=None, secure=None, ttl=TTL, max_sessions=MAX_SESSIONS, static_dir=None):
    origin = (origin or os.getenv('SANDBOX_ORIGIN') or os.getenv('RENDER_EXTERNAL_URL') or 'http://localhost:5175').rstrip('/')
    parsed = urlsplit(origin)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        raise ValueError('SANDBOX_ORIGIN must be an absolute origin, without path')
    if parsed.scheme == 'http' and parsed.hostname not in ('localhost', '127.0.0.1'):
        raise ValueError('Public sandbox requires HTTPS')
    secure = parsed.scheme == 'https' if secure is None else secure
    store = Store(ttl, max_sessions)

    @asynccontextmanager
    async def lifespan(_app):
        with tempfile.TemporaryDirectory(prefix='shiftlogic-public-') as directory:
            store.directory = directory
            async def cleanup():
                while True:
                    await asyncio.sleep(30)
                    store.sweep()
            task = asyncio.create_task(cleanup())
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                for token in list(store.sessions):
                    store.remove(token)
                store.directory = None

    app = FastAPI(title='ShiftLogic Public Sandbox', version=VERSION, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store

    @app.get('/api/health')
    async def health():
        return {'status': 'ok', 'version': VERSION, 'sandbox': True}

    def status(demo):
        return {'active': bool(demo), 'remaining_seconds': max(0, int(demo.expires - monotonic())) if demo else 0,
                'ttl_seconds': ttl}

    @app.get('/api/demo/session')
    async def session(request: Request):
        return status(store.get(request.cookies.get(COOKIE)))

    @app.post('/api/demo/session')
    @app.post('/api/demo/reset')
    async def start(request: Request):
        async with store.init_lock:
            store.sweep()
            old_token = request.cookies.get(COOKIE)
            old = store.sessions.get(old_token)
            if request.url.path.endswith('/session') and store.get(old_token):
                return status(old)
            if old and old.active:
                raise HTTPException(409, 'Eine Anfrage läuft noch. Bitte erneut versuchen.')
            if len(store.created) >= 12:
                raise HTTPException(429, 'Die Demo ist stark ausgelastet. Bitte in einer Minute erneut versuchen.')
            if len(store.sessions) >= store.max_sessions and not old:
                raise HTTPException(503, 'Alle Demo-Plätze sind belegt. Bitte später erneut versuchen.')
            store.created.append(monotonic())
            if old:
                store.remove(old_token)
            demo = await run_in_threadpool(new_demo, store.directory, ttl)
            token = secrets.token_urlsafe(32)
            store.sessions[token] = demo
            response = JSONResponse(status(demo))
            response.set_cookie(COOKIE, token, max_age=ttl, httponly=True, secure=secure, samesite='strict', path='/')
            return response

    # Copy only API routes, not the local application's lifespan or CORS policy.
    router = APIRouter()
    router.routes.extend(r for r in local.app.routes if isinstance(r, APIRoute) and r.path != '/api/health')
    app.include_router(router)
    app.dependency_overrides[local.get_db] = sandbox_db
    if static_dir is not None:
        app.mount('/', StaticFiles(directory=static_dir, html=True, check_dir=False), name='frontend')

    # Pure ASGI guard: request budgets, bounded bodies and one global mutation
    # (including both solver endpoints) at a time. Hold until response completes.
    class Guard:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope['type'] != 'http':
                return await self.app(scope, receive, send)
            req = Request(scope)
            path, method = req.url.path, req.method
            is_api = path == '/api' or path.startswith('/api/')
            demo = None
            writing = False
            counted = False

            async def secure_send(message):
                if message['type'] == 'http.response.start':
                    headers = list(message.get('headers', []))
                    headers += [(b'x-content-type-options', b'nosniff'), (b'x-frame-options', b'DENY'),
                                (b'referrer-policy', b'no-referrer'),
                                (b'content-security-policy', b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")]
                    if is_api or path == '/':
                        headers.append((b'cache-control', b'no-store'))
                    message = {**message, 'headers': headers}
                await send(message)

            async def reject(code, detail):
                await JSONResponse({'detail': detail}, status_code=code)(scope, receive, secure_send)

            try:
                if not is_api:
                    return await self.app(scope, receive, secure_send)
                if len(scope.get('query_string', b'')) > 2048:
                    return await reject(414, 'Anfrage zu lang für die Demo.')
                if method in UNSAFE and req.headers.get('origin') != origin:
                    return await reject(403, 'Nur Anfragen von der Demo-Website sind erlaubt.')
                if req.headers.get('sec-fetch-site') == 'cross-site':
                    return await reject(403, 'Cross-Site-Anfrage abgewiesen.')
                if path == '/api/health':
                    return await self.app(scope, receive, secure_send)
                if store.active >= MAX_ACTIVE:
                    return await reject(503, 'Demo ausgelastet. Bitte erneut versuchen.')
                store.active += 1
                counted = True
                store.sweep()
                if method in UNSAFE:
                    chunks = bytearray()
                    deadline = monotonic() + 5
                    while True:
                        try:
                            msg = await asyncio.wait_for(receive(), timeout=max(0, deadline - monotonic()))
                        except TimeoutError:
                            return await reject(408, 'Zeitlimit beim Lesen der Anfrage erreicht.')
                        if msg['type'] == 'http.disconnect':
                            return
                        chunks.extend(msg.get('body', b''))
                        if len(chunks) > MAX_BODY:
                            return await reject(413, 'Anfrage zu groß für die Demo.')
                        if not msg.get('more_body'):
                            break
                    original_receive = receive
                    delivered = False
                    async def replay():
                        nonlocal delivered
                        if not delivered:
                            delivered = True
                            return {'type': 'http.request', 'body': bytes(chunks), 'more_body': False}
                        return await original_receive()
                    receive = replay
                if path in ('/api/demo/session', '/api/demo/reset'):
                    return await self.app(scope, receive, secure_send)
                candidate = store.get(req.cookies.get(COOKIE))
                if not candidate:
                    return await reject(401, 'Demo-Sitzung fehlt oder ist abgelaufen. Bitte Demo neu starten.')
                if candidate.active >= 6 or candidate.requests >= MAX_REQUESTS:
                    return await reject(429, 'Demo-Anfragelimit erreicht. Bitte warten oder Demo zurücksetzen.')
                if method in UNSAFE:
                    if candidate.writes >= MAX_WRITES:
                        return await reject(429, 'Demo-Änderungslimit erreicht. Bitte Demo zurücksetzen.')
                    solve = method == 'POST' and path in ('/api/plans/optimize', '/api/scenarios')
                    if solve and candidate.solves >= 15:
                        return await reject(429, 'Solver-Limit erreicht. Bitte Demo zurücksetzen.')
                    if store.writing:
                        return await reject(409, 'Eine Demo-Änderung läuft bereits. Bitte erneut versuchen.')
                    store.writing = writing = True
                    candidate.writes += 1
                    candidate.solves += int(solve)
                demo = candidate
                demo.active += 1
                demo.requests += 1
                scope.setdefault('state', {})['demo'] = demo
                await self.app(scope, receive, secure_send)
            finally:
                if demo is not None:
                    demo.active -= 1
                if writing:
                    store.writing = False
                if counted:
                    store.active -= 1
    app.add_middleware(Guard)
    return app


app = create_app(static_dir=os.getenv('FRONTEND_DIST', '/app/static'))
