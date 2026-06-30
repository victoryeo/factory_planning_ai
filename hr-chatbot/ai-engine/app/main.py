import os
import shutil
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException, Form, UploadFile, File
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from openai import OpenAI
from .supabase_client import supabase
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from .workflow import create_hr_router
from passlib.context import CryptContext
import jwt
from starlette.datastructures import Headers
from starlette.concurrency import run_in_threadpool
from .knowledge import count_knowledge_store_documents
from .knowledge import build_hr_knowledge_store
from .knowledge import update_hr_knowledge_store_from_pdf
from .knowledge import sha256_file, knowledge_store_has_pdf_source
from .knowledge import knowledge_store_has_pdf_filename, purge_knowledge_store_pdf_filename

load_dotenv()

cors_allow_origins = [
  origin.strip()
  for origin in os.getenv("CORS_ALLOW_ORIGINS", "").split(",")
  if origin.strip()
] or [
  "http://localhost:3001",
  "http://127.0.0.1:3001",
  "https://localhost:3001",
  "https://127.0.0.1:3001",
]

app = FastAPI(title="AI Engine Service")
app.add_middleware(
  CORSMiddleware,
  allow_origins=cors_allow_origins,
  allow_credentials=True,
  allow_methods=["*"],
  allow_headers=["*"],
)

# Environment variables and clients
openai_model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
qwen_model = os.getenv("QWEN_MODEL", "qwen-flash")
dashscope_api_key = os.getenv("DASHSCOPE_API_KEY", "")
db_connection_string = os.getenv("SUPABASE_DB_URL", "")

#openai_client = OpenAI()
qwen_client = OpenAI(
  api_key=dashscope_api_key,
  base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
  #base_url="http://127.0.0.1:8000/v1"
  #base_url="http://tehki-sensoft-gb10.tail324b0e.ts.net:8000/v1"
)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

class ChatMessage(BaseModel):
  role: str
  content: str

class ChatRequest(BaseModel):
  messages: list[ChatMessage]
  persona_name: str | None = None
  persona_age: int | None = None
  persona_gender: str | None = None

class RegisterRequest(BaseModel):
  name: str
  email: str
  password: str
  picture: str | None = None


def _sanitize_messages(messages: list[ChatMessage]) -> list[ChatMessage]:
  trimmed: list[ChatMessage] = []
  for msg in messages:
    content = msg.content.strip()
    if not content:
      continue
    trimmed.append(ChatMessage(role=msg.role.strip(), content=content))
  return trimmed

def _system_message(
  persona_name: str | None,
  persona_age: int | None,
  persona_gender: str | None
) -> str | None:
  if not persona_name:
    return None
  details = [persona_name]
  if persona_age is not None:
    details.append(f"age {persona_age}")
  if persona_gender:
    details.append(persona_gender)
  return (
    "You are chatting as "
    f"{', '.join(details)}. Keep replies friendly, short, and conversational."
  )

HR_KNOWLEDGE_COLLECTION = os.getenv("HR_KNOWLEDGE_COLLECTION", "noodle_hr_knowledge") or "noodle_hr_knowledge"
HR_KNOWLEDGE_PDF_PATH = os.path.abspath(
  os.path.join(os.path.dirname(__file__), "..", "data", "HR_ChatBot.pdf")
)

hr_knowledge_store = build_hr_knowledge_store(
  knowledge_collection_name=HR_KNOWLEDGE_COLLECTION,
  db_connection_string=db_connection_string,
)

app.include_router(
  create_hr_router(
    qwen_client,
    qwen_model,
    dashscope_api_key,
    knowledge_store=hr_knowledge_store,
    fastapi_app=app,
  )
)

app.state.hr_knowledge_store = hr_knowledge_store
app.state.hr_knowledge_collection_name = HR_KNOWLEDGE_COLLECTION
app.state.hr_knowledge_pdf_path = HR_KNOWLEDGE_PDF_PATH

hr_ks_count = count_knowledge_store_documents(
  knowledge_collection_name=HR_KNOWLEDGE_COLLECTION,
  db_connection_string=db_connection_string,
)
print(f"HR knowledge store initialized with {hr_ks_count} documents")

async def _upsert_hr_knowledge_pdf(
  *,
  pdf: UploadFile,
  category: str | None = None,
  user_id: str | None = None,
  override_filename: str | None = None,
) -> dict:
  if not db_connection_string:
    raise HTTPException(status_code=500, detail="Missing SUPABASE_DB_URL")

  content_type = (pdf.content_type or "").lower()
  if content_type not in ("application/pdf", "application/octet-stream"):
    raise HTTPException(status_code=400, detail=f"Expected a PDF upload, got content_type={pdf.content_type!r}")

  store = getattr(app.state, "hr_knowledge_store", None)
  if store is None:
    raise HTTPException(status_code=500, detail="HR knowledge store not initialized")

  collection_name = getattr(app.state, "hr_knowledge_collection_name", HR_KNOWLEDGE_COLLECTION)

  base_dir = os.path.dirname(getattr(app.state, "hr_knowledge_pdf_path", HR_KNOWLEDGE_PDF_PATH))
  os.makedirs(base_dir, exist_ok=True)

  # Determine filename for dedupe + updates.
  source_filename_raw = (override_filename or pdf.filename or "").strip()
  source_filename = os.path.basename(source_filename_raw) if source_filename_raw else None
  if not source_filename:
    raise HTTPException(status_code=400, detail="Missing filename (upload must include a filename or pass filename=...)")

  hr_base_path = getattr(app.state, "hr_knowledge_pdf_path", HR_KNOWLEDGE_PDF_PATH)
  should_persist = source_filename == os.path.basename(hr_base_path)

  source_hash: str | None = None
  added: int = 0
  removed: int = 0

  fd, tmp_path = tempfile.mkstemp(prefix="hr_knowledge.", suffix=".pdf", dir=base_dir)
  saved_path = tmp_path
  try:
    with os.fdopen(fd, "wb") as f:
      shutil.copyfileobj(pdf.file, f)

    try:
      source_hash = sha256_file(tmp_path)
    except Exception:
      source_hash = None

    if knowledge_store_has_pdf_source(
      knowledge_collection_name=collection_name,
      db_connection_string=db_connection_string,
      source_filename=source_filename,
      source_hash=source_hash,
    ):
      total = count_knowledge_store_documents(
        knowledge_collection_name=collection_name,
        db_connection_string=db_connection_string,
      )
      return {
        "status": "skipped",
        "reason": "duplicate_pdf",
        "collection": collection_name,
        "removed_documents": 0,
        "added_documents": 0,
        "documents": total,
        "pdf_name": pdf.filename,
        "source_filename": source_filename,
        "source_hash": source_hash,
        "persisted_to_base_path": should_persist,
      }

    if should_persist:
      # Keep the canonical HR base PDF on disk for future restarts.
      os.replace(tmp_path, hr_base_path)
      saved_path = hr_base_path

    if knowledge_store_has_pdf_filename(
      knowledge_collection_name=collection_name,
      db_connection_string=db_connection_string,
      source_filename=source_filename,
    ):
      removed = purge_knowledge_store_pdf_filename(
        knowledge_collection_name=collection_name,
        db_connection_string=db_connection_string,
        source_filename=source_filename,
      )

    added = update_hr_knowledge_store_from_pdf(
      store,
      pdf_path=saved_path,
      knowledge_collection_name=collection_name,
      db_connection_string=db_connection_string,
      purge_existing=False,
      category=category,
      user_id=user_id,
      source_hash=source_hash,
      source_filename=source_filename,
    )
  finally:
    # Only delete the temp file when we didn't persist it to the base PDF path.
    if saved_path == tmp_path:
      try:
        os.unlink(tmp_path)
      except Exception:
        pass

  total = count_knowledge_store_documents(
    knowledge_collection_name=collection_name,
    db_connection_string=db_connection_string,
  )
  action = "updated" if removed > 0 else "created"
  return {
    "status": "ok",
    "action": action,
    "collection": collection_name,
    "removed_documents": removed,
    "added_documents": added,
    "documents": total,
    "pdf_name": pdf.filename,
    "source_filename": source_filename,
    "source_hash": source_hash,
    "persisted_to_base_path": should_persist,
  }

def _filename_from_url(url: str) -> str | None:
  try:
    parsed = urllib.parse.urlparse(url.strip())
  except Exception:
    return None
  if parsed.scheme not in ("http", "https"):
    return None
  base = os.path.basename(parsed.path or "").strip()
  return base or None

def _download_pdf_url_to_path(
  *,
  url: str,
  dest_dir: str,
  max_bytes: int,
  timeout_s: float,
) -> tuple[str, str | None]:
  req = urllib.request.Request(
    url,
    headers={
      "User-Agent": "hr-chatbot-ai-engine/1.0",
      "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.1",
    },
    method="GET",
  )
  try:
    resp_ctx = urllib.request.urlopen(req, timeout=timeout_s)
  except Exception as e:
    raise HTTPException(status_code=400, detail="url open failed") from e

  with resp_ctx as resp:
    content_type = resp.headers.get("Content-Type")
    fd, tmp_path = tempfile.mkstemp(prefix="hr_knowledge.url.", suffix=".pdf", dir=dest_dir)
    total = 0
    try:
      with os.fdopen(fd, "wb") as f:
        while True:
          chunk = resp.read(1024 * 1024)
          if not chunk:
            break
          total += len(chunk)
          if max_bytes and total > max_bytes:
            raise RuntimeError(f"URL download exceeded max_bytes={max_bytes}")
          f.write(chunk)
    except Exception:
      try:
        os.unlink(tmp_path)
      except Exception:
        pass
      raise
    return tmp_path, content_type

async def _upsert_hr_knowledge_pdf_from_url(
  *,
  url: str,
  category: str | None = None,
  user_id: str | None = None,
  override_filename: str | None = None,
) -> dict:
  raw_url = (url or "").strip()
  if not raw_url:
    raise HTTPException(status_code=400, detail="url is empty")

  parsed = urllib.parse.urlparse(raw_url)
  if parsed.scheme not in ("http", "https"):
    raise HTTPException(status_code=400, detail="url must start with http:// or https://")

  base_dir = os.path.dirname(getattr(app.state, "hr_knowledge_pdf_path", HR_KNOWLEDGE_PDF_PATH))
  os.makedirs(base_dir, exist_ok=True)

  max_bytes = int(os.getenv("HR_KNOWLEDGE_URL_MAX_BYTES", "25000000") or "25000000")
  timeout_s = float(os.getenv("HR_KNOWLEDGE_URL_TIMEOUT_S", "30") or "30")

  tmp_path: str | None = None
  try:
    tmp_path, resp_content_type = await run_in_threadpool(
      _download_pdf_url_to_path,
      url=raw_url,
      dest_dir=base_dir,
      max_bytes=max_bytes,
      timeout_s=timeout_s,
    )

    try:
      with open(tmp_path, "rb") as f:
        magic = f.read(4)
      if magic != b"%PDF":
        raise HTTPException(status_code=400, detail="url did not return a PDF")
    except HTTPException:
      raise
    except Exception:
      raise HTTPException(status_code=400, detail="Failed to validate downloaded PDF")

    derived_name = _filename_from_url(raw_url)
    effective_name = (override_filename or derived_name or "hr_knowledge.pdf").strip()
    effective_name = os.path.basename(effective_name) if effective_name else "hr_knowledge.pdf"

    with open(tmp_path, "rb") as f:
      upload = UploadFile(
        file=f,
        filename=derived_name or effective_name,
        headers=Headers({"content-type": "application/pdf"}),
      )
      result = await _upsert_hr_knowledge_pdf(
        pdf=upload,
        category=category,
        user_id=user_id,
        override_filename=effective_name,
      )
      result["url"] = raw_url
      result["url_content_type"] = resp_content_type
      return result
  finally:
    if tmp_path:
      try:
        os.unlink(tmp_path)
      except Exception:
        pass

async def _delete_hr_knowledge_pdf(
  *,
  pdf_filename: str | None = None,
  category: str | None = None,
  user_id: str | None = None,
) -> dict:
  if not db_connection_string:
    raise HTTPException(status_code=500, detail="Missing SUPABASE_DB_URL")

  store = getattr(app.state, "hr_knowledge_store", None)
  if store is None:
    raise HTTPException(status_code=500, detail="HR knowledge store not initialized")

  collection_name = getattr(app.state, "hr_knowledge_collection_name", HR_KNOWLEDGE_COLLECTION)

  base_dir = os.path.dirname(getattr(app.state, "hr_knowledge_pdf_path", HR_KNOWLEDGE_PDF_PATH))
  os.makedirs(base_dir, exist_ok=True)

  # Determine filename for dedupe + updates.
  source_filename = pdf_filename.strip() if pdf_filename else None
  if not source_filename:
    raise HTTPException(status_code=400, detail="Missing filename (delete must include a filename or pass filename=...)")

  added: int = 0
  removed: int = 0

  try:
    if knowledge_store_has_pdf_filename(
      knowledge_collection_name=collection_name,
      db_connection_string=db_connection_string,
      source_filename=source_filename,
    ):
      removed = purge_knowledge_store_pdf_filename(
        knowledge_collection_name=collection_name,
        db_connection_string=db_connection_string,
        source_filename=source_filename,
      )
  except Exception:
    print(f"Error deleting knowledge store documents for filename={source_filename}, collection={collection_name}")

  total = count_knowledge_store_documents(
    knowledge_collection_name=collection_name,
    db_connection_string=db_connection_string,
  )
  action = "deleted"
  return {
    "status": "ok",
    "action": action,
    "collection": collection_name,
    "removed_documents": removed,
    "added_documents": added,
    "documents": total,
    "pdf_name": pdf_filename,
  }

async def _delete_all_hr_knowledge_pdf(
  *,
  pdf_filename: str | None = None,
  category: str | None = None,
  user_id: str | None = None,
) -> dict:
  if not db_connection_string:
    raise HTTPException(status_code=500, detail="Missing SUPABASE_DB_URL")

  store = getattr(app.state, "hr_knowledge_store", None)
  if store is None:
    raise HTTPException(status_code=500, detail="HR knowledge store not initialized")

  collection_name = getattr(app.state, "hr_knowledge_collection_name", HR_KNOWLEDGE_COLLECTION)

  added: int = 0
  removed: int = 0

  try:
    removed = purge_knowledge_store_pdf_filename(
      knowledge_collection_name=collection_name,
      db_connection_string=db_connection_string,
    )
  except Exception:
    print(f"Error deleting all knowledge store documents for collection={collection_name}")

  total = count_knowledge_store_documents(
    knowledge_collection_name=collection_name,
    db_connection_string=db_connection_string,
  )
  action = "deleted"
  return {
    "status": "ok",
    "action": action,
    "collection": collection_name,
    "removed_documents": removed,
    "added_documents": added,
    "documents": total,
    "pdf_name": pdf_filename,
  }

@app.get("/health")
async def health():
  return {"status": "ok"}

@app.post("/hr/knowledge/upload")
async def upload_hr_knowledge(
  pdf: UploadFile | None = File(None),
  url: str | None = Form(None),
  category: str | None = Form(None),
  user_id: str | None = Form(None),
  filename: str | None = Form(None),
):
  """Upload a PDF and upsert it into the HR vector DB (dedupe by filename+sha256)."""
  if url and str(url).strip():
    if pdf is not None:
      raise HTTPException(status_code=400, detail="Provide either pdf or url, not both")
    return await _upsert_hr_knowledge_pdf_from_url(url=url, category=category, user_id=user_id, override_filename=filename)
  if pdf is None:
    raise HTTPException(status_code=400, detail="Missing pdf file (or provide url=...)")
  return await _upsert_hr_knowledge_pdf(pdf=pdf, category=category, user_id=user_id, override_filename=filename)

@app.post("/hr/knowledge/reload")
async def reload_hr_knowledge(pdf: UploadFile = File(...)):
  """(Deprecated) Upload/update the base HR PDF. Prefer POST /hr/knowledge/upload."""
  base_name = os.path.basename(getattr(app.state, "hr_knowledge_pdf_path", HR_KNOWLEDGE_PDF_PATH))
  return await _upsert_hr_knowledge_pdf(pdf=pdf, override_filename=base_name)

@app.post("/hr/knowledge/add")
async def add_hr_knowledge(
  pdf: UploadFile = File(...),
  category: str | None = Form(None),
  user_id: str | None = Form(None),
):
  """(Deprecated) Upload a PDF to the HR knowledge store. Prefer POST /hr/knowledge/upload."""
  return await _upsert_hr_knowledge_pdf(pdf=pdf, category=category, user_id=user_id)

@app.post("/hr/knowledge/delete")
async def delete_hr_knowledge(
  pdf_filename: str | None = Form(None),
  category: str | None = Form(None),
  user_id: str | None = Form(None),
):
  return await _delete_hr_knowledge_pdf(pdf_filename=pdf_filename, category=category, user_id=user_id)

@app.post("/hr/knowledge/delete_all")
async def delete_all_hr_knowledge(
  category: str | None = Form(None),
  user_id: str | None = Form(None),
):
  return await _delete_all_hr_knowledge_pdf(category=category, user_id=user_id)

@app.post("/chatbot")
async def chatbot(payload: ChatRequest):
  messages = _sanitize_messages(payload.messages)
  if not messages:
    raise HTTPException(status_code=400, detail="messages required")

  if not dashscope_api_key:
    raise HTTPException(status_code=500, detail="Missing DASHSCOPE_API_KEY")

  try:
    system = _system_message(payload.persona_name, payload.persona_age, payload.persona_gender)
    messages_payload = []
    if system:
      messages_payload.append({"role": "system", "content": system})
    messages_payload.append({"role": "user", "content": messages[0].content})

    completion = qwen_client.chat.completions.create(
      model=qwen_model,
      messages=messages_payload
    )
    reply = completion.choices[0].message.content
    return {"reply": reply}
  except Exception as exc:
    raise HTTPException(status_code=500, detail=str(exc))

@app.post("/register")
@app.post("/register/")
async def register(payload: RegisterRequest):
  if not os.getenv("SUPABASE_URL") or not os.getenv("SUPABASE_ANON_KEY"):
    return JSONResponse(
      status_code=500,
      content={"error": "Missing Supabase credentials"}
    )

  email = payload.email.strip().lower()
  name = payload.name.strip()
  if not email or "@" not in email:
    return JSONResponse(status_code=400, content={"error": "Invalid email"})
  if not payload.password or len(payload.password) < 6:
    return JSONResponse(status_code=400, content={"error": "Password too short"})

  try:
    existing = supabase.table("users").select("id").eq("email", email).execute()
    if getattr(existing, "data", None):
      return JSONResponse(status_code=400, content={"error": "User already exists"})
    if getattr(existing, "error", None):
      return JSONResponse(status_code=400, content={"error": str(existing.error)})

    password_hash = pwd_context.hash(payload.password)
    insert_result = (
      supabase.table("users")
      .insert({
        "email": email,
        "password_hash": password_hash,
        "name": name,
        "picture": payload.picture,
      })
      .execute()
    )
    if getattr(insert_result, "error", None):
      return JSONResponse(status_code=400, content={"error": str(insert_result.error)})
  except Exception as exc:
    message = str(exc)
    if "already registered" in message.lower() or "user already exists" in message.lower():
      return JSONResponse(status_code=400, content={"error": "User already exists"})
    return JSONResponse(status_code=400, content={"error": message})

  return {"message": "Registration successful"}

@app.post("/token")
@app.post("/token/")
async def token(
  email: str = Form(...),
  password: str = Form(...)
):
  if not os.getenv("SUPABASE_URL") or not os.getenv("SUPABASE_ANON_KEY"):
    return JSONResponse(
      status_code=500,
      content={"error": "Missing Supabase credentials"}
    )

  email_clean = email.strip().lower()
  if not email_clean or "@" not in email_clean:
    return JSONResponse(status_code=400, content={"error": "Invalid email"})

  try:
    user_result = (
      supabase.table("users")
      .select("id,email,password_hash,name,picture")
      .eq("email", email_clean)
      .limit(1)
      .execute()
    )
    if getattr(user_result, "error", None):
      return JSONResponse(status_code=401, content={"error": str(user_result.error)})
  except Exception as exc:
    message = str(exc)
    return JSONResponse(status_code=401, content={"error": message})

  users = getattr(user_result, "data", None) or []
  user = users[0] if users else None
  if user is None:
    return JSONResponse(status_code=401, content={"error": "Invalid credentials"})
  if not pwd_context.verify(password, user.get("password_hash", "")):
    return JSONResponse(status_code=401, content={"error": "Invalid credentials"})

  jwt_secret = os.getenv("JWT_SECRET", "")
  if not jwt_secret:
    return JSONResponse(status_code=500, content={"error": "Missing JWT_SECRET"})
  expires_minutes = int(os.getenv("JWT_EXPIRES_MINUTES", "60"))
  now = datetime.now(timezone.utc)
  payload = {
    "sub": str(user["id"]),
    "email": user["email"],
    "exp": now + timedelta(minutes=expires_minutes),
    "iat": now,
  }
  token_value = jwt.encode(payload, jwt_secret, algorithm="HS256")

  user_info = {
    "id": user.get("id"),
    "email": user.get("email"),
    "name": user.get("name") or "",
    "picture": user.get("picture"),
  }

  return {
    "access_token": token_value,
    "token_type": "bearer",
    "user": user_info
  }
