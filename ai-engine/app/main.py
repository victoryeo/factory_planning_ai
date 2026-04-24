import os
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException, Form
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from openai import OpenAI
from .supabase_client import supabase
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from .workflow import create_planning_router
from passlib.context import CryptContext
import jwt
from .task_handlers import TaskMessageRequest, _handle_task_message
from .knowledge import build_factory_knowledge_store, count_knowledge_store_documents
from .knowledge import build_hr_knowledge_store
from contextlib import asynccontextmanager
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Store session in a global or state variable
#mcp_session = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    #global mcp_session
    # Define server parameters (e.g., a local python script acting as an MCP server)
    params = StdioServerParameters(command="python", args=["mcp/mcp_server.py", "--run-server"])
    
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            try:
              await session.initialize()
              app.state.mcp_session = session
              yield  # App is running here
            except Exception as e:
              print(f"MCP init failed: {e}")
              raise
    # Cleanup happens after yield

load_dotenv()

app = FastAPI(lifespan=lifespan, title="AI Engine Service")
app.add_middleware(
  CORSMiddleware,
  allow_origins=["*"],
  allow_credentials=False,
  allow_methods=["*"],
  allow_headers=["*"],
)

@app.get("/toolchat")
async def toolchat(query: str = None, 
                   tool_name: str = "some_tool", 
                   a: float = None, 
                   b: float = None):
    if not hasattr(app.state, 'mcp_session') or not app.state.mcp_session:
      raise HTTPException(503, "MCP not ready")
    
    # Map tool names to their expected parameters
    tool_params = {
        "get_greeting": {"name": query},      # Map 'query' to 'name'
        "add_numbers": {"a": a, "b": b},  # You'll need to parse this better
        "mock_call_odoo_api": {"endpoint": "/api/odoo", "data": {"query": query}},
        "call_odoo_mrp_production": {"endpoint": "json/2/mrp.production/search_read", "data": {"query": query}},
        "call_odoo_api": {"endpoint": "json/2", "data": {"query": query}}
    }
    
    # Get the correct parameters for the requested tool
    arguments = tool_params.get(tool_name, {"query": query})
    print(f"Calling tool '{tool_name}' with arguments: {arguments}")
    try:
        result = await app.state.mcp_session.call_tool(tool_name, arguments)
        
        # Extract and return just the text response
        if hasattr(result, 'content') and len(result.content) > 0:
            return {"response": result.content[0].text}
        return {"response": str(result)}
        
    except Exception as e:
        raise HTTPException(500, f"MCP call failed: {str(e)}")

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

factory_knowledge_store = build_factory_knowledge_store(
  knowledge_collection_name="noodle_factory_knowledge", 
  db_connection_string=db_connection_string
)
factory_ks_count = count_knowledge_store_documents(
  knowledge_collection_name="noodle_factory_knowledge", 
  db_connection_string=db_connection_string
)
print(f"Factory knowledge store initialized with {factory_ks_count} documents")

"""
hr_knowledge_store = build_hr_knowledge_store(
  knowledge_collection_name="noodle_hr_knowledge", 
  db_connection_string=db_connection_string
)
hr_ks_count = count_knowledge_store_documents(
  knowledge_collection_name="noodle_hr_knowledge", 
  db_connection_string=db_connection_string
)
print(f"HR knowledge store initialized with {hr_ks_count} documents")
"""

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
  create_planning_router(
    qwen_client,
    qwen_model,
    dashscope_api_key,
    knowledge_store=factory_knowledge_store,
    fastapi_app=app,
  )
)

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

@app.post("/manager/tasks")
@app.post("/manager/tasks/")
async def manager_tasks(payload: TaskMessageRequest):
  return _handle_task_message(
    "manager",
    payload,
    qwen_client=qwen_client,
    qwen_model=qwen_model,
    dashscope_api_key=dashscope_api_key,
  )

@app.get("/manager/tasks")
@app.get("/manager/tasks/")
async def manager_tasks_get():
  return {"tasks": []}

@app.post("/worker/tasks")
@app.post("/worker/tasks/")
async def worker_tasks(payload: TaskMessageRequest):
  return _handle_task_message(
    "worker",
    payload,
    qwen_client=qwen_client,
    qwen_model=qwen_model,
    dashscope_api_key=dashscope_api_key,
  )

@app.get("/worker/tasks")
@app.get("/worker/tasks/")
async def worker_tasks_get():
  return {"tasks": []}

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
