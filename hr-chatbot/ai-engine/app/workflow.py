import os
import json
import re
from typing import Any, Literal, List

from fastapi import APIRouter, HTTPException, FastAPI, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import ExpiredSignatureError, InvalidTokenError
from langgraph.graph import END, StateGraph
from pydantic import BaseModel
from langchain.schema import Document
from langchain_postgres.vectorstores import PGVector
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import MessagesState, START
from langchain_core.messages import AIMessage, HumanMessage, BaseMessage

def create_hr_router(
  qwen_client,
  qwen_model: str,
  dashscope_api_key: str,
  knowledge_store: PGVector | None,
  fastapi_app: FastAPI | None = None,
) -> APIRouter:
  router = APIRouter()
  bearer_scheme = HTTPBearer(auto_error=False)

  def _verify_jwt(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
  ) -> dict[str, Any]:
    """Verify Authorization: Bearer <jwt> and return decoded claims."""
    if credentials is None or not credentials.scheme or credentials.scheme.lower() != "bearer":
      raise HTTPException(status_code=401, detail="Missing bearer token")

    # to check the JWT signature, we need the secret key from environment variables
    jwt_secret = os.getenv("JWT_SECRET", "")
    if not jwt_secret:
      raise HTTPException(status_code=500, detail="Missing JWT_SECRET")

    token_value = credentials.credentials
    try:
      return jwt.decode(token_value, jwt_secret, algorithms=["HS256"])
    except ExpiredSignatureError:
      raise HTTPException(status_code=401, detail="Token expired")
    except InvalidTokenError:
      raise HTTPException(status_code=401, detail="Invalid token")

  def _get_knowledge_store() -> PGVector | None:
    if fastapi_app is not None and hasattr(fastapi_app, "state"):
      return getattr(fastapi_app.state, "hr_knowledge_store", None) or knowledge_store
    return knowledge_store

  class HRRequest(BaseModel):
    assistant_type: Literal["admin", "employee"] | None = None
    message: str
    user_id: str | None = None
    thread_id: str | None = None

  class HRState(MessagesState):
    input: str
    route: Literal["admin", "employee"]
    assistant_type: str | None
    response: str

  #_to_openai_chat_messages() extracts the last 12 messages for context
  def _to_openai_chat_messages(messages: list[BaseMessage], max_messages: int = 12) -> list[dict]:
    """Convert LangChain messages to OpenAI-compatible {role, content} dicts.

    Only includes human/ai messages (system is set per-agent).
    """
    filtered: list[BaseMessage] = [m for m in (messages or []) if m.type in ("human", "ai")]
    filtered = filtered[-max_messages:]
    out: list[dict] = []
    for m in filtered:
      if m.type == "human":
        out.append({"role": "user", "content": m.content})
      elif m.type == "ai":
        out.append({"role": "assistant", "content": m.content})
    return out

  def _latest_user_text(state: HRState) -> str:
    text = (state.get("input") or "").strip()
    if text:
      return text
    msgs = state.get("messages") or []
    if msgs and getattr(msgs[-1], "type", None) == "human":
      return (msgs[-1].content or "").strip()
    return ""

  def _ingest_input(state: HRState) -> dict:
    user_text = _latest_user_text(state)
    if not user_text:
      return {}
    return {"messages": [HumanMessage(content=user_text)], "input": user_text}

  def _hr_classifier(state: HRState) -> dict:
    assistant_type = (state.get("assistant_type") or "").strip().lower()
    if assistant_type in ("admin", "employee"):
      return {"route": assistant_type}

    text = _latest_user_text(state).lower()
    admin_keywords = {
      "admin", "administrator", "employee records", "payroll",
    }
    employee_keywords = {
      "hr", "human resources", "leave policy", "benefits", "vacation", "sick leave",
    }

    if any(keyword in text for keyword in admin_keywords):
      return {"route": "admin"}
    if any(keyword in text for keyword in employee_keywords):
      return {"route": "employee"}
    return {"route": "employee"}

  def _format_documents(
    docs: List[Document],
    *,
    max_chars_per_doc: int = 0,
    include_metadata: bool = False,
  ) -> str:
    """Format documents for logs/prompts without hiding content boundaries."""
    if not docs:
      return "No relevant documents found."

    formatted: list[str] = []
    for i, doc in enumerate(docs, 1):
      content = doc.page_content or ""
      truncated = False
      if max_chars_per_doc > 0 and len(content) > max_chars_per_doc:
        content = content[:max_chars_per_doc]
        truncated = True

      meta = dict(getattr(doc, "metadata", None) or {})
      if include_metadata:
        meta_bits = []
        for k in ("source_filename", "source_hash", "chunk_index", "chunk_char_start", "page", "page_count"):
          if k in meta and meta[k] is not None:
            meta_bits.append(f"{k}={meta[k]}")
        meta_str = f" ({', '.join(meta_bits)})" if meta_bits else ""
      else:
        meta_str = ""

      suffix = f"\n…(truncated, total_chars={len(doc.page_content or '')})" if truncated else ""
      formatted.append(f"Document {i}{meta_str}:\n<<<\n{content}\n>>>{suffix}")

    return "\n\n".join(formatted)

  def _format_source_citations(docs: List[Document], *, max_sources: int = 8) -> str:
    """Return a compact 'Sources' section from retrieved doc metadata."""
    if not docs:
      return ""

    seen: set[tuple[str, int | None]] = set()
    items: list[str] = []
    for doc in docs:
      meta = dict(getattr(doc, "metadata", None) or {})
      filename = (meta.get("source_filename") or meta.get("source") or "").strip()
      if not filename:
        continue

      page_raw = meta.get("page")
      page: int | None = None
      if isinstance(page_raw, int):
        # Many loaders use 0-based pages.
        page = page_raw + 1
      elif isinstance(page_raw, str):
        try:
          page = int(page_raw) + 1
        except Exception:
          page = None
      page = None  # set page to None for deduplication since it's often unreliable

      key = (filename, page)
      if key in seen:
        continue
      seen.add(key)

      if page is None:
        items.append(f"- {filename}")
      else:
        items.append(f"- {filename} (page {page})")

      if len(items) >= max(1, max_sources):
        break

    if not items:
      return ""
    return "\n\nSources:\n" + "\n".join(items)

  def _strip_model_sources(reply: str) -> str:
    """Remove model-generated source blocks; backend citations are appended separately."""
    return re.sub(r"\n{1,}\s*Sources:\s*(?:\n\s*[-*].*)+\s*$", "", reply.strip(), flags=re.IGNORECASE)
    
  async def _hr_employee_agent(state: HRState) -> dict:
    user_text = _latest_user_text(state)
    print("Invoking employee agent with input:", user_text)
    relevant_docs = []

    store = _get_knowledge_store()
    if store is not None:
      try:
        k = int((os.getenv("HR_RETRIEVAL_K", "8") or "8").strip())
      except Exception:
        k = 5
      relevant_docs = store.similarity_search(user_text, k=max(1, k))

    # Use different formatting for logs vs prompt to avoid "gaps" caused by aggressive truncation.
    #try:
    #  log_chars = int((os.getenv("HR_RETRIEVED_DOC_LOG_CHARS", "2000") or "2000").strip())
    #except Exception:
    #  log_chars = 2000
    #formatted_docs_for_log = _format_documents(relevant_docs, max_chars_per_doc=log_chars, include_metadata=True)
    #print("Retrieved documents for employee agent:\n", formatted_docs_for_log)

    try:
      prompt_chars = int((os.getenv("HR_RETRIEVED_DOC_PROMPT_CHARS", "4000") or "4000").strip())
    except Exception:
      prompt_chars = 4000
    formatted_docs = _format_documents(relevant_docs, max_chars_per_doc=prompt_chars, include_metadata=False)
    
    prompt_content = (
      "You are an AI HR Administrator for a noodle factory. Provide concise, "
      "actionable guidance to employees based STRICTLY on the 'Retrieved HR Content' below. "
      "CRITICAL RULES:\n"
      "- If the answer is NOT explicitly in the retrieved content, say: "
        "'I don't have this information in my HR knowledge base. Please contact HR directly.'\n"
      "- Do NOT use prior knowledge or make assumptions about company policies\n"
      "- Output as a short bulleted list when appropriate\n"
      "- If key inputs are missing, ask 1-2 short clarifying questions\n"
      "- Do NOT add a 'Sources' section or cite 'Document 1/2/etc' in your answer; sources are appended automatically\n\n"
      "Retrieved HR Content (USE ONLY THIS):\n"
      f"{formatted_docs}\n\n"
      "If the content above doesn't contain the answer, state that clearly."
    )
    history_messages = _to_openai_chat_messages(state.get("messages") or [])
    print(f"Employee agent History messages:\n{history_messages}")
    completion = qwen_client.chat.completions.create(
      model=qwen_model,
      messages=[
        {
          "role": "system",
          "content": prompt_content
        },
        *history_messages,
      ],
    )
    reply = completion.choices[0].message.content or ""
    reply = _strip_model_sources(reply)

    citations = _format_source_citations(relevant_docs)
    if citations:
      reply = f"{reply}{citations}"
    return {"response": reply, "messages": [AIMessage(content=reply)]}

  def _hr_admin_agent(state: HRState) -> dict:
    user_text = _latest_user_text(state)
    print("Invoking admin agent with input:", user_text)
    relevant_docs = []

    store = _get_knowledge_store()
    if store is not None:
      relevant_docs = store.similarity_search(user_text, k=3)
    formatted_docs = _format_documents(relevant_docs, max_chars_per_doc=2000, include_metadata=True)
    system_prompt = (
      "You are an AI HR Administrator for a noodle factory. Provide concise, "
      "actionable guidance, prioritize safety and compliance, and output any "
      "answer as a short bulleted list when appropriate."
      "Retrieved HR Content:\n"
      f"{formatted_docs}"
    )
    history_messages = _to_openai_chat_messages(state.get("messages") or [])
    completion = qwen_client.chat.completions.create(
      model=qwen_model,
      messages=[
        {"role": "system", "content": system_prompt},
        *history_messages,
      ],
    )
    reply = completion.choices[0].message.content or ""
    return {"response": reply, "messages": [AIMessage(content=reply)]}

  def _hr_router(state: HRState) -> str:
    return "employee_agent" if state.get("route") == "employee" else "admin_agent"

  memory = MemorySaver()

  hr_graph = StateGraph(HRState)
  hr_graph.add_node("ingest", _ingest_input)
  hr_graph.add_node("classifier", _hr_classifier)
  hr_graph.add_node("employee_agent", _hr_employee_agent)
  hr_graph.add_node("admin_agent", _hr_admin_agent)
  hr_graph.add_edge(START, "ingest")
  hr_graph.add_edge("ingest", "classifier")
  hr_graph.add_conditional_edges("classifier", _hr_router, {
    "employee_agent": "employee_agent",
    "admin_agent": "admin_agent"
  })
  hr_graph.add_edge("employee_agent", END)
  hr_graph.add_edge("admin_agent", END)
  try:
    hr_workflow = hr_graph.compile(checkpointer=memory)
  except TypeError:
    # Backwards-compat for older langgraph versions
    hr_workflow = hr_graph.compile(checkpoint=memory)

  @router.post("/askhr")
  #async def ask_hr(payload: HRRequest, _claims: dict = Depends(_verify_jwt)):
  async def ask_hr(payload: HRRequest):
    print("Received askhr request:", payload.dict())
    user_input = payload.message.strip() if payload.message else ""
    assistant_type = payload.assistant_type
    if not user_input:
      raise HTTPException(status_code=400, detail="input required")

    if not dashscope_api_key:
      raise HTTPException(status_code=500, detail="Missing DASHSCOPE_API_KEY")

    thread_id = (payload.thread_id or payload.user_id or "conversation-1").strip()
    print(f"Received askhr request: thread_id={thread_id}, assistant_type={assistant_type}, message={user_input[:100]}...")
    config = {"configurable": {"thread_id": f"hr:{thread_id}:{assistant_type or 'auto'}"}}

    try:
      # assistant_type is admin or employee or None (auto)
      if hasattr(hr_workflow, "ainvoke"):
        result = await hr_workflow.ainvoke({"input": user_input, "assistant_type": assistant_type}, config=config)
      else:
        result = hr_workflow.invoke({"input": user_input, "assistant_type": assistant_type}, config=config)
      return {"assistant_response": result.get("response", "")}
    except Exception as exc:
      print(f"Error: {str(exc)}")
      raise HTTPException(status_code=500, detail=str(exc))

  return router
