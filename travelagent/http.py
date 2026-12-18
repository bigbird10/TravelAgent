"""Local HTTP entry point for the travel workflow."""

import asyncio
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import datetime
import json
import logging
from pathlib import Path
from re import fullmatch
from time import perf_counter
from uuid import uuid4
from zoneinfo import ZoneInfo

from .contracts.sessions import CreateSessionRequest, PreferenceCategory, SessionCursor, SessionScope, normalize_preference
from .runtime import ModelOutputError, ModelServiceError
from .session import AccountUnavailable, PreferenceRevisionConflict, RequestConflict, SessionUnavailable, StaleState
from .telemetry import provider_operation, request_id_context


logger = logging.getLogger(__name__)


def _register_ui_artwork(app):
    from fastapi.responses import FileResponse

    @app.get("/assets/travel-dawn.jpg", include_in_schema=False)
    def travel_dawn_artwork():
        return FileResponse(Path(__file__).with_name("travel-dawn.jpg"), media_type="image/jpeg")


def create_app(workflow, extract_intent):
    from fastapi import FastAPI, Header, HTTPException, Request, Response
    from fastapi.responses import FileResponse

    @asynccontextmanager
    async def lifespan(app):
        async def clean_context():
            while True:
                await asyncio.sleep(60)
                await asyncio.to_thread(workflow.store.purge_expired_context)

        cleanup = asyncio.create_task(clean_context())
        try:
            yield
        finally:
            cleanup.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup

    app = FastAPI(title="TravelAgent", lifespan=lifespan)
    _register_ui_artwork(app)

    @app.middleware("http")
    async def measure_request(request: Request, call_next):
        request_id = uuid4().hex
        token = request_id_context.set(request_id)
        started = perf_counter()
        status = 500
        error_type = None
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        except Exception as error:
            error_type = type(error).__name__
            raise
        finally:
            request_id_context.reset(token)
            route = request.scope.get("route")
            logger.log(
                logging.ERROR if status >= 500 else logging.INFO,
                "request_id=%s operation=%s status=%d duration_ms=%.1f error_type=%s",
                request_id, route.name if route else "unmatched", status,
                (perf_counter() - started) * 1000, error_type or "-",
            )

    @contextmanager
    def mutation(session_id, key, operation, payload):
        if key is not None and (not 1 <= len(key) <= 128 or any(
            not 33 <= ord(char) <= 126 for char in key
        )):
            raise HTTPException(422, "Invalid Idempotency-Key")
        try:
            with workflow.store.request(session_id, key, operation, payload) as replay:
                yield replay
        except RequestConflict as error:
            raise HTTPException(409, str(error)) from None
        except StaleState:
            raise HTTPException(409, "Session changed. Refresh and retry.") from None

    @app.get("/")
    def index():
        return FileResponse(Path(__file__).with_name("index.html"))

    @app.post("/sessions/{session_id}/fallback")
    def fallback(session_id: str, payload: dict, idempotency_key: str | None = Header(None)):
        name = payload.get("name")
        category = payload.get("category")
        if (not isinstance(name, str) or not name.strip()
                or category not in ("attraction", "restaurant", "hotel")
                or type(payload.get("candidate_version")) is not int):
            raise HTTPException(422, "Invalid candidate")
        with mutation(session_id, idempotency_key, "fallback", payload) as replay:
            if replay is not None:
                return replay
            try:
                return workflow.supply_candidates(session_id, payload["candidate_version"], [{
                    "id": "manual-1", "name": name.strip(), "category": category,
                    "reason": "用户提供", "evidence": [{
                        "source": "user", "reference": "manual-1", "status": "user_provided",
                        "queried_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(), "data": {},
                    }],
                }])
            except ValueError:
                raise HTTPException(409, "Candidate list changed") from None

    @app.get("/sessions/{session_id}")
    def read_session(session_id: str):
        return workflow.store.load(session_id)

    @app.get("/sessions/{session_id}/context")
    def read_context(session_id: str, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return workflow.store.context(session_id)

    @app.get("/sessions/{session_id}/context/{reference}")
    def read_tool_result(session_id: str, reference: str, response: Response):
        response.headers["Cache-Control"] = "no-store"
        result = workflow.store.tool_result(session_id, reference)
        if result is None:
            raise HTTPException(404, "Tool result is unavailable or has expired")
        return result

    @app.post("/sessions/{session_id}/intake")
    async def intake(session_id: str, payload: dict, idempotency_key: str | None = Header(None)):
        if not isinstance(payload.get("message"), str) or not payload["message"].strip():
            raise HTTPException(422, "A message is required")
        with mutation(session_id, idempotency_key, "intake", payload) as replay:
            if replay is not None:
                return replay
            state = workflow.store.load(session_id)
            try:
                current = state.get("request", {})
                context = workflow.store.context(session_id)
                if context["status"] == "active" and context.get("summary"):
                    current = {**current, "_session_summary": context["summary"]}
                with provider_operation("stage", "model", "extract_intent"):
                    patch = await extract_intent(payload["message"], current)
            except TimeoutError:
                raise HTTPException(504, "旅行需求解析超时，请重新发送。") from None
            except ModelOutputError:
                raise HTTPException(502, "模型未返回有效的旅行需求，请重新发送。") from None
            except ModelServiceError:
                raise HTTPException(503, "旅行需求解析服务暂时不可用，请重试。") from None
            return await workflow.intake(
                session_id, patch, datetime.now(ZoneInfo("Asia/Shanghai")).date(),
                expected_revision=state["revision"],
            )

    @app.post("/sessions/{session_id}/lodging")
    async def revise_lodging(session_id: str, payload: dict, idempotency_key: str | None = Header(None)):
        name = payload.get("name")
        allow_reschedule = payload.get("allow_reschedule", False)
        if (not isinstance(name, str) or not name.strip() or type(payload.get("version")) is not int
                or type(allow_reschedule) is not bool):
            raise HTTPException(422, "Invalid lodging revision")
        with mutation(session_id, idempotency_key, "lodging", payload) as replay:
            if replay is not None:
                return replay
            try:
                return await workflow.revise_lodging(
                    session_id, payload["version"], name.strip(), allow_reschedule=allow_reschedule,
                )
            except ValueError:
                raise HTTPException(409, "Plan is stale or unavailable") from None

    @app.post("/sessions/{session_id}/selection")
    async def select(session_id: str, payload: dict, idempotency_key: str | None = Header(None)):
        if type(payload.get("candidate_version")) is not int or not isinstance(
            payload.get("candidate_ids"), list
        ) or any(not isinstance(item, str) for item in payload["candidate_ids"]):
            raise HTTPException(422, "Invalid selection")
        with mutation(session_id, idempotency_key, "selection", payload) as replay:
            if replay is not None:
                return replay
            try:
                return await workflow.select(session_id, payload, compare=payload.get("compare") is True)
            except ValueError:
                raise HTTPException(409, "Selection is stale or unavailable") from None

    @app.post("/sessions/{session_id}/reselect")
    def reselect(session_id: str, payload: dict, idempotency_key: str | None = Header(None)):
        if type(payload.get("revision")) is not int:
            raise HTTPException(422, "A session revision is required")
        with mutation(session_id, idempotency_key, "reselect", payload) as replay:
            return replay if replay is not None else workflow.reselect(session_id, payload["revision"])

    @app.post("/sessions/{session_id}/replacement")
    async def replacement(session_id: str, payload: dict, idempotency_key: str | None = Header(None)):
        if (any(type(payload.get(field)) is not int for field in ("revision", "candidate_version"))
                or any(not isinstance(payload.get(field), str) or not payload[field]
                       for field in ("replace_id", "candidate_id"))):
            raise HTTPException(422, "Selection, replacement and versions are required")
        command = {key: payload[key] for key in ("revision", "candidate_version", "replace_id", "candidate_id")}
        with mutation(session_id, idempotency_key, "replacement", command) as replay:
            if replay is not None:
                return replay
            try:
                return await workflow.replace(session_id, command)
            except ValueError:
                raise HTTPException(409, "Replacement is unavailable") from None

    @app.post("/sessions/{session_id}/retry")
    async def retry(session_id: str, payload: dict, idempotency_key: str | None = Header(None)):
        if type(payload.get("revision")) is not int:
            raise HTTPException(422, "A session revision is required")
        with mutation(session_id, idempotency_key, "retry", payload) as replay:
            return replay if replay is not None else await workflow.retry(session_id, payload["revision"])

    return app


def _agent_lifespan(harness):
    @asynccontextmanager
    async def lifespan(app):
        async def cleanup():
            while True:
                await asyncio.sleep(60)
                purge = asyncio.create_task(asyncio.to_thread(harness.store.purge_expired_context))
                try:
                    await asyncio.shield(purge)
                except asyncio.CancelledError:
                    # Keep SQLite cleanup inside the service's database lock.
                    await purge
                    raise

        task = asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            active = list(harness._tasks.values())
            for running in active:
                running.cancel()
            await asyncio.gather(task, *active, return_exceptions=True)

    return lifespan


async def _measure_agent_request(request, call_next):
    request_id = uuid4().hex
    token = request_id_context.set(request_id)
    started = perf_counter()
    try:
        response = await call_next(request)
        response.headers['X-Request-ID'] = request_id
        logger.info('request_id=%s status=%d duration_ms=%.1f', request_id, response.status_code,
                    (perf_counter() - started) * 1000)
        return response
    finally:
        request_id_context.reset(token)


def create_agent_app(harness):
    """HTTP transport for the phase-two event handler, retaining legacy paths."""
    from fastapi import FastAPI
    from fastapi.responses import FileResponse

    app = FastAPI(title='TravelAgent', lifespan=_agent_lifespan(harness))
    _register_ui_artwork(app)
    app.state.harness = harness
    app.middleware('http')(_measure_agent_request)

    @app.get('/')
    def index():
        return FileResponse(Path(__file__).with_name('index.html'))

    _register_agent_routes(app, harness)
    return app


def _register_agent_routes(app, harness, *, resolve_scope=None):
    from fastapi import Depends, Header, HTTPException, Request, Response

    def legacy_session(session_id: str):
        return session_id

    def bound_id(binding):
        return binding.session_id if isinstance(binding, SessionScope) else binding

    session = Depends(resolve_scope or legacy_session)

    @app.get('/sessions/{session_id}')
    def read_session(response: Response, binding=session):
        response.headers['Cache-Control'] = 'no-store'
        return harness.view(bound_id(binding))

    @app.get('/sessions/{session_id}/context')
    def read_context(response: Response, binding=session):
        response.headers['Cache-Control'] = 'no-store'
        return harness.store.context(bound_id(binding))

    @app.get('/sessions/{session_id}/context/{reference}')
    def read_result(reference: str, response: Response, binding=session):
        session_id = bound_id(binding)
        response.headers['Cache-Control'] = 'no-store'
        result = harness.store.read_agent_tool_result(session_id, reference)
        if result is None:
            result = harness.store.tool_result(session_id, reference)
        if result is None:
            raise HTTPException(404, 'Tool result is unavailable or has expired')
        return result

    async def send_event(operation, payload, idempotency_key, binding):
        session_id = bound_id(binding)
        if operation not in {'intake', 'selection', 'replacement', 'lodging', 'retry', 'reselect', 'reply',
                             'continue', 'cancel', 'compare', 'pace', 'delegation', 'fallback'}:
            raise HTTPException(404, 'Unknown operation')
        if idempotency_key is not None and (not 1 <= len(idempotency_key) <= 128 or any(
            not 33 <= ord(char) <= 126 for char in idempotency_key
        )):
            raise HTTPException(422, 'Invalid Idempotency-Key')
        revision = payload.get('revision', harness.store.load(session_id)['revision'])
        if type(revision) is not int or revision < 0:
            raise HTTPException(422, 'Invalid revision')
        if 'preference_decision' in payload:
            if (not isinstance(binding, SessionScope) or operation != 'reply'
                    or not isinstance(payload.get('waiting_id'), str) or not payload['waiting_id']
                    or payload['preference_decision'] not in ('approve', 'reject')
                    or set(payload) - {'revision', 'waiting_id', 'preference_decision'}):
                raise HTTPException(422, 'Invalid preference confirmation')
        elif operation in {'intake', 'reply'} and (not isinstance(payload.get('message'), str) or not payload['message'].strip()):
            raise HTTPException(422, 'A message is required')
        if operation == 'selection' and (type(payload.get('candidate_version')) is not int
                or not isinstance(payload.get('candidate_ids'), list)
                or any(not isinstance(item, str) for item in payload['candidate_ids'])):
            raise HTTPException(422, 'Invalid selection')
        if operation == 'lodging' and (not isinstance(payload.get('name'), str) or not payload['name'].strip()):
            raise HTTPException(422, 'A hotel name is required')
        if 'waiting_id' in payload and payload['waiting_id'] is not None and not isinstance(payload['waiting_id'], str):
            raise HTTPException(422, 'Invalid waiting point')
        try:
            return await harness.handle_event(session_id, operation, payload, expected_revision=revision,
                                               idempotency_key=idempotency_key,
                                               request_id=request_id_context.get(), waiting_id=payload.get('waiting_id'),
                                               session_scope=binding if isinstance(binding, SessionScope) else None)
        except SessionUnavailable:
            raise HTTPException(404, 'Session unavailable') from None
        except (StaleState, RequestConflict):
            raise HTTPException(409, 'Session changed. Refresh and retry.') from None
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            return harness.view(session_id)

    if resolve_scope is None:
        @app.post('/sessions/{session_id}/{operation}')
        async def event(operation: str, payload: dict, idempotency_key: str | None = Header(None),
                        binding=session):
            return await send_event(operation, payload, idempotency_key, binding)
    else:
        @app.post('/sessions/{session_id}/{operation}')
        async def event(operation: str, request: Request, idempotency_key: str | None = Header(None),
                        binding=session):
            payload = await _session_json(request)
            return await send_event(operation, payload, idempotency_key, binding)


async def _session_json(request, *, allow_empty=False):
    from fastapi import HTTPException

    body = await request.body()
    if allow_empty and not body:
        return {}
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError
    except (ValueError, RecursionError):
        raise HTTPException(422, "Expected a JSON object") from None
    return payload


def create_multi_user_app(auth, config, *, harness=None):
    """Phase-three HTTP app for login and authorized session operations."""
    import base64
    from ipaddress import ip_address
    from math import isfinite
    from urllib.parse import urlsplit

    from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
    from fastapi.concurrency import run_in_threadpool
    from fastapi.responses import JSONResponse, StreamingResponse

    from .auth import LOGIN_LIFETIME_SECONDS, LoginRateLimited, LoginRejected

    if harness is not None and harness.store is not auth.store:
        raise ValueError("Authentication and the harness must share the multi-user store")
    app = FastAPI(title="TravelAgent", lifespan=_agent_lifespan(harness) if harness is not None else None)
    authority = urlsplit(config.origin).netloc
    cookie_options = {"path": "/", "httponly": True, "secure": config.secure_cookie, "samesite": "lax"}

    @app.middleware("http")
    async def deployment_policy(request: Request, call_next):
        try:
            hosts = request.headers.getlist("host")
            if len(hosts) != 1 or hosts[0].lower() != authority:
                raise HTTPException(400, "Invalid host")
            try:
                peer = ip_address(request.client.host) if request.client else None
            except ValueError:
                peer = None
            if config.mode == "local":
                if peer is None or not peer.is_loopback:
                    raise HTTPException(403, "Invalid connection")
                request.state.client_address = str(peer)
            else:
                if str(peer) not in config.trusted_proxies or request.headers.getlist("x-forwarded-proto") != ["https"]:
                    raise HTTPException(403, "Invalid connection")
                forwarded = request.headers.getlist("x-forwarded-for")
                try:
                    if len(forwarded) != 1:
                        raise ValueError
                    request.state.client_address = str(ip_address(forwarded[0]))
                except ValueError:
                    raise HTTPException(403, "Invalid connection") from None
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                if request.headers.getlist("origin") != [config.origin]:
                    raise HTTPException(403, "Invalid origin")
            response = await call_next(request)
        except HTTPException as exc:
            response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        response.headers["Cache-Control"] = "no-store"
        return response

    def require_user(request: Request):
        user = auth.authenticate(request.cookies.get(config.cookie_name))
        if user is None:
            raise HTTPException(401, "Login required")
        return user

    @app.post("/auth/login")
    async def login(request: Request, response: Response):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 4096:
                raise HTTPException(413, "Login request too large")
            body.extend(chunk)
        try:
            payload = json.loads(body)
            if (not isinstance(payload, dict) or set(payload) != {"login_name", "password"}
                    or not all(isinstance(value, str) for value in payload.values())):
                raise ValueError
        except (ValueError, RecursionError):
            raise HTTPException(401, "Invalid login") from None
        try:
            user, token = await run_in_threadpool(
                auth.login, payload["login_name"], payload["password"], request.state.client_address,
                previous_token=request.cookies.get(config.cookie_name),
            )
        except LoginRejected:
            raise HTTPException(401, "Invalid login") from None
        except LoginRateLimited:
            raise HTTPException(429, "Invalid login") from None
        response.set_cookie(config.cookie_name, token, max_age=LOGIN_LIFETIME_SECONDS, **cookie_options)
        return user

    @app.get("/auth/me")
    def me(user=Depends(require_user)):
        return user

    @app.post("/auth/logout", status_code=204)
    def logout(request: Request):
        auth.logout(request.cookies.get(config.cookie_name))
        response = Response(status_code=204)
        response.delete_cookie(config.cookie_name, **cookie_options)
        return response

    def require_preference_user(request: Request, user=Depends(require_user)):
        expected = request.headers.get("X-TravelAgent-Account")
        if expected is not None and expected != user.user_id:
            raise HTTPException(409, "Account changed")
        return user

    @app.get("/account/preferences")
    def read_account_preferences(user=Depends(require_preference_user)):
        return auth.store.account_preferences(user)

    def write_preference(user, category, value, if_match):
        if if_match is None:
            raise HTTPException(428, "Preference revision required")
        match = fullmatch(r'"(0|[1-9][0-9]{0,18})"', if_match)
        if match is None:
            raise HTTPException(422, "Invalid preference revision")
        try:
            return auth.store.write_account_preference(user, category, value, expected_revision=int(match[1]))
        except PreferenceRevisionConflict:
            raise HTTPException(412, "Preference changed") from None
        except AccountUnavailable:
            raise HTTPException(401, "Login required") from None

    @app.put("/account/preferences/{category}")
    async def save_account_preference(category: PreferenceCategory, request: Request, response: Response,
                                      if_match: str | None = Header(None), user=Depends(require_preference_user)):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 4096:
                raise HTTPException(413, "Preference request too large")
            body.extend(chunk)
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict) or set(payload) != {"value"}:
                raise ValueError
            value = normalize_preference(payload["value"])
        except (ValueError, RecursionError):
            raise HTTPException(422, "Invalid preference value") from None
        revision = await run_in_threadpool(write_preference, user, category, value, if_match)
        response.headers["ETag"] = f'"{revision}"'
        return {"category": category, "value": value}

    @app.delete("/account/preferences/{category}", status_code=204)
    def delete_account_preference(category: PreferenceCategory, if_match: str | None = Header(None),
                                  user=Depends(require_preference_user)):
        revision = write_preference(user, category, None, if_match)
        return Response(status_code=204, headers={"ETag": f'"{revision}"'})

    if harness is not None:
        _register_ui_artwork(app)
        app.state.harness = harness
        app.middleware("http")(_measure_agent_request)

        @app.get("/", response_class=Response)
        def index():
            template = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
            return Response(template.replace('data-mode="legacy"', 'data-mode="multi-user"', 1),
                            media_type="text/html")

        def require_session(session_id: str, user=Depends(require_user)):
            scope = auth.store.resolve_session(user, session_id)
            if scope is None:
                raise HTTPException(404, "Session unavailable")
            return scope

        @app.get('/sessions/{session_id}/events')
        async def session_events(request: Request, scope=Depends(require_session)):
            from .run_events import sse

            def authorized():
                try:
                    require_session(scope.session_id, require_user(request))
                except HTTPException:
                    return False
                return True

            async def stream():
                loop = asyncio.get_running_loop()
                deadline = loop.time() + 30
                with harness.run_events.subscribe(scope.session_id) as queue:
                    yield 'retry: 1000\n\n' + sse(harness.stream_snapshot(scope.session_id))
                    while (remaining := deadline - loop.time()) > 0:
                        try:
                            event = await asyncio.wait_for(queue.get(), min(10, remaining))
                        except TimeoutError:
                            if loop.time() < deadline and await run_in_threadpool(authorized):
                                yield ': heartbeat\n\n'
                                continue
                            return
                        if not await run_in_threadpool(authorized):
                            return
                        if event is None:
                            while not queue.empty():
                                queue.get_nowait()
                            event = harness.stream_snapshot(scope.session_id)
                        yield sse(event)

            return StreamingResponse(stream(), media_type='text/event-stream',
                                     headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})

        @app.post("/sessions", status_code=201)
        async def create_session(request: Request, idempotency_key: str | None = Header(None),
                                 user=Depends(require_user)):
            if await _session_json(request, allow_empty=True):
                raise HTTPException(422, "Session creation requires an empty body")
            try:
                creation = CreateSessionRequest(idempotency_key)
                return await run_in_threadpool(auth.store.create_session, user, creation)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            except AccountUnavailable:
                raise HTTPException(401, "Login required") from None

        @app.get("/sessions")
        def list_sessions(cursor: str | None = None, limit: int = 20, user=Depends(require_user)):
            position = None
            if cursor is not None:
                try:
                    if len(cursor) > 4096:
                        raise ValueError
                    activity, session_id = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
                    if (type(activity) not in (int, float) or not isfinite(activity)
                            or not isinstance(session_id, str) or not session_id):
                        raise ValueError
                    position = SessionCursor(activity, session_id)
                except (ValueError, TypeError, OverflowError, RecursionError):
                    raise HTTPException(422, "Invalid session cursor") from None
            try:
                page = auth.store.list_sessions(user, cursor=position, limit=limit)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            next_cursor = None
            if page.next_cursor is not None:
                last = page.next_cursor
                encoded = json.dumps([last.last_activity_at, last.session_id], ensure_ascii=False).encode()
                next_cursor = base64.urlsafe_b64encode(encoded).decode("ascii")
            return {"items": page.items, "next_cursor": next_cursor}

        _register_agent_routes(app, harness, resolve_scope=require_session)

    return app
