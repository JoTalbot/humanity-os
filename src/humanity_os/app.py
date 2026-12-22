"""HTTP API for the local HUMANITY ONE prototype."""
import hashlib
import hmac
import ipaddress
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from humanity_os import __version__
from humanity_os.agent_runtime import AgentRunLeaseLost, AgentRuntime
from humanity_os.answer_context import (
    AnswerContextBuilder,
    AnswerContextRequest,
    AnswerContextResponse,
)
from humanity_os.answering import (
    DocumentAnswerService,
    InvalidSourceCitation,
    NoSourceContext,
    SourceChangedDuringGeneration,
)
from humanity_os.auth import AuthStore
from humanity_os.citation_verification import (
    CitationValidationRequest,
    CitationValidationResponse,
    CitationValidator,
)
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.claim_graph import ClaimGraphStore
from humanity_os.document_parsers import MAX_SOURCE_BYTES
from humanity_os.documents import MAX_DOCUMENT_CHARS, DocumentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.independence import (
    EvidenceIndependenceEngine,
    EvidenceIndependenceReport,
    IndependenceQuery,
)
from humanity_os.memory import MemoryStore
from humanity_os.model_gateway import (
    ModelGateway,
    ModelGenerationRequest,
    ModelGenerationResponse,
    ModelProvider,
    ModelProviderFailure,
    ModelProviderTimeout,
    ModelProviderUnavailable,
)
from humanity_os.models import (
    ClaimAssessment,
    ClaimAssessmentCreate,
    ClaimCreate,
    ClaimNode,
    ClaimRelation,
    ClaimRelationCreate,
    ConflictCreate,
    ConflictDecision,
    DecisionCreate,
    DecisionRecord,
    EvidenceAssessment,
    EvidenceAssessmentCreate,
    KnowledgeConflict,
    KnowledgeCreate,
    KnowledgeList,
    KnowledgeRecord,
    KnowledgeRevision,
)
from humanity_os.reasoning import (
    ReasoningComparison,
    ReasoningComparisonQuery,
    ReasoningEngine,
    ReasoningQuery,
    ReasoningRun,
)
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID, run_schema_migrations
from humanity_os.store import KnowledgeStore
from humanity_os.workspaces import (
    WorkspaceAccessDenied,
    WorkspaceAuthorizer,
    WorkspaceSelectionRequired,
)

SESSION_COOKIE = "humanity_session"
SESSION_MAX_AGE = 12 * 60 * 60


# Explicit route policy registry. New API routes stay denied until deliberately
# classified here; HTTP verbs alone are not authorization policy.
_WORKSPACE_READ_ROUTES = frozenset({
    "/v1/decisions", "/v1/decisions/{decision_id}",
    "/v1/conflicts",
    "/v1/claims", "/v1/claims/{claim_id}",
    "/v1/claims/{claim_id}/assessments",
    "/v1/claim-relations",
    "/v1/reasoning/runs/{run_id}",
    "/v1/evidence-assessments",
    "/v1/memory/proposals", "/v1/memory/proposals/{proposal_id}",
    "/v1/memories", "/v1/memories/{memory_id}", "/v1/memory/events",
    "/v1/documents", "/v1/documents/{document_id}",
    "/v1/documents/{document_id}/source",
    "/v1/agents", "/v1/agents/tools", "/v1/agents/runs", "/v1/agents/events",
    "/v1/models/capabilities",
    "/v1/knowledge", "/v1/knowledge/{record_id}",
    "/v1/knowledge/{record_id}/revisions",
})
_WORKSPACE_CREATE_ROUTES = frozenset({
    "/v1/decisions", "/v1/conflicts", "/v1/claims", "/v1/claim-relations",
    "/v1/reasoning/runs", "/v1/reasoning/compare",
    "/v1/memory/proposals", "/v1/documents", "/v1/documents/file",
    "/v1/agents/{agent_id}/invoke", "/v1/knowledge",
})
_WORKSPACE_READ_POST_ROUTES = frozenset({
    "/v1/answers/validate", "/v1/answers/context", "/v1/answers",
    "/v1/models/generate", "/v1/documents/search", "/v1/documents/context",
    "/v1/documents/answer", "/v1/evidence-independence/analyze",
})
_WORKSPACE_UPDATE_ROUTES = frozenset({
    "/v1/memory/proposals/{proposal_id}/archive",
    "/v1/memory/proposals/{proposal_id}/restore",
    "/v1/memories/{memory_id}/archive",
    "/v1/memories/{memory_id}/restore",
    "/v1/knowledge/{record_id}",
})
_WORKSPACE_DELETE_ROUTES = frozenset({
    "/v1/documents/{document_id}", "/v1/knowledge/{record_id}",
})
_WORKSPACE_SPECIAL_ROUTE_CAPABILITIES = {
    ("GET", "/v1/workspace/export"): "workspace:manage",
    ("GET", "/v1/knowledge/export"): "workspace:manage",
    ("POST", "/v1/conflicts/{conflict_id}/decision"): "conflicts:resolve",
    ("POST", "/v1/claims/{claim_id}/assessments"): "claims:assess",
    ("POST", "/v1/evidence-assessments"): "evidence:review",
    ("POST", "/v1/memory/proposals/{proposal_id}/approve"): "memory:approve",
    ("POST", "/v1/memory/proposals/{proposal_id}/reject"): "memory:approve",
    ("POST", "/v1/memories/{memory_id}/archive"): "resources:update",
    ("POST", "/v1/memories/{memory_id}/restore"): "resources:update",
    ("POST", "/v1/agents/{agent_id}/invoke"): "agents:invoke",
}


def _workspace_capability_for_route(route_path: str, method: str) -> str | None:
    """Return a reviewed capability for one exact FastAPI route/method pair."""
    method = method.upper()
    special = _WORKSPACE_SPECIAL_ROUTE_CAPABILITIES.get((method, route_path))
    if special is not None:
        return special
    if method in {"GET", "HEAD", "OPTIONS"} and route_path in _WORKSPACE_READ_ROUTES:
        return "resources:read"
    if method == "POST" and route_path in _WORKSPACE_READ_POST_ROUTES:
        return "resources:read"
    if method == "POST" and route_path in _WORKSPACE_CREATE_ROUTES:
        return "resources:create"
    if method in {"PUT", "PATCH"} and route_path in _WORKSPACE_UPDATE_ROUTES:
        return "resources:update"
    if method == "DELETE" and route_path in _WORKSPACE_DELETE_ROUTES:
        return "resources:delete"
    return None



class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


class MemoryProposalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10_000)
    rationale: str = Field(min_length=1, max_length=2_000)
    source_document_id: str | None = Field(default=None, max_length=128)
    source_chunk_id: str | None = Field(default=None, max_length=128)


class DocumentCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)


class DocumentSearch(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    limit: int = Field(default=20, ge=1, le=50)


class DocumentContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=200)
    passage_limit: int = Field(default=5, ge=1, le=10)
    max_context_chars: int = Field(default=8_000, ge=512, le=16_000)


class DocumentAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=200)
    allow_provider_processing: bool = Field(default=False, strict=True)
    passage_limit: int = Field(default=5, ge=1, le=10)
    max_context_chars: int = Field(default=8_000, ge=512, le=16_000)
    max_output_tokens: int = Field(default=768, ge=1, le=1_024)
    root_claim_id: str | None = Field(default=None, min_length=1, max_length=128)
    reasoning_max_depth: int = Field(default=3, ge=0, le=5)
    reasoning_max_nodes: int = Field(default=30, ge=1, le=50)
    reasoning_scope: str | None = Field(default=None, max_length=2_000)
    reasoning_temporal_scope: str | None = Field(default=None, max_length=500)


class AgentInvokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: str = Field(min_length=1, max_length=100)
    arguments: dict[str, object] = Field(default_factory=dict)


def create_app(
    database_path: str | None = None,
    api_token: str | None = None,
    *,
    allow_unauthenticated_local: bool = False,
    model_provider: ModelProvider | None = None,
) -> FastAPI:
    path = database_path or os.environ.get(
        "HUMANITY_OS_DB", str(Path.home() / ".humanity-os" / "knowledge.sqlite3")
    )
    token = api_token if api_token is not None else os.environ.get("HUMANITY_OS_API_TOKEN")
    if token is not None and len(token) < 32:
        raise ValueError("HUMANITY_OS_API_TOKEN must contain at least 32 characters")

    store = KnowledgeStore(path)
    documents = DocumentStore(path)
    memory = MemoryStore(path)
    agents = AgentRuntime(path, store, documents, memory)
    auth = AuthStore(path)
    evidence_assessments = EvidenceAssessmentStore(store.database_path)
    claim_graph = ClaimGraphStore(store.database_path)
    claim_assessments = ClaimAssessmentStore(store.database_path)
    reasoning = ReasoningEngine(store.database_path, store, claim_graph, evidence_assessments)
    # Every store has now initialized its tables. Apply coordinated domain migrations
    # only after the complete catalog is present, so no partial tenant schema is exposed.
    with sqlite3.connect(store.database_path, timeout=10) as migration_connection:
        migration_connection.row_factory = sqlite3.Row
        run_schema_migrations(migration_connection)
    workspace_authorizer = WorkspaceAuthorizer(store.database_path)
    independence = EvidenceIndependenceEngine(store)
    model_gateway = ModelGateway(model_provider)
    answer_service = DocumentAnswerService(documents, model_gateway)
    answer_context = AnswerContextBuilder(documents)
    citation_validator = CitationValidator(documents)
    static_directory = Path(__file__).parent / "static"
    app = FastAPI(
        title="HUMANITY OS Personal Core",
        version=__version__,
        description="Loopback-only personal workspace with mandatory authentication by default.",
    )
    app.mount("/static", StaticFiles(directory=static_directory), name="static")
    app.state.knowledge_store = store
    app.state.document_store = documents
    app.state.memory_store = memory
    app.state.agent_runtime = agents
    app.state.document_answer_service = answer_service
    app.state.auth_store = auth
    app.state.workspace_authorizer = workspace_authorizer
    app.state.evidence_assessment_store = evidence_assessments
    app.state.claim_graph_store = claim_graph
    app.state.claim_assessment_store = claim_assessments
    app.state.reasoning_engine = reasoning
    app.state.evidence_independence_engine = independence
    app.state.model_gateway = model_gateway
    app.state.answer_context_builder = answer_context
    app.state.citation_validator = citation_validator
    app.state.authentication_enabled = not allow_unauthenticated_local or bool(token) or auth.has_owner()

    @app.middleware("http")
    async def require_authentication(request: Request, call_next):
        # Enforce the network boundary inside the ASGI application as well as in
        # the CLI. Direct Uvicorn/ASGI startup must not bypass loopback-only mode.
        peer_host = request.client.host if request.client else ""
        try:
            peer_is_loopback = ipaddress.ip_address(peer_host).is_loopback
        except ValueError:
            peer_is_loopback = peer_host.lower() == "localhost"
        if not peer_is_loopback:
            return JSONResponse(status_code=403, content={"detail": "Loopback clients only"})

        if (
            request.url.path in {"/", "/health", "/auth/login"}
            or request.url.path.startswith("/static/")
        ):
            return await call_next(request)

        authorization = request.headers.get("authorization", "")
        scheme, separator, supplied = authorization.partition(" ")
        bearer_valid = bool(
            token
            and separator
            and scheme.lower() == "bearer"
            and hmac.compare_digest(supplied, token)
        )
        session_token = request.cookies.get(SESSION_COOKIE)
        session_principal_id = (
            auth.resolve_session_principal(session_token) if session_token else None
        )
        session_valid = session_principal_id is not None
        principal_id = session_principal_id or (
            OWNER_PRINCIPAL_ID if bearer_valid else None
        )
        workspace_context = None
        if principal_id is not None:
            try:
                workspace_context = workspace_authorizer.resolve_workspace(
                    principal_id,
                    OWNER_WORKSPACE_ID
                    if bearer_valid and not session_valid
                    else request.headers.get("x-humanity-workspace"),
                )
            except WorkspaceSelectionRequired as exc:
                return JSONResponse(status_code=400, content={"detail": str(exc)})
            except WorkspaceAccessDenied as exc:
                return JSONResponse(status_code=403, content={"detail": str(exc)})
        required = not allow_unauthenticated_local or bool(token) or auth.has_owner()

        if required and not (bearer_valid or session_valid):
            return JSONResponse(
                status_code=401,
                content={"detail": "Authentication required"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        if session_valid and not bearer_valid and request.method not in {"GET", "HEAD", "OPTIONS"}:
            csrf = request.headers.get("x-csrf-token", "")
            if not csrf or not auth.validate_csrf(session_token, csrf):
                return JSONResponse(
                    status_code=403, content={"detail": "Valid X-CSRF-Token header required"}
                )
        request.state.auth_session_token = session_token if session_valid else None
        request.state.principal_id = principal_id
        request.state.workspace_id = (
            workspace_context.workspace_id if workspace_context is not None else None
        )
        request.state.workspace_role = (
            workspace_context.role if workspace_context is not None else None
        )
        request.state.workspace_context = workspace_context

        # A local test-mode authentication bypass must never imply an owner workspace.
        # Every data API requires a real authenticated principal and active workspace.
        if request.url.path.startswith("/v1/") and (
            principal_id is None or workspace_context is None
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "Authentication required"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # The current storage adapters still contain legacy owner-wide query paths.
        # Until every adapter applies workspace and author filters, fail closed for
        # non-owner principals rather than exposing personal-private owner records.
        if (
            request.url.path.startswith("/v1/")
            and workspace_context is not None
            and principal_id != OWNER_PRINCIPAL_ID
        ):
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Collaborative data access is not enabled until all resource "
                        "stores enforce workspace and personal-private author scope"
                    )
                },
            )

        if request.url.path == "/auth/events" and workspace_context is not None:
            capability = "workspace:manage"
        elif request.url.path.startswith("/v1/") and workspace_context is not None:
            path = request.url.path
            method = request.method.upper()
            # Match a real FastAPI route before assigning permissions. A generic
            # verb fallback would silently grant new endpoints create access.
            matched_route = next(
                (
                    route
                    for route in app.router.routes
                    if getattr(route, "path_regex", None) is not None
                    and route.path_regex.fullmatch(path) is not None
                    and method in (getattr(route, "methods", None) or set())
                ),
                None,
            )
            if matched_route is None:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "No workspace authorization policy for this API route"},
                )
            route_path = getattr(matched_route, "path", "")
            capability = _workspace_capability_for_route(route_path, method)
            if capability is None:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "No workspace authorization policy for this API route"},
                )
        else:
            capability = None

        if capability is not None and principal_id is not None and workspace_context is not None:
            try:
                workspace_authorizer.require_capability(
                    principal_id, workspace_context.workspace_id, capability
                )
            except WorkspaceAccessDenied as exc:
                return JSONResponse(status_code=403, content={"detail": str(exc)})
        return await call_next(request)

    @app.post("/v1/answers/validate", response_model=CitationValidationResponse)
    def validate_answer_citations(
        payload: CitationValidationRequest, request: Request
    ) -> CitationValidationResponse:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return citation_validator.validate(
            payload, workspace_id=request.state.workspace_id
        )

    @app.post("/v1/answers/context", response_model=AnswerContextResponse)
    def prepare_answer_context(
        payload: AnswerContextRequest, request: Request
    ) -> AnswerContextResponse:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return answer_context.build(
                payload, workspace_id=request.state.workspace_id
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/v1/answers")
    async def generate_source_grounded_answer(
        payload: DocumentAnswerRequest, request: Request
    ) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        reasoning_context = None
        if payload.root_claim_id is not None:
            if not payload.allow_provider_processing:
                raise HTTPException(
                    status_code=403,
                    detail="Explicit consent for configured provider processing is required",
                )
            if not answer_service.capabilities()["provider_configured"]:
                raise HTTPException(status_code=503, detail="No model provider is configured")
            try:
                reasoning_run = reasoning.run(
                    ReasoningQuery(
                        query=payload.query,
                        root_claim_id=payload.root_claim_id,
                        max_depth=payload.reasoning_max_depth,
                        max_nodes=payload.reasoning_max_nodes,
                        scope=payload.reasoning_scope,
                        temporal_scope=payload.reasoning_temporal_scope,
                    ),
                    actor="owner" if request.state.auth_session_token else "system",
                    workspace_id=request.state.workspace_id,
                    principal_id=request.state.principal_id,
                )
                reasoning_context = reasoning_run.model_dump(mode="json")
            except LookupError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            return await answer_service.answer(
                payload.query,
                allow_provider_processing=payload.allow_provider_processing,
                passage_limit=payload.passage_limit,
                max_context_chars=payload.max_context_chars,
                max_output_tokens=payload.max_output_tokens,
                reasoning_context=reasoning_context,
                workspace_id=request.state.workspace_id,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except NoSourceContext as exc:
            raise HTTPException(status_code=404, detail="No matching source passages were found") from exc
        except ModelProviderUnavailable as exc:
            raise HTTPException(status_code=503, detail="No model provider is configured") from exc
        except ModelProviderTimeout as exc:
            raise HTTPException(status_code=504, detail="Model provider timed out") from exc
        except ModelProviderFailure as exc:
            raise HTTPException(status_code=502, detail="Model provider request failed") from exc
        except InvalidSourceCitation as exc:
            raise HTTPException(status_code=502, detail="Model response failed citation validation") from exc
        except SourceChangedDuringGeneration as exc:
            raise HTTPException(
                status_code=409,
                detail="A source changed during answer generation; retry with fresh context",
            ) from exc

    @app.post("/v1/models/generate", response_model=ModelGenerationResponse)
    async def generate_model_output(
        payload: ModelGenerationRequest,
    ) -> ModelGenerationResponse:
        try:
            return await model_gateway.generate(payload)
        except ModelProviderUnavailable as exc:
            raise HTTPException(status_code=503, detail="No model provider is configured") from exc
        except ModelProviderTimeout as exc:
            raise HTTPException(status_code=504, detail="Model provider timed out") from exc
        except ModelProviderFailure as exc:
            raise HTTPException(status_code=502, detail="Model provider request failed") from exc

    @app.get("/", include_in_schema=False)
    def workspace_home() -> FileResponse:
        return FileResponse(
            static_directory / "index.html",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/auth/login")
    def login(payload: LoginRequest, request: Request, response: Response) -> dict[str, str]:
        if not auth.has_owner():
            raise HTTPException(status_code=503, detail="Owner password has not been configured")

        remote_host = request.client.host if request.client else "unknown"
        ip_bucket = "ip:" + hashlib.sha256(remote_host.encode("utf-8")).hexdigest()
        buckets = ("owner", ip_bucket)
        retry_after = auth.consume_login_attempts(buckets)
        if retry_after:
            auth.record_audit_event("login_rate_limited", "owner")
            raise HTTPException(
                status_code=429,
                detail="Too many login attempts; try again later",
                headers={"Retry-After": str(retry_after)},
            )

        if not auth.verify_owner_password(payload.password):
            auth.record_audit_event("login_failed", ip_bucket)
            raise HTTPException(status_code=401, detail="Invalid credentials")

        for bucket in buckets:
            auth.clear_login_failures(bucket)
        auth.record_audit_event("login_succeeded", "owner")
        session_token, csrf_token = auth.create_session()
        response.set_cookie(
            SESSION_COOKIE,
            session_token,
            max_age=SESSION_MAX_AGE,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
            path="/",
        )
        return {"authenticated": "true", "csrf_token": csrf_token}

    @app.get("/auth/events")
    def auth_events(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        before_id: Annotated[int | None, Query(ge=1)] = None,
    ) -> dict[str, list[dict]]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return {"items": auth.list_audit_events(
            limit=limit,
            before_id=before_id,
            workspace_id=request.state.workspace_id,
        )}

    @app.get("/auth/sessions")
    def auth_sessions(request: Request) -> dict[str, list[dict]]:
        current_token = request.state.auth_session_token
        if not current_token:
            raise HTTPException(status_code=403, detail="Browser session required")
        if request.state.principal_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return {"items": auth.list_sessions(
            current_token,
            principal_id=request.state.principal_id,
        )}

    @app.delete("/auth/sessions/others")
    def revoke_other_auth_sessions(request: Request) -> dict[str, int]:
        current_token = request.state.auth_session_token
        if not current_token:
            raise HTTPException(status_code=403, detail="Browser session required")
        if request.state.principal_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return {"revoked": auth.revoke_other_sessions(
            current_token,
            principal_id=request.state.principal_id,
        )}

    @app.post("/auth/password")
    def change_auth_password(
        payload: PasswordChangeRequest, request: Request, response: Response
    ) -> dict[str, bool]:
        if not request.state.auth_session_token:
            raise HTTPException(status_code=403, detail="Browser session required")
        if request.state.principal_id != OWNER_PRINCIPAL_ID:
            raise HTTPException(
                status_code=403,
                detail="Only the local owner can change the owner password",
            )
        try:
            auth.change_owner_password(payload.current_password, payload.new_password)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        response.delete_cookie(
            SESSION_COOKIE, path="/", httponly=True, samesite="strict"
        )
        return {"changed": True}

    @app.post("/auth/logout", status_code=204)
    def logout(request: Request, response: Response) -> Response:
        session_token = request.cookies.get(SESSION_COOKIE)
        if session_token:
            auth.revoke_session(session_token)
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")
        response.status_code = 204
        return response

    @app.post("/v1/decisions", response_model=DecisionRecord, status_code=201)
    def create_decision(payload: DecisionCreate, request: Request) -> DecisionRecord:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        for record_id in payload.related_knowledge_ids:
            if store.get(record_id, workspace_id=workspace_id, principal_id=principal_id) is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Related knowledge record not found: {record_id}",
                )
        actor = "owner" if request.state.auth_session_token else "system"
        decision = DecisionRecord(**payload.model_dump(), actor=actor)
        return store.create_decision(
            decision, workspace_id=workspace_id, actor_id=principal_id
        )

    @app.get("/v1/decisions", response_model=list[DecisionRecord])
    def list_decisions(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> list[DecisionRecord]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return store.list_decisions(
            limit=limit, workspace_id=request.state.workspace_id
        )

    @app.get("/v1/decisions/{decision_id}", response_model=DecisionRecord)
    def get_decision(decision_id: str, request: Request) -> DecisionRecord:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        decision = store.get_decision(
            decision_id, workspace_id=request.state.workspace_id
        )
        if decision is None:
            raise HTTPException(status_code=404, detail="Decision not found")
        return decision

    @app.post("/v1/conflicts", response_model=KnowledgeConflict, status_code=201)
    def create_conflict(payload: ConflictCreate, request: Request) -> KnowledgeConflict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        if (
            store.get(payload.record_a_id, workspace_id=workspace_id, principal_id=principal_id) is None
            or store.get(payload.record_b_id, workspace_id=workspace_id, principal_id=principal_id) is None
        ):
            raise HTTPException(status_code=404, detail="Both knowledge records must exist")
        record_a_id, record_b_id = sorted((payload.record_a_id, payload.record_b_id))
        conflict = KnowledgeConflict(
            record_a_id=record_a_id,
            record_b_id=record_b_id,
            reason=payload.reason,
        )
        try:
            return store.create_conflict(
                conflict, workspace_id=workspace_id, actor_id=principal_id
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409, detail="A conflict for this record pair already exists"
            ) from exc

    @app.get("/v1/conflicts")
    def list_conflicts(
        request: Request,
        status: Annotated[
            str | None,
            Query(pattern="^(pending_review|resolved|dismissed)$"),
        ] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> dict[str, list[KnowledgeConflict]]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return {"items": store.list_conflicts(
            status=status,
            limit=limit,
            workspace_id=request.state.workspace_id,
        )}

    @app.post(
        "/v1/conflicts/{conflict_id}/decision",
        response_model=KnowledgeConflict,
    )
    def decide_conflict(
        conflict_id: str, payload: ConflictDecision, request: Request
    ) -> KnowledgeConflict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        decided = store.decide_conflict(
            conflict_id, payload.status, payload.resolution_note,
            workspace_id=workspace_id,
        )
        if decided is None:
            existing = store.get_conflict(conflict_id, workspace_id=workspace_id)
            if existing is None:
                raise HTTPException(status_code=404, detail="Conflict not found")
            raise HTTPException(status_code=409, detail="Conflict is no longer pending review")
        return decided

    @app.post("/v1/claims", response_model=ClaimNode, status_code=201)
    def create_claim(payload: ClaimCreate, request: Request) -> ClaimNode:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        record = store.get(
            payload.knowledge_id, workspace_id=workspace_id, principal_id=principal_id
        )
        if record is None:
            raise HTTPException(status_code=404, detail="Knowledge record not found")
        if record.kind != "claim":
            raise HTTPException(status_code=422, detail="Claims must be grounded in a claim knowledge record")
        declared_evidence_ids = {item.id for item in record.evidence}
        if set(payload.evidence_ids) - declared_evidence_ids:
            raise HTTPException(status_code=422, detail="Claim evidence IDs must exist on the linked knowledge record")
        claim = ClaimNode(
            **payload.model_dump(),
            actor="owner" if request.state.auth_session_token else "system",
        )
        return claim_graph.create_claim(
            claim, workspace_id=workspace_id, actor_id=principal_id
        )

    @app.get("/v1/claims", response_model=list[ClaimNode])
    def list_claims(
        request: Request,
        knowledge_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
    ) -> list[ClaimNode]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        if knowledge_id is not None and store.get(
            knowledge_id, workspace_id=workspace_id, principal_id=principal_id
        ) is None:
            raise HTTPException(status_code=404, detail="Knowledge record not found")
        return claim_graph.list_claims(
            knowledge_id=knowledge_id,
            limit=limit,
            workspace_id=workspace_id,
            principal_id=principal_id,
        )

    @app.get("/v1/claims/{claim_id}", response_model=ClaimNode)
    def get_claim(claim_id: str, request: Request) -> ClaimNode:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        claim = claim_graph.get_claim(
            claim_id,
            workspace_id=request.state.workspace_id,
            principal_id=request.state.principal_id,
        )
        if claim is None:
            raise HTTPException(status_code=404, detail="Claim not found")
        return claim

    @app.post(
        "/v1/claims/{claim_id}/assessments",
        response_model=ClaimAssessment,
        status_code=201,
    )
    def create_claim_assessment(
        claim_id: str, payload: ClaimAssessmentCreate, request: Request
    ) -> ClaimAssessment:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        if claim_graph.get_claim(
            claim_id, workspace_id=workspace_id, principal_id=principal_id
        ) is None:
            raise HTTPException(status_code=404, detail="Claim not found")
        assessment = ClaimAssessment(
            **payload.model_dump(),
            claim_id=claim_id,
            actor="owner" if request.state.auth_session_token else "system",
        )
        return claim_assessments.create(
            assessment, workspace_id=workspace_id, actor_id=principal_id
        )

    @app.get(
        "/v1/claims/{claim_id}/assessments",
        response_model=list[ClaimAssessment],
    )
    def list_claim_assessments(
        claim_id: str,
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
    ) -> list[ClaimAssessment]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        if claim_graph.get_claim(
            claim_id, workspace_id=workspace_id, principal_id=principal_id
        ) is None:
            raise HTTPException(status_code=404, detail="Claim not found")
        return claim_assessments.list_for_claim(
            claim_id, limit=limit, workspace_id=workspace_id
        )

    @app.post("/v1/claim-relations", response_model=ClaimRelation, status_code=201)
    def create_claim_relation(
        payload: ClaimRelationCreate, request: Request
    ) -> ClaimRelation:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        if claim_graph.get_claim(
            payload.source_claim_id,
            workspace_id=workspace_id,
            principal_id=principal_id,
        ) is None:
            raise HTTPException(status_code=404, detail="Source claim not found")
        if claim_graph.get_claim(
            payload.target_claim_id,
            workspace_id=workspace_id,
            principal_id=principal_id,
        ) is None:
            raise HTTPException(status_code=404, detail="Target claim not found")
        relation = ClaimRelation(
            **payload.model_dump(),
            actor="owner" if request.state.auth_session_token else "system",
        )
        try:
            return claim_graph.create_relation(
                relation, workspace_id=workspace_id, actor_id=principal_id
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409, detail="This claim relation already exists"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/claim-relations", response_model=list[ClaimRelation])
    def list_claim_relations(
        request: Request,
        claim_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
    ) -> list[ClaimRelation]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        if claim_id is not None and claim_graph.get_claim(
            claim_id, workspace_id=workspace_id, principal_id=principal_id
        ) is None:
            raise HTTPException(status_code=404, detail="Claim not found")
        return claim_graph.list_relations(
            claim_id=claim_id,
            limit=limit,
            workspace_id=workspace_id,
            principal_id=principal_id,
        )

    @app.post("/v1/reasoning/runs", response_model=ReasoningRun, status_code=201)
    def create_reasoning_run(payload: ReasoningQuery, request: Request) -> ReasoningRun:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        actor = "owner" if request.state.auth_session_token else "system"
        try:
            return reasoning.run(
                payload,
                actor=actor,
                workspace_id=request.state.workspace_id,
                principal_id=request.state.principal_id,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post(
        "/v1/reasoning/compare",
        response_model=ReasoningComparison,
        status_code=201,
    )
    def compare_reasoning_paths(
        payload: ReasoningComparisonQuery, request: Request
    ) -> ReasoningComparison:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        actor = "owner" if request.state.auth_session_token else "system"
        try:
            return reasoning.compare(
                payload,
                actor=actor,
                workspace_id=request.state.workspace_id,
                principal_id=request.state.principal_id,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/reasoning/runs/{run_id}", response_model=ReasoningRun)
    def get_reasoning_run(run_id: str, request: Request) -> ReasoningRun:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        result = reasoning.get(run_id, workspace_id=request.state.workspace_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Reasoning run not found")
        return result

    @app.post(
        "/v1/evidence-independence/analyze",
        response_model=EvidenceIndependenceReport,
    )
    def analyze_evidence_independence(
        payload: IndependenceQuery, request: Request
    ) -> EvidenceIndependenceReport:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return independence.analyze(
                payload,
                workspace_id=request.state.workspace_id,
                principal_id=request.state.principal_id,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post(
        "/v1/evidence-assessments",
        response_model=EvidenceAssessment,
        status_code=201,
    )
    def create_evidence_assessment(
        payload: EvidenceAssessmentCreate, request: Request
    ) -> EvidenceAssessment:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        record = store.get(
            payload.knowledge_id, workspace_id=workspace_id, principal_id=principal_id
        )
        if record is None:
            raise HTTPException(status_code=404, detail="Knowledge record not found")
        source_ids = {source.id for source in record.sources}
        if payload.source_id not in source_ids:
            raise HTTPException(status_code=404, detail="Source is not declared on this knowledge record")
        if payload.evidence_id is not None:
            matching_evidence = next(
                (item for item in record.evidence if item.id == payload.evidence_id),
                None,
            )
            if matching_evidence is None or matching_evidence.source_id != payload.source_id:
                raise HTTPException(
                    status_code=422,
                    detail="Evidence ID must identify evidence linked to the declared source",
                )
        assessment = EvidenceAssessment(
            **payload.model_dump(),
            actor="owner" if request.state.auth_session_token else "system",
        )
        return evidence_assessments.create(
            assessment, workspace_id=workspace_id, actor_id=principal_id
        )

    @app.get("/v1/evidence-assessments", response_model=list[EvidenceAssessment])
    def list_evidence_assessments(
        knowledge_id: Annotated[str, Query(min_length=1, max_length=128)],
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
    ) -> list[EvidenceAssessment]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        workspace_id = request.state.workspace_id
        principal_id = request.state.principal_id
        if store.get(
            knowledge_id, workspace_id=workspace_id, principal_id=principal_id
        ) is None:
            raise HTTPException(status_code=404, detail="Knowledge record not found")
        return evidence_assessments.list_for_knowledge(
            knowledge_id, limit=limit, workspace_id=workspace_id
        )

    @app.post("/v1/memory/proposals", status_code=201)
    def create_memory_proposal(payload: MemoryProposalCreate, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return memory.create_proposal(
                **payload.model_dump(),
                workspace_id=request.state.workspace_id,
                actor_id=request.state.principal_id,
                actor_kind="human",
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/memory/proposals")
    def list_memory_proposals(
        request: Request,
        status: Annotated[
            str | None, Query(pattern="^(pending_review|approved|rejected)$")
        ] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
        cursor: Annotated[str | None, Query(max_length=512)] = None,
    ) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return memory.list_proposals_page(
                status=status,
                limit=limit,
                cursor=cursor,
                workspace_id=request.state.workspace_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/v1/memory/proposals/{proposal_id}")
    def get_memory_proposal(proposal_id: str, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        proposal = memory.get_proposal(
            proposal_id, workspace_id=request.state.workspace_id
        )
        if proposal is None:
            raise HTTPException(status_code=404, detail="Memory proposal not found")
        return proposal

    @app.post("/v1/memory/proposals/{proposal_id}/approve", status_code=201)
    def approve_memory_proposal(proposal_id: str, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return memory.approve(
                proposal_id,
                workspace_id=request.state.workspace_id,
                actor_id=request.state.principal_id,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/v1/memory/proposals/{proposal_id}/reject")
    def reject_memory_proposal(proposal_id: str, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return memory.reject(
                proposal_id,
                workspace_id=request.state.workspace_id,
                actor_id=request.state.principal_id,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/v1/memories")
    def list_memories(
        request: Request,
        status: Annotated[str | None, Query(pattern="^(active|archived)$")] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
        cursor: Annotated[str | None, Query(max_length=512)] = None,
    ) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return memory.list_memories_page(
                status=status,
                limit=limit,
                cursor=cursor,
                workspace_id=request.state.workspace_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/v1/memories/{memory_id}")
    def get_memory(memory_id: str, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        item = memory.get_memory(
            memory_id, workspace_id=request.state.workspace_id
        )
        if item is None:
            raise HTTPException(status_code=404, detail="Memory item not found")
        return item

    @app.post("/v1/memories/{memory_id}/archive")
    def archive_memory(memory_id: str, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            item = memory.set_archived(
                memory_id, True,
                workspace_id=request.state.workspace_id,
                actor_id=request.state.principal_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if item is None:
            raise HTTPException(status_code=404, detail="Memory item not found")
        return item

    @app.post("/v1/memories/{memory_id}/restore")
    def restore_memory(memory_id: str, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            item = memory.set_archived(
                memory_id, False,
                workspace_id=request.state.workspace_id,
                actor_id=request.state.principal_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if item is None:
            raise HTTPException(status_code=404, detail="Memory item not found")
        return item

    @app.get("/v1/memory/events")
    def list_memory_events(
        request: Request,
        proposal_id: Annotated[str | None, Query(max_length=128)] = None,
        memory_id: Annotated[str | None, Query(max_length=128)] = None,
    ) -> dict[str, list[dict]]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return {"items": memory.list_events(
                proposal_id=proposal_id,
                memory_id=memory_id,
                workspace_id=request.state.workspace_id,
            )}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/v1/documents", status_code=201)
    def create_document(payload: DocumentCreate, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return documents.create(
                payload.filename, payload.content,
                workspace_id=request.state.workspace_id,
                actor_id=request.state.principal_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/v1/documents/file", status_code=201)
    async def create_binary_document(
        request: Request,
        filename: Annotated[str, Query(min_length=1, max_length=255)],
        ocr: Annotated[bool, Query()] = False,
    ) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        declared_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        body: list[bytes] = []
        total = 0
        async for part in request.stream():
            total += len(part)
            if total > MAX_SOURCE_BYTES:
                raise HTTPException(status_code=413, detail="Source file exceeds the 10 MiB limit")
            body.append(part)
        try:
            return documents.create_binary(
                filename, b"".join(body), declared_type, ocr_enabled=ocr,
                workspace_id=request.state.workspace_id,
                actor_id=request.state.principal_id,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/documents")
    def list_documents(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> dict[str, list[dict]]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return {"items": documents.list(
            limit=limit, workspace_id=request.state.workspace_id,
        )}

    @app.get("/v1/documents/{document_id}")
    def get_document(document_id: str, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        result = documents.get(
            document_id, workspace_id=request.state.workspace_id,
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Document not found")
        return result

    @app.get("/v1/documents/{document_id}/source")
    def get_document_source(document_id: str, request: Request) -> Response:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            source = documents.get_source_file(
                document_id, workspace_id=request.state.workspace_id,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="Stored document source failed integrity validation") from exc
        if source is None:
            raise HTTPException(status_code=404, detail="Original binary source not found")
        disposition = "inline" if source["media_type"] == "application/pdf" else "attachment"
        filename = quote(source["filename"], safe="")
        return Response(
            content=source["content"],
            media_type=source["media_type"],
            headers={
                "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    @app.delete("/v1/documents/{document_id}", status_code=204)
    def delete_document(
        document_id: str, request: Request,
        detach_memory_sources: Annotated[bool, Query()] = False,
    ) -> Response:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            deleted = documents.delete(
                document_id,
                detach_memory_sources=detach_memory_sources,
                workspace_id=request.state.workspace_id,
                actor="owner" if request.state.auth_session_token else "system",
                actor_id=request.state.principal_id,
                actor_kind="human",
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not deleted:
            raise HTTPException(status_code=404, detail="Document not found")
        return Response(status_code=204)

    @app.post("/v1/documents/search")
    def search_documents(payload: DocumentSearch, request: Request) -> dict[str, list[dict]]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return {"items": documents.search(
                payload.query, limit=payload.limit,
                workspace_id=request.state.workspace_id,
            )}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/v1/documents/context")
    def prepare_document_context(payload: DocumentContextRequest, request: Request) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return documents.prepare_context(
                payload.query,
                passage_limit=payload.passage_limit,
                max_context_chars=payload.max_context_chars,
                workspace_id=request.state.workspace_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/agents")
    def list_agents() -> dict[str, list[dict]]:
        return {"items": agents.list_agents()}

    @app.get("/v1/agents/tools")
    def list_agent_tools(
        agent_id: Annotated[str | None, Query(max_length=64)] = None,
    ) -> dict[str, list[dict]]:
        try:
            return {"items": agents.list_tools(agent_id=agent_id)}
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/v1/agents/{agent_id}/invoke", status_code=201)
    def invoke_agent_tool(
        agent_id: str, payload: AgentInvokeRequest, request: Request
    ) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return agents.invoke(
                agent_id,
                payload.tool_name,
                payload.arguments,
                workspace_id=request.state.workspace_id,
                principal_id=request.state.principal_id,
            )
        except AgentRunLeaseLost as exc:
            raise HTTPException(
                status_code=409,
                detail="Agent run lease was lost; the result was not accepted",
            ) from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/agents/runs")
    def list_agent_runs(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> dict[str, list[dict]]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return {"items": agents.store.list_runs(
            limit=limit,
            workspace_id=request.state.workspace_id,
        )}

    @app.get("/v1/agents/events")
    def list_agent_events(
        request: Request,
        run_id: Annotated[str | None, Query(max_length=128)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
    ) -> dict[str, list[dict]]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return {"items": agents.store.list_events(
            run_id=run_id,
            limit=limit,
            workspace_id=request.state.workspace_id,
        )}

    @app.get("/v1/models/capabilities")
    def model_capabilities() -> dict:
        return answer_service.capabilities()

    @app.post("/v1/documents/answer")
    async def answer_from_documents(
        payload: DocumentAnswerRequest, request: Request
    ) -> dict:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return await answer_service.answer(
                payload.query,
                allow_provider_processing=payload.allow_provider_processing,
                passage_limit=payload.passage_limit,
                max_context_chars=payload.max_context_chars,
                max_output_tokens=payload.max_output_tokens,
                workspace_id=request.state.workspace_id,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except NoSourceContext as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except InvalidSourceCitation as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except ModelProviderUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ModelProviderTimeout as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except ModelProviderFailure as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/v1/knowledge", response_model=KnowledgeRecord, status_code=201)
    def create_knowledge(payload: KnowledgeCreate, request: Request) -> KnowledgeRecord:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        return store.create(
            KnowledgeRecord(**payload.model_dump()),
            workspace_id=request.state.workspace_id,
            actor_id=request.state.principal_id,
            actor_kind="human",
        )

    @app.get("/v1/knowledge", response_model=KnowledgeList)
    def list_knowledge(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        cursor: Annotated[str | None, Query(max_length=512)] = None,
        q: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    ) -> KnowledgeList:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            records = store.list(
                limit=limit, cursor=cursor, query=q,
                workspace_id=request.state.workspace_id,
                principal_id=request.state.principal_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        next_cursor = store.encode_cursor(records[-1]) if len(records) == limit else None
        return KnowledgeList(items=records, next_cursor=next_cursor)

    @app.get("/v1/workspace/export")
    def export_workspace(request: Request) -> JSONResponse:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        document = store.export_workspace(
            workspace_id=request.state.workspace_id
        )
        return JSONResponse(
            content=document,
            headers={
                "Content-Disposition": 'attachment; filename="humanity-os-workspace.json"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/v1/knowledge/export")
    def export_knowledge(request: Request) -> JSONResponse:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        records = store.export_all(
            workspace_id=request.state.workspace_id,
            principal_id=request.state.principal_id,
        )
        return JSONResponse(
            content={
                "schema_version": "0.1",
                "exported_at": datetime.now(UTC).isoformat(),
                "items": [record.model_dump(mode="json") for record in records],
            },
            headers={"Content-Disposition": 'attachment; filename="humanity-knowledge-export.json"'},
        )

    @app.get("/v1/knowledge/{record_id}", response_model=KnowledgeRecord)
    def get_knowledge(record_id: str, request: Request) -> KnowledgeRecord:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        record = store.get(
            record_id, workspace_id=request.state.workspace_id,
            principal_id=request.state.principal_id,
        )
        if record is None:
            raise HTTPException(status_code=404, detail="Knowledge record not found")
        return record

    @app.put("/v1/knowledge/{record_id}", response_model=KnowledgeRecord)
    def update_knowledge(
        record_id: str, payload: KnowledgeCreate, request: Request
    ) -> KnowledgeRecord:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        existing = store.get(
            record_id, workspace_id=request.state.workspace_id,
            principal_id=request.state.principal_id,
        )
        if existing is None:
            raise HTTPException(status_code=404, detail="Knowledge record not found")
        updated = existing.model_copy(
            update={**payload.model_dump(), "updated_at": datetime.now(UTC)}
        )
        result = store.update(
            updated, actor="owner" if auth.has_owner() else "system",
            workspace_id=request.state.workspace_id,
            actor_id=request.state.principal_id,
            principal_id=request.state.principal_id,
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Knowledge record not found")
        return result

    @app.get(
        "/v1/knowledge/{record_id}/revisions",
        response_model=list[KnowledgeRevision],
    )
    def list_knowledge_revisions(
        record_id: str, request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
    ) -> list[KnowledgeRevision]:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        revisions = store.list_revisions(
            record_id,
            limit=limit,
            workspace_id=request.state.workspace_id,
            principal_id=request.state.principal_id,
        )
        if not revisions:
            raise HTTPException(status_code=404, detail="Knowledge record or revision history not found")
        return revisions

    @app.delete("/v1/knowledge/{record_id}", status_code=204)
    def delete_knowledge(record_id: str, request: Request) -> Response:
        if request.state.principal_id is None or request.state.workspace_id is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            deleted = store.delete(
                record_id,
                workspace_id=request.state.workspace_id,
                principal_id=request.state.principal_id,
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="Knowledge record is linked to a conflict; review or remove the conflict first",
            ) from exc
        if not deleted:
            raise HTTPException(status_code=404, detail="Knowledge record not found")
        return Response(status_code=204)

    return app


app = create_app()
