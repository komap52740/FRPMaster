from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
import uuid
from app.api.routes import orders, stats, auth
from app.api.websocket import websocket_endpoint

app = FastAPI(
    title="FRP Order Management",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json"
)

templates = Jinja2Templates(directory="templates")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def add_trace_id(request: Request, call_next):
    trace_id = request.headers.get("X-Trace-ID", uuid.uuid4().hex[:8])
    response = await call_next(request)
    response.headers["X-Trace-ID"] = trace_id
    return response

app.include_router(auth.router)
app.include_router(orders.router)
app.include_router(stats.router)
app.add_api_websocket_route("/ws/orders/{order_id}", websocket_endpoint)

@app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

@app.get("/health")
async def health():
    return {"status": "ok", "service": "FRPMaster"}

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/test")
async def test():
    return {"message": "✅ FRPMaster полностью живой — 25 февраля 2026"}
