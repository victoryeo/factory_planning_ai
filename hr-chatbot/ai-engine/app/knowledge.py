from datetime import datetime
import json
import os
import re
import tempfile
from typing import List, Optional
import urllib.error
import urllib.parse
import urllib.request
import uuid
import hashlib
from langchain.schema import Document
from langchain_postgres.vectorstores import PGVector
from langchain_huggingface import HuggingFaceEmbeddings
from bson import ObjectId
from sqlalchemy import create_engine, text
try:
  # langchain>=0.3 moved splitters to langchain_text_splitters
  from langchain_text_splitters import RecursiveCharacterTextSplitter
except Exception:  # pragma: no cover
  from langchain.text_splitter import RecursiveCharacterTextSplitter

def _build_embeddings(device: str) -> HuggingFaceEmbeddings:
  return HuggingFaceEmbeddings(
    model_name="sentence-transformers/all-MiniLM-L6-v2",
    model_kwargs={"device": device},
    encode_kwargs={"device": device},
  )

def sha256_file(file_path: str, *, chunk_size: int = 1024 * 1024) -> str:
  h = hashlib.sha256()
  with open(file_path, "rb") as f:
    for chunk in iter(lambda: f.read(chunk_size), b""):
      h.update(chunk)
  return h.hexdigest()

def _download_pdf_to_tempfile(
  url: str,
  *,
  timeout_s: float = 15.0,
  user_agent: str = "hr-chatbot/1.0 (+langchain)",
) -> tuple[str, str | None, str]:
  """
  Download a PDF to a temporary file.

  Returns: (temp_path, sha256_hex_or_none, source_filename)
  Raises: Exception on any failure (network/unexpected content).
  """
  parsed = urllib.parse.urlparse(url)
  fallback_filename = os.path.basename(parsed.path or "") or "HR_ChatBot.pdf"
  req = urllib.request.Request(url, headers={"User-Agent": user_agent})

  with urllib.request.urlopen(req, timeout=timeout_s) as resp:
    content_type = (resp.headers.get("Content-Type") or "").lower()
    content_disp = resp.headers.get("Content-Disposition") or ""

    filename = fallback_filename
    # Best-effort filename extraction from Content-Disposition.
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", content_disp, flags=re.IGNORECASE)
    if m:
      filename = os.path.basename(m.group(1).strip()) or filename

    # Stream to disk while hashing.
    h = hashlib.sha256()
    tmp = tempfile.NamedTemporaryFile(prefix="hr_knowledge_", suffix=".pdf", delete=False)
    tmp_path = tmp.name
    try:
      first_chunk = b""
      while True:
        chunk = resp.read(1024 * 1024)
        if not chunk:
          break
        if not first_chunk:
          first_chunk = chunk[:16]
        tmp.write(chunk)
        h.update(chunk)
      tmp.flush()
    finally:
      tmp.close()

  # Validate PDF signature (many servers return HTML login pages with 200 OK).
  if first_chunk[:4] != b"%PDF":
    # Also allow explicit application/pdf even if signature isn't present for some reason.
    if "application/pdf" not in content_type:
      try:
        os.unlink(tmp_path)
      except Exception:
        pass
      raise ValueError(f"URL did not return a PDF (content-type: {content_type or 'unknown'})")

  return tmp_path, h.hexdigest(), filename

def _load_hr_pdf_documents(
  file_path: str,
  *,
  category: str | None = None,
  user_id: str | None = None,
  source_hash: str | None = None,
  source_filename: str | None = None,
) -> List[Document]:
  """Load and chunk HR knowledge from a PDF file."""
  try:
    print(f"Attempting to load HR PDF from: {file_path}")
    if not os.path.exists(file_path):
      print(f"❌ HR PDF not found: {file_path}")
      return []

    try:
      from langchain_community.document_loaders import PyPDFLoader
    except Exception as e:
      print(f"❌ PyPDFLoader unavailable; install `langchain-community` + `pypdf`: {e}")
      return []

    loader = PyPDFLoader(file_path)
    page_docs = loader.load()

    chunk_size = int(os.getenv("HR_KNOWLEDGE_CHUNK_SIZE", "1200") or "1200")
    chunk_overlap = int(os.getenv("HR_KNOWLEDGE_CHUNK_OVERLAP", "200") or "200")

    def _make_splitter():
      try:
        # Keeping separators prevents "missing" whitespace/newlines at chunk boundaries.
        return RecursiveCharacterTextSplitter(
          chunk_size=chunk_size,
          chunk_overlap=chunk_overlap,
          keep_separator=True,
          add_start_index=True,
        )
      except TypeError:
        try:
          return RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            keep_separator=True,
          )
        except TypeError:
          return RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)

    splitter = _make_splitter()

    # By default PyPDFLoader returns one Document per page. Splitting per-page can feel like
    # "gaps" at page boundaries because overlap cannot span across pages.
    join_pages_env = (os.getenv("HR_KNOWLEDGE_JOIN_PAGES", "true") or "true").strip().lower()
    join_pages = join_pages_env in ("1", "true", "yes", "y", "on")
    if join_pages:
      joined_text = "\n\n".join([(d.page_content or "") for d in (page_docs or [])])
      base_meta = dict(page_docs[0].metadata or {}) if page_docs else {}
      base_meta.update({"page_count": len(page_docs or [])})
      documents = splitter.split_documents([Document(page_content=joined_text, metadata=base_meta)])
    else:
      documents = splitter.split_documents(page_docs)

    loaded_at = datetime.now().isoformat()
    for chunk_index, doc in enumerate(documents or []):
      metadata = dict(doc.metadata or {})
      if "chunk_index" not in metadata:
        metadata["chunk_index"] = chunk_index
      if "start_index" in metadata and "chunk_char_start" not in metadata:
        metadata["chunk_char_start"] = metadata.get("start_index")
      metadata.update(
        {
          "source": os.path.basename(file_path),
          "source_filename": source_filename or os.path.basename(file_path),
          "source_hash": source_hash,
          "source_path": file_path,
          "doc_type": "hr_pdf",
          "category": category,
          "user_id": user_id,
          "loaded_at": loaded_at,
        }
      )
      doc.metadata = metadata

    print(f"✅ Loaded {len(documents)} HR chunks from PDF")
    return documents
  except Exception as e:
    print(f"❌ Failed to load HR data: {e}")
    return []

def _sanitize_document_metadata(doc: Document) -> Document:
  if not hasattr(doc, "metadata") or doc.metadata is None:
    doc.metadata = {}
  if not doc.metadata:
    return doc

  clean_metadata: dict = {}
  for k, v in doc.metadata.items():
    if isinstance(v, (uuid.UUID, ObjectId)):
      clean_metadata[k] = str(v)
    elif isinstance(v, dict):
      clean_metadata[k] = {}
      for nk, nv in v.items():
        if isinstance(nv, (uuid.UUID, ObjectId)):
          clean_metadata[k][nk] = str(nv)
        else:
          clean_metadata[k][nk] = nv
    else:
      clean_metadata[k] = v

  doc.metadata = clean_metadata
  return doc

def purge_knowledge_store_collection(knowledge_collection_name: str, db_connection_string: str) -> int:
  """Delete all embeddings for a PGVector collection (keeps the collection row)."""
  if not db_connection_string:
    print("⚠️ Missing DB connection string; skipping purge")
    return 0

  try:
    engine = create_engine(db_connection_string)
    with engine.begin() as conn:
      def _column_exists(table_name: str, column_name: str) -> bool:
        return bool(
          conn.execute(
            text(
              """
              SELECT 1
              FROM information_schema.columns
              WHERE table_schema = 'public'
                AND table_name = :table_name
                AND column_name = :column_name
              LIMIT 1
              """
            ),
            {"table_name": table_name, "column_name": column_name},
          ).scalar()
        )

      if _column_exists("langchain_pg_collection", "id"):
        collection_pk = "id"
      elif _column_exists("langchain_pg_collection", "uuid"):
        collection_pk = "uuid"
      else:
        raise RuntimeError("langchain_pg_collection missing expected primary key column")

      if _column_exists("langchain_pg_embedding", "collection_id"):
        embedding_fk = "collection_id"
      elif _column_exists("langchain_pg_embedding", "collection_uuid"):
        embedding_fk = "collection_uuid"
      else:
        raise RuntimeError("langchain_pg_embedding missing expected collection FK column")

      collection_row = conn.execute(
        text(f"SELECT {collection_pk} FROM langchain_pg_collection WHERE name = :name LIMIT 1"),
        {"name": knowledge_collection_name},
      ).first()
      if not collection_row:
        return 0
      collection_id = collection_row[0]

      result = conn.execute(
        text(f"DELETE FROM langchain_pg_embedding WHERE {embedding_fk} = :collection_id"),
        {"collection_id": collection_id},
      )
      deleted = int(getattr(result, "rowcount", 0) or 0)
      print(f"🧹 Purged {deleted} embeddings from collection '{knowledge_collection_name}'")
      return deleted
  except Exception as e:
    print(f"❌ Failed to purge knowledge store collection: {e}")
    return 0
  finally:
    try:
      engine.dispose()  # type: ignore[name-defined]
    except Exception:
      pass

def update_hr_knowledge_store_from_pdf(
  knowledge_store: PGVector | None,
  *,
  pdf_path: str,
  knowledge_collection_name: str,
  db_connection_string: str,
  purge_existing: bool = True,
  category: Optional[str] = None,
  user_id: Optional[str] = None,
  source_hash: Optional[str] = None,
  source_filename: Optional[str] = None,
) -> int:
  """Replace the contents of an existing HR PGVector collection from a PDF."""
  if knowledge_store is None:
    raise RuntimeError("knowledge_store is not initialized")

  if purge_existing:
    purge_knowledge_store_collection(knowledge_collection_name, db_connection_string)

  docs = _load_hr_pdf_documents(
    pdf_path,
    category=category,
    user_id=user_id,
    source_hash=source_hash,
    source_filename=source_filename,
  )
  if not docs:
    return 0

  try:
    docs = [_sanitize_document_metadata(d) for d in docs]
    knowledge_store.add_documents(docs)
    return len(docs)
  except Exception as e:
    print(f"❌ Failed to add data to knowledge store: {e}")
    return 0

def knowledge_store_has_pdf_source(
  *,
  knowledge_collection_name: str,
  db_connection_string: str,
  source_filename: str | None,
  source_hash: str | None,
) -> bool:
  """Return True if the PGVector collection already contains docs for this filename+hash."""
  if not db_connection_string or not source_hash or not source_filename:
    return False

  engine = None
  try:
    engine = create_engine(db_connection_string)
    with engine.connect() as conn:
      def _column_exists(table_name: str, column_name: str) -> bool:
        return bool(
          conn.execute(
            text(
              """
              SELECT 1
              FROM information_schema.columns
              WHERE table_schema = 'public'
                AND table_name = :table_name
                AND column_name = :column_name
              LIMIT 1
              """
            ),
            {"table_name": table_name, "column_name": column_name},
          ).scalar()
        )

      if _column_exists("langchain_pg_collection", "id"):
        collection_pk = "id"
      elif _column_exists("langchain_pg_collection", "uuid"):
        collection_pk = "uuid"
      else:
        return False

      if _column_exists("langchain_pg_embedding", "collection_id"):
        embedding_fk = "collection_id"
      elif _column_exists("langchain_pg_embedding", "collection_uuid"):
        embedding_fk = "collection_uuid"
      else:
        return False

      if _column_exists("langchain_pg_embedding", "cmetadata"):
        metadata_col = "cmetadata"
      elif _column_exists("langchain_pg_embedding", "metadata"):
        metadata_col = "metadata"
      else:
        return False

      row = conn.execute(
        text(
          f"""
          SELECT 1
          FROM langchain_pg_embedding e
          JOIN langchain_pg_collection c ON e.{embedding_fk} = c.{collection_pk}
          WHERE c.name = :name
            AND e.{metadata_col} ->> 'source_hash' = :source_hash
            AND e.{metadata_col} ->> 'source_filename' = :source_filename
          LIMIT 1
          """
        ),
        {
          "name": knowledge_collection_name,
          "source_hash": source_hash,
          "source_filename": source_filename,
        },
      ).first()
      return bool(row)
  except Exception:
    return False
  finally:
    try:
      if engine is not None:
        engine.dispose()
    except Exception:
      pass

def knowledge_store_has_pdf_filename(
  *,
  knowledge_collection_name: str,
  db_connection_string: str,
  source_filename: str | None,
) -> bool:
  """Return True if the PGVector collection already contains docs for this filename."""
  if not db_connection_string or not source_filename:
    return False

  engine = None
  try:
    engine = create_engine(db_connection_string)
    with engine.connect() as conn:
      def _column_exists(table_name: str, column_name: str) -> bool:
        return bool(
          conn.execute(
            text(
              """
              SELECT 1
              FROM information_schema.columns
              WHERE table_schema = 'public'
                AND table_name = :table_name
                AND column_name = :column_name
              LIMIT 1
              """
            ),
            {"table_name": table_name, "column_name": column_name},
          ).scalar()
        )

      if _column_exists("langchain_pg_collection", "id"):
        collection_pk = "id"
      elif _column_exists("langchain_pg_collection", "uuid"):
        collection_pk = "uuid"
      else:
        return False

      if _column_exists("langchain_pg_embedding", "collection_id"):
        embedding_fk = "collection_id"
      elif _column_exists("langchain_pg_embedding", "collection_uuid"):
        embedding_fk = "collection_uuid"
      else:
        return False

      if _column_exists("langchain_pg_embedding", "cmetadata"):
        metadata_col = "cmetadata"
      elif _column_exists("langchain_pg_embedding", "metadata"):
        metadata_col = "metadata"
      else:
        return False

      row = conn.execute(
        text(
          f"""
          SELECT 1
          FROM langchain_pg_embedding e
          JOIN langchain_pg_collection c ON e.{embedding_fk} = c.{collection_pk}
          WHERE c.name = :name
            AND e.{metadata_col} ->> 'source_filename' = :source_filename
          LIMIT 1
          """
        ),
        {
          "name": knowledge_collection_name,
          "source_filename": source_filename,
        },
      ).first()
      return bool(row)
  except Exception:
    return False
  finally:
    try:
      if engine is not None:
        engine.dispose()
    except Exception:
      pass

def purge_knowledge_store_pdf_filename(
  *,
  knowledge_collection_name: str,
  db_connection_string: str,
  source_filename: str | None = None,
) -> int:
  print(f"Purging knowledge store entries for filename '{source_filename}' in collection '{knowledge_collection_name}'")
  """Delete all embeddings for a specific PDF filename within a PGVector collection."""
  if not db_connection_string:
    print("⚠️ Missing DB connection string; skipping purge")
    return 0

  if not source_filename:
    print("⚠️ Missing source filename; purge ALL")
    return purge_knowledge_store_collection(knowledge_collection_name, db_connection_string)

  engine = None
  try:
    engine = create_engine(db_connection_string)
    with engine.begin() as conn:
      def _column_exists(table_name: str, column_name: str) -> bool:
        return bool(
          conn.execute(
            text(
              """
              SELECT 1
              FROM information_schema.columns
              WHERE table_schema = 'public'
                AND table_name = :table_name
                AND column_name = :column_name
              LIMIT 1
              """
            ),
            {"table_name": table_name, "column_name": column_name},
          ).scalar()
        )

      if _column_exists("langchain_pg_collection", "id"):
        collection_pk = "id"
      elif _column_exists("langchain_pg_collection", "uuid"):
        collection_pk = "uuid"
      else:
        return 0

      if _column_exists("langchain_pg_embedding", "collection_id"):
        embedding_fk = "collection_id"
      elif _column_exists("langchain_pg_embedding", "collection_uuid"):
        embedding_fk = "collection_uuid"
      else:
        return 0

      if _column_exists("langchain_pg_embedding", "cmetadata"):
        metadata_col = "cmetadata"
      elif _column_exists("langchain_pg_embedding", "metadata"):
        metadata_col = "metadata"
      else:
        return 0

      collection_row = conn.execute(
        text(f"SELECT {collection_pk} FROM langchain_pg_collection WHERE name = :name LIMIT 1"),
        {"name": knowledge_collection_name},
      ).first()
      if not collection_row:
        return 0
      collection_id = collection_row[0]

      result = conn.execute(
        text(
          f"""
          DELETE FROM langchain_pg_embedding
          WHERE {embedding_fk} = :collection_id
            AND {metadata_col} ->> 'source_filename' = :source_filename
          """
        ),
        {"collection_id": collection_id, "source_filename": source_filename},
      )
      return int(getattr(result, "rowcount", 0) or 0)
  except Exception:
    return 0
  finally:
    try:
      if engine is not None:
        engine.dispose()
    except Exception:
      pass

def count_knowledge_store_documents(knowledge_collection_name: str, db_connection_string: str) -> int:
  """Return number of documents stored in the PGVector collection."""
  if not db_connection_string:
    print("⚠️ Missing DB connection string; returning 0")
    return 0
  try:
    engine = create_engine(db_connection_string)
    with engine.connect() as conn:
      def _column_exists(table_name: str, column_name: str) -> bool:
        return bool(
          conn.execute(
            text(
              """
              SELECT 1
              FROM information_schema.columns
              WHERE table_schema = 'public'
                AND table_name = :table_name
                AND column_name = :column_name
              LIMIT 1
              """
            ),
            {"table_name": table_name, "column_name": column_name},
          ).scalar()
        )

      # Resolve collection primary key column across schema versions.
      if _column_exists("langchain_pg_collection", "id"):
        collection_pk = "id"
      elif _column_exists("langchain_pg_collection", "uuid"):
        collection_pk = "uuid"
      else:
        raise RuntimeError("langchain_pg_collection missing expected primary key column")

      # Resolve embedding primary key column across schema versions.
      if _column_exists("langchain_pg_embedding", "id"):
        embedding_pk = "id"
      elif _column_exists("langchain_pg_embedding", "uuid"):
        embedding_pk = "uuid"
      else:
        raise RuntimeError("langchain_pg_embedding missing expected primary key column")

      # Resolve embedding -> collection foreign key.
      if _column_exists("langchain_pg_embedding", "collection_id"):
        embedding_fk = "collection_id"
      elif _column_exists("langchain_pg_embedding", "collection_uuid"):
        embedding_fk = "collection_uuid"
      else:
        raise RuntimeError("langchain_pg_embedding missing expected collection FK column")

      result = conn.execute(
        text(
          f"""
          SELECT COUNT(e.{embedding_pk})
          FROM langchain_pg_embedding e
          JOIN langchain_pg_collection c ON e.{embedding_fk} = c.{collection_pk}
          WHERE c.name = :name
          """
        ),
        {"name": knowledge_collection_name},
      )
      count = result.scalar()
    engine.dispose()
    return int(count or 0)
  except Exception as e:
    print(f"❌ Failed to count knowledge store documents: {e}")
    return 0

def build_hr_knowledge_store(knowledge_collection_name: str, db_connection_string: str):
  knowledge_store = None
  pre_delete_env = (os.getenv("HR_KNOWLEDGE_PRE_DELETE_COLLECTION", "false") or "false").strip().lower()
  pre_delete_collection = pre_delete_env in ("1", "true", "yes", "y", "on")

  def _load_hr_knowledge() -> list[dict]:
    """Load HR knowledge from a source (e.g., CSV, PDF, API)"""
    if knowledge_store is None:
      print("⚠️ knowledge_store not available; skipping content load")
      return
    
    print("Loading HR knowledge...")
    odoo_url = os.getenv("ODOO_BASE_URL", "https://erp.sensoft.cloud")
    hr_pdf_url_default = f"{odoo_url}/documents/content/FeDIxBcRTZeyaF0vTLVOsQo36?download=0"
    hr_pdf_url_alternative = f"{odoo_url}/odoo/documents/IlxJLyTMSg2GEylvu7DGxQo21?download=0"
    hr_pdf_url = (os.getenv("HR_KNOWLEDGE_PDF_URL", hr_pdf_url_default) or "").strip()

    hr_data_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "HR_ChatBot.pdf"))

    # Prefer URL source (if available), fallback to bundled PDF.
    temp_pdf_path: str | None = None
    source_filename: str | None = None
    source_hash: str | None = None
    selected_path: str | None = None

    if hr_pdf_url:
      try:
        print(f"Attempting to download HR PDF from URL: {hr_pdf_url}")
        temp_pdf_path, source_hash, source_filename = _download_pdf_to_tempfile(hr_pdf_url)
        selected_path = temp_pdf_path
        # Normalize common filename quirks (e.g., "HR ChatBot .pdf" -> "HR ChatBot.pdf")
        if source_filename:
          source_filename = re.sub(r"\s+(\.pdf)$", r"\1", source_filename, flags=re.IGNORECASE)
        print(f"✅ Downloaded HR PDF from URL as {source_filename}")
      except Exception as e:
        print(f"⚠️ HR URL download failed; falling back to local PDF. Reason: {e}")

    if not selected_path:
      selected_path = hr_data_path
      source_filename = os.path.basename(hr_data_path)
      try:
        source_hash = sha256_file(hr_data_path)
      except Exception:
        source_hash = None

    if selected_path:
      display_name = source_filename or os.path.basename(selected_path)
      print(f"Found HR data at {display_name}, loading...")

      if knowledge_store_has_pdf_source(
        knowledge_collection_name=knowledge_collection_name,
        db_connection_string=db_connection_string,
        source_filename=source_filename,
        source_hash=source_hash,
      ):
        print("⏭️ HR base PDF already loaded; skipping")
        if temp_pdf_path:
          try:
            os.unlink(temp_pdf_path)
          except Exception:
            pass
        return

      print(f"Load from {selected_path} (filename: {source_filename}, hash: {source_hash})")
      hr_docs = _load_hr_pdf_documents(selected_path, source_hash=source_hash, source_filename=source_filename)
      try:
        if hr_docs:
          hr_docs = [_sanitize_document_metadata(doc) for doc in hr_docs]
          knowledge_store.add_documents(hr_docs)
          print(f"✅ Added {len(hr_docs)} documents from HR data")
      except Exception as e:
        print(f"❌ Failed to add data to knowledge store: {e}")
      finally:
        if temp_pdf_path:
          try:
            os.unlink(temp_pdf_path)
          except Exception:
            pass


  def setup_pgvector_store():
    """Setup vector store for this agent"""
    nonlocal knowledge_store
    print("Setup vector store for this agent")
    # Setup embeddings
    print("Setting up embeddings")
    embeddings_device = os.getenv("EMBEDDINGS_DEVICE", "cpu") or "cpu"
    embeddings = _build_embeddings(embeddings_device)
    if embeddings is None:
      print(f"⚠️ Embeddings unavailable; skipping vector store setup")
      return
    try:
      print(f"Setting up PGVector knowledge store with '{knowledge_collection_name}'")
      knowledge_store = PGVector(
        collection_name=knowledge_collection_name,
        connection=db_connection_string,
        embeddings=embeddings,
        distance_strategy="cosine",
        use_jsonb=True,
        pre_delete_collection=pre_delete_collection
      )
    except Exception as e:
      print(f"❌ Knowledge store setup failed for {knowledge_collection_name}: {e}")

  setup_pgvector_store()
  _load_hr_knowledge()
  return knowledge_store
