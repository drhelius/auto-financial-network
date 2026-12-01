"""web: the front door. Serves the Control Center and the Studio, signs people in (Microsoft Entra ID through Container
Apps authentication) and passes who they are to core. It holds no AI credentials and never calls a model."""

import base64
import json
import os
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

CORE = os.environ.get("AFN_CORE_URL", "http://localhost:8001")
AGENTS = os.environ.get("AFN_AGENTS_URL", "http://localhost:8002")
KEY = os.environ.get("AFN_KEY_WEB", "dev-web")
OPERATORS = {x.strip().lower() for x in os.environ.get("AFN_OPERATORS", "").split(",") if x.strip()}
DEV_USER = os.environ.get("AFN_DEV_USER")
DIST = Path(os.environ.get("AFN_UI_DIST", Path(__file__).resolve().parents[1] / "ui" / "dist"))

app = FastAPI(title="AFN web", docs_url=None, redoc_url=None)
http = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=5))

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'")


@app.middleware("http")
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    return resp


def who(request: Request) -> tuple[str, str]:
    name = request.headers.get("x-ms-client-principal-name")
    raw = request.headers.get("x-ms-client-principal")
    if not name and raw:
        try:
            p = json.loads(base64.b64decode(raw))
            name = next((c["val"] for c in p.get("claims", []) if c.get("typ") in ("preferred_username", "name")),
                        None)
        except ValueError:
            name = None
    if not name and DEV_USER:
        return DEV_USER, "operator"
    if not name:
        return "anonymous", "viewer"
    return name, "operator" if name.lower() in OPERATORS else "viewer"


@app.get("/healthz")
async def healthz() -> dict:
    out = {"ok": True}
    for k, url in (("core", CORE), ("agents", AGENTS)):
        try:
            out[k] = (await http.get(f"{url}/healthz", timeout=5)).json()
        except Exception as exc:
            out[k] = {"ok": False, "error": type(exc).__name__}
    return out


@app.get("/api/me")
async def me(request: Request) -> dict:
    user, role = who(request)
    return {"user": user, "role": role}


@app.post("/api/agents/selftest")
async def selftest(request: Request) -> JSONResponse:
    _, role = who(request)
    if role != "operator":
        raise HTTPException(403, "operators only")
    r = await http.post(f"{AGENTS}/selftest", timeout=60)
    return JSONResponse(r.json(), r.status_code)


@app.get("/api/agents/health")
async def agents_health() -> JSONResponse:
    try:
        r = await http.get(f"{AGENTS}/healthz", timeout=5)
        return JSONResponse(r.json(), r.status_code)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": type(exc).__name__}, 502)


@app.api_route("/api/{path:path}", methods=["GET", "POST"])
async def proxy(path: str, request: Request) -> Response:
    user, role = who(request)
    if request.method == "POST" and role != "operator":
        raise HTTPException(403, "operators only")
    hdrs = {"X-AFN-Key": KEY, "X-AFN-User": user, "X-AFN-Role": role, "Content-Type": "application/json"}
    body = await request.body() if request.method == "POST" else None
    r = await http.request(request.method, f"{CORE}/{path}", params=request.query_params, content=body,
                           headers=hdrs)
    return Response(r.content, r.status_code, media_type="application/json")


if (DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/{path:path}")
async def spa(path: str) -> Response:
    f = DIST / path
    if path and f.is_file() and DIST in f.resolve().parents:
        return FileResponse(f)
    index = DIST / "index.html"
    if not index.exists():
        return Response("UI not built: run npm run build in src/web/ui", 503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
