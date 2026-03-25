import os
from fastapi import FastAPI, HTTPException, Form
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from openai import OpenAI
from .supabase_client import supabase
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from .workflow import create_planning_router

load_dotenv()

app = FastAPI(title="AI Engine Service")
app.add_middleware(
  CORSMiddleware,
  allow_origins=["*"],
  allow_credentials=False,
  allow_methods=["*"],
  allow_headers=["*"],
)

openai_client = OpenAI()
openai_model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
qwen_model = os.getenv("QWEN_MODEL", "qwen-flash")
dashscope_api_key = os.getenv("DASHSCOPE_API_KEY", "")

qwen_client = OpenAI(
  api_key=dashscope_api_key,
  base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
)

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

app.include_router(create_planning_router(qwen_client, qwen_model, dashscope_api_key))

@app.get("/health")
async def health():
  return {"status": "ok"}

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

  try:
    auth_response = supabase.auth.sign_up({
      "email": email,
      "password": payload.password,
      "options": {
        "data": {
          "name": name,
          "picture": payload.picture,
        }
      }
    })
    print("Auth response:", auth_response)
  except Exception as exc:
    message = str(exc)
    if "already registered" in message.lower() or "user already exists" in message.lower():
      return JSONResponse(status_code=400, content={"error": "User already exists"})
    return JSONResponse(status_code=400, content={"error": message})

  if getattr(auth_response, "user", None) is None:
    return JSONResponse(status_code=400, content={"error": "Registration failed"})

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
    auth_response = supabase.auth.sign_in_with_password({
      "email": email_clean,
      "password": password
    })
  except Exception as exc:
    message = str(exc)
    return JSONResponse(status_code=401, content={"error": message})

  session = getattr(auth_response, "session", None)
  user = getattr(auth_response, "user", None)

  if session is None or user is None:
    return JSONResponse(status_code=401, content={"error": "Invalid credentials"})

  user_info = {
    "id": user.id,
    "email": user.email,
    "name": (user.user_metadata or {}).get("name", ""),
    "picture": (user.user_metadata or {}).get("picture", None),
  }

  return {
    "access_token": session.access_token,
    "token_type": session.token_type or "bearer",
    "user": user_info
  }
