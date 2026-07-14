# AI Engine Service (FastAPI)

## Setup

1. Copy `.env.example` to `.env` and set Supabase credentials (use anon key).
2. Set `DASHSCOPE_API_KEY`, `DASHSCOPE_BASE_URL` (use `https://dashscope-intl.aliyuncs.com`), and (optionally) `QWEN_MODEL` for the default chatbot.
3. Set `OPENAI_API_KEY` and (optionally) `OPENAI_MODEL` if you want the OpenAI endpoint.
4. (Optional) Set `ODOO_BASE_URL` and `ODOO_API_KEY` if you want the `call_odoo_api` tool to hit Odoo.
5. Install dependencies: `pip install -r requirements.txt`
6. Run: `uvicorn app.main:app --reload --port 7001`

## Endpoints

- `GET /health`

- `POST /register`
  curl -X POST "http://localhost:7001/register" \
   --header "Content-Type: application/json" \
   --data '{"name": "name", "email":"abc@email","password":"mypass"}'

- `POST /token`
  curl -X POST "http://localhost:7001/token" --header 'application/x-www-form-urlencoded' -d "email=abc@email" \
   -d "password=mypass"

- `POST /askhr`
  curl -X POST "http://localhost:7001/askhr" \
  -H "Content-Type: application/json" \
  -d '{
  "message": "What is the leave entitlement?",
  "assistant_type": "employee",
  "user_id": "user123",
  "thread_id": "conv-001"
  }'

- `POST /hr/knowledge/upload` (multipart PDF upload; upserts by `filename + sha256`)
  curl -X POST "http://localhost:7001/hr/knowledge/upload" \
  -F "pdf=@./data/NEW.pdf;type=application/pdf" \
  -F "category=policy" \
  -F "user_id=admin" \
  -F "filename=NEW.pdf"

- `POST /hr/knowledge/upload` (URL download; optional `filename` overrides URL basename)
  curl -X POST "http://localhost:7001/hr/knowledge/upload" \
   -F "url=https://odoo.sensoft.cloud/documents/content/FeDIxBcRTZeyaF0vTLVOsQo36?download=0" \
   -F "category=policy" \
   -F "user_id=admin" \
   -F "filename=HR_Handbook.pdf"

- `POST /hr/knowledge/reload` (deprecated; alias of `/hr/knowledge/upload` for the base `HR_ChatBot.pdf`)
  curl -X POST "http://localhost:7001/hr/knowledge/reload" \
  -F "pdf=@./data/HR_ChatBot.pdf;type=application/pdf"

- `POST /hr/knowledge/add` (deprecated; alias of `/hr/knowledge/upload`)
  curl -X POST "http://localhost:7001/hr/knowledge/add" \
  -F "pdf=@./data/NEW.pdf;type=application/pdf" \
  -F "category=policy" \
  -F "user_id=admin"

- `POST /hr/knowledge/delete` (delete vector db collection based on filename)
  curl -X POST "http://localhost:7001/hr/knowledge/delete" -F "pdf_filename=NEW.pdf" -F "category=policy" -F "user_id=admin"

- `POST /hr/knowledge/delete_all`
  curl -X POST "http://localhost:7001/hr/knowledge/delete_all" -F "category=policy" -F "user_id=admin"

## Migration

python scripts/run-migrations.py
