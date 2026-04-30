import os
import shutil
import tempfile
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
from .knowledge import count_knowledge_store_documents
from .knowledge import build_hr_knowledge_store
from .knowledge import update_hr_knowledge_store_from_pdf
from .knowledge import sha256_file, knowledge_store_has_pdf_source

load_dotenv()

app = FastAPI(title="AI Engine Service")
app.add_middleware(
  CORSMiddleware,
  allow_origins=["*"],
  allow_credentials=False,
  allow_methods=["*"],
  allow_headers=["*"],
)

# Environment variables and clients
openai_model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
qwen_model = os.getenv("QWEN_MODEL", "qwen-flash")
dashscope_api_key = os.getenv("DASHSCOPE_API_KEY", "")
db_connection_string = os.getenv("SUPABASE_DB_URL", "")

openai_client = OpenAI()
qwen_client = OpenAI(
  api_key=dashscope_api_key,
  base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
)

HR_KNOWLEDGE_COLLECTION = os.getenv("HR_KNOWLEDGE_COLLECTION", "noodle_hr_knowledge") or "noodle_hr_knowledge"
HR_KNOWLEDGE_PDF_PATH = os.path.abspath(
  os.path.join(os.path.dirname(__file__), "..", "data", "HR_ChatBot.pdf")
)

hr_knowledge_store = build_hr_knowledge_store(
  knowledge_collection_name=HR_KNOWLEDGE_COLLECTION,
  db_connection_string=db_connection_string,
)
app.state.hr_knowledge_store = hr_knowledge_store
app.state.hr_knowledge_collection_name = HR_KNOWLEDGE_COLLECTION
app.state.hr_knowledge_pdf_path = HR_KNOWLEDGE_PDF_PATH

hr_ks_count = count_knowledge_store_documents(
  knowledge_collection_name=HR_KNOWLEDGE_COLLECTION,
  db_connection_string=db_connection_string,
)
print(f"HR knowledge store initialized with {hr_ks_count} documents")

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

app.include_router(
  create_hr_router(
    qwen_client,
    qwen_model,
    dashscope_api_key,
    knowledge_store=hr_knowledge_store,
    fastapi_app=app,
  )
)

@app.get("/health")
async def health():
  return {"status": "ok"}

@app.post("/hr/knowledge/reload")
async def reload_hr_knowledge(pdf: UploadFile = File(...)):
  """Upload a new HR_ChatBot.pdf and rebuild the PGVector collection."""
  if not db_connection_string:
    raise HTTPException(status_code=500, detail="Missing SUPABASE_DB_URL")

  content_type = (pdf.content_type or "").lower()
  if content_type not in ("application/pdf", "application/octet-stream"):
    raise HTTPException(status_code=400, detail=f"Expected a PDF upload, got content_type={pdf.content_type!r}")

  target_path = getattr(app.state, "hr_knowledge_pdf_path", HR_KNOWLEDGE_PDF_PATH)
  os.makedirs(os.path.dirname(target_path), exist_ok=True)

  fd, tmp_path = tempfile.mkstemp(prefix="HR_ChatBot.", suffix=".pdf", dir=os.path.dirname(target_path))
  try:
    with os.fdopen(fd, "wb") as f:
      shutil.copyfileobj(pdf.file, f)
    new_hash = None
    try:
      new_hash = sha256_file(tmp_path)
    except Exception:
      new_hash = None

    existing_hash = None
    try:
      if os.path.exists(target_path):
        existing_hash = sha256_file(target_path)
    except Exception:
      existing_hash = None

    if new_hash is not None and existing_hash is not None and new_hash == existing_hash:
      try:
        os.unlink(tmp_path)
      except Exception:
        pass
      collection_name = getattr(app.state, "hr_knowledge_collection_name", HR_KNOWLEDGE_COLLECTION)
      current_count = count_knowledge_store_documents(
        knowledge_collection_name=collection_name,
        db_connection_string=db_connection_string,
      )
      return {
        "status": "skipped",
        "reason": "same_pdf_as_current",
        "collection": collection_name,
        "documents": current_count,
        "pdf_path": target_path,
        "source_hash": new_hash,
        "pdf_name": pdf.filename,
      }

    os.replace(tmp_path, target_path)
  except Exception as exc:
    try:
      os.unlink(tmp_path)
    except Exception:
      pass
    raise HTTPException(status_code=500, detail=f"Failed to save PDF: {exc}")

  collection_name = getattr(app.state, "hr_knowledge_collection_name", HR_KNOWLEDGE_COLLECTION)
  rebuilt_store = build_hr_knowledge_store(
    knowledge_collection_name=collection_name,
    db_connection_string=db_connection_string,
  )
  if rebuilt_store is None:
    raise HTTPException(status_code=500, detail="Failed to rebuild HR knowledge store")

  app.state.hr_knowledge_store = rebuilt_store
  new_count = count_knowledge_store_documents(
    knowledge_collection_name=collection_name,
    db_connection_string=db_connection_string,
  )
  source_hash = None
  try:
    source_hash = sha256_file(target_path)
  except Exception:
    source_hash = None
  return {"status": "ok", "collection": collection_name, "documents": new_count, "pdf_path": target_path, "source_hash": source_hash}

@app.post("/hr/knowledge/add")
async def add_hr_knowledge(
  pdf: UploadFile = File(...),
  category: str | None = Form(None),
  user_id: str | None = Form(None),
):
  """Upload any PDF and append it into the existing HR vector DB collection."""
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

  source_hash: str | None = None
  source_filename: str | None = (pdf.filename or "").strip() or None
  added: int = 0

  fd, tmp_path = tempfile.mkstemp(prefix="hr_knowledge.", suffix=".pdf", dir=base_dir)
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
        "added_documents": 0,
        "documents": total,
        "pdf_name": pdf.filename,
        "source_hash": source_hash,
      }

    added = update_hr_knowledge_store_from_pdf(
      store,
      pdf_path=tmp_path,
      knowledge_collection_name=collection_name,
      db_connection_string=db_connection_string,
      purge_existing=False,
      category=category,
      user_id=user_id,
      source_hash=source_hash,
      source_filename=source_filename,
    )
  finally:
    try:
      os.unlink(tmp_path)
    except Exception:
      pass

  total = count_knowledge_store_documents(
    knowledge_collection_name=collection_name,
    db_connection_string=db_connection_string,
  )
  return {
    "status": "ok",
    "collection": collection_name,
    "added_documents": added,
    "documents": total,
    "pdf_name": pdf.filename,
    "source_hash": source_hash,
  }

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
