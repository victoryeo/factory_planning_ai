from pydantic import BaseModel
from fastapi import HTTPException


class TaskMessageRequest(BaseModel):
  message: str
  user_id: str | None = None


def _task_system_prompt(assistant_type: str) -> str:
  if assistant_type == "manager":
    return (
      "You are an AI Floor Manager for a noodle factory. Provide concise, "
      "actionable guidance, prioritize safety and compliance, and output any "
      "tasks or next steps as a short bulleted list when appropriate."
    )
  return (
    "You are an AI Worker Assistant for a noodle factory. Provide clear, "
    "step-by-step instructions, safety reminders, and confirm understanding. "
    "If a task is unsafe or requires approval, say so and suggest escalation."
  )


def _handle_task_message(
  assistant_type: str,
  payload: TaskMessageRequest,
  *,
  qwen_client,
  qwen_model: str,
  dashscope_api_key: str,
):
  print(f"Handling task message for assistant_type='{assistant_type}' with input:", payload.message)
  user_message = (payload.message or "").strip()
  if not user_message:
    raise HTTPException(status_code=400, detail="message required")
  if not dashscope_api_key:
    raise HTTPException(status_code=500, detail="Missing DASHSCOPE_API_KEY")

  try:
    completion = qwen_client.chat.completions.create(
      model=qwen_model,
      messages=[
        {"role": "system", "content": _task_system_prompt(assistant_type)},
        {"role": "user", "content": user_message},
      ],
    )
    reply = completion.choices[0].message.content or ""
    #print("Received completion response:", reply)
    return {"response": reply}
  except Exception as exc:
    raise HTTPException(status_code=500, detail=str(exc))
