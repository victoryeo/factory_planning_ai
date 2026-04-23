from datetime import datetime
import json
import os
import re
from typing import List
import uuid
from langchain.schema import Document
from langchain_postgres.vectorstores import PGVector
from langchain_huggingface import HuggingFaceEmbeddings
from bson import ObjectId
from sqlalchemy import create_engine, text

def build_factory_knowledge_store(knowledge_collection_name: str, db_connection_string: str):
  knowledge_store = None

  def _load_factory_data(file_path: str, category: str | None = None, user_id: str | None = None) -> List[Document]:
    """Load and process data from JSON file"""
    try:
        print(f"Attempting to load data from: {file_path}")
        with open(file_path, 'r', encoding='utf-8') as f:
            try:
                content = f.read()
                # Remove JavaScript-style comments (// ...)
                content = re.sub(r'//.*?$', '', content, flags=re.MULTILINE)
                # Remove multi-line comments (/* ... */)
                content = re.sub(r'/\*.*?\*/', '', content, flags=re.DOTALL)
                data = json.loads(content)
            except json.JSONDecodeError as e:
                print(f"JSON decode error: {e}")
                raise
            
        documents = []
        for noodle in data.get('noodles', []):
            # Create a document for the noodle's overall information
            noodle_doc = {
                'page_content': f"Noodle: {noodle.get('name')} (ID: {noodle.get('noodle_id')})\n                    Ingredients: {', '.join([rm['type'] for rm in noodle.get('rm', [])])}\n"
            }
            
            # Add scores information
            if 'rm' in noodle and noodle['rm']:
                rm = noodle['rm']
                types = [s['type'] for s in rm if 'type' in s]
                qty_by_type = {}
                for s in rm:
                    t = s.get('type')
                    q = s.get('qty')
                    if not t or not isinstance(q, (int, float)):
                        continue
                    qty_by_type[t] = q
                if types:
                    noodle_doc['page_content'] += f"Type: {', '.join(types)}\n"
                if qty_by_type:
                    qty_pairs = [f"{t}: {q}" for t, q in qty_by_type.items()]
                    noodle_doc['page_content'] += f"Quantity: {', '.join(qty_pairs)}\n"

            # Add metadata
            noodle_doc['metadata'] = {
                'source': 'deepseek_data',
                'noodle_id': noodle.get('noodle_id'),
                'noodle_name': noodle.get('name'),
                'category': category,
                'user_id': user_id,
                'loaded_at': datetime.now().isoformat()
            }
            
            documents.append(Document(**noodle_doc))
            
        print(f"✅ Loaded {len(documents)} noodle records from data")
        return documents
              
    except Exception as e:
        print(f"❌ Failed to load factory data: {e}")
        return []
        
  def _load_factory_knowledge() -> list[dict]:
    """Load factory knowledge from a source (e.g., CSV, database, API)"""
    if knowledge_store is None:
      print("⚠️ knowledge_store not available; skipping content load")
      return
    
    print("Loading factory knowledge...")
    # Load from fg_recipe.json if available
    factory_data_path = os.path.abspath(
      os.path.join(os.path.dirname(__file__), '..', 'data', 'fg_recipe.json')
    )
    if os.path.exists(factory_data_path):
      print("Found factory data, loading...")
      factory_docs = _load_factory_data(factory_data_path)
      if factory_docs:
          try:
              for doc in factory_docs:
                  # Ensure metadata exists
                  if not hasattr(doc, 'metadata') or doc.metadata is None:
                      doc.metadata = {}

                  # Convert UUIDs to strings in metadata
                  if hasattr(doc, 'metadata') and doc.metadata:
                      clean_metadata = {}
                      for k, v in doc.metadata.items():
                          if isinstance(v, (uuid.UUID, ObjectId)):
                              clean_metadata[k] = str(v)
                          elif isinstance(v, dict):
                              # Handle nested dictionaries
                              clean_metadata[k] = {}
                              for nk, nv in v.items():
                                  if isinstance(nv, (uuid.UUID, ObjectId)):
                                      clean_metadata[k][nk] = str(nv)
                                  else:
                                      clean_metadata[k][nk] = nv
                          else:
                              clean_metadata[k] = v
                      doc.metadata = clean_metadata
              knowledge_store.add_documents(factory_docs)
              print(f"✅ Added {len(factory_docs)} documents from factory data")
          except Exception as e:
              print(f"❌ Failed to add data to knowledge store: {e}")            


  def _build_embeddings(device: str):
    return HuggingFaceEmbeddings(
      model_name="sentence-transformers/all-MiniLM-L6-v2",
      model_kwargs={"device": device},
      encode_kwargs={"device": device},
    )
    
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
        pre_delete_collection=True
      )
    except Exception as e:
      print(f"❌ Knowledge store setup failed for {knowledge_collection_name}: {e}")

  setup_pgvector_store()
  _load_factory_knowledge()
  return knowledge_store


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

  def _load_hr_data(file_path: str, category: str | None = None, user_id: str | None = None) -> List[Document]:
    """Load and process data from JSON file"""
    try:
        print(f"Attempting to load data from: {file_path}")
        with open(file_path, 'r', encoding='utf-8') as f:
            try:
                content = f.read()
                # Remove JavaScript-style comments (// ...)
                content = re.sub(r'//.*?$', '', content, flags=re.MULTILINE)
                # Remove multi-line comments (/* ... */)
                content = re.sub(r'/\*.*?\*/', '', content, flags=re.DOTALL)
                data = json.loads(content)
            except json.JSONDecodeError as e:
                print(f"JSON decode error: {e}")
                raise
            
        documents = []
        for noodle in data.get('noodles', []):
            # Create a document for the noodle's overall information
            noodle_doc = {
                'page_content': f"Noodle: {noodle.get('name')} (ID: {noodle.get('noodle_id')})\n                    Ingredients: {', '.join([rm['type'] for rm in noodle.get('rm', [])])}\n"
            }
            
            # Add scores information
            if 'rm' in noodle and noodle['rm']:
                rm = noodle['rm']
                types = [s['type'] for s in rm if 'type' in s]
                qty_by_type = {}
                for s in rm:
                    t = s.get('type')
                    q = s.get('qty')
                    if not t or not isinstance(q, (int, float)):
                        continue
                    qty_by_type[t] = q
                if types:
                    noodle_doc['page_content'] += f"Type: {', '.join(types)}\n"
                if qty_by_type:
                    qty_pairs = [f"{t}: {q}" for t, q in qty_by_type.items()]
                    noodle_doc['page_content'] += f"Quantity: {', '.join(qty_pairs)}\n"

            # Add metadata
            noodle_doc['metadata'] = {
                'source': 'deepseek_data',
                'noodle_id': noodle.get('noodle_id'),
                'noodle_name': noodle.get('name'),
                'category': category,
                'user_id': user_id,
                'loaded_at': datetime.now().isoformat()
            }
            
            documents.append(Document(**noodle_doc))
            
        print(f"✅ Loaded {len(documents)} noodle records from data")
        return documents
              
    except Exception as e:
        print(f"❌ Failed to load factory data: {e}")
        return []
        
  def _load_hr_knowledge() -> list[dict]:
    """Load HR knowledge from a source (e.g., CSV, PDF, API)"""
    if knowledge_store is None:
      print("⚠️ knowledge_store not available; skipping content load")
      return
    
    print("Loading HR knowledge...")
    hr_data_path = os.path.abspath(
      os.path.join(os.path.dirname(__file__), '..', 'data', 'HR_ChatBot.pdf')
    )
    if os.path.exists(hr_data_path):
      print("Found factory data, loading...")
      hr_docs = _load_hr_data(hr_data_path)
      if hr_docs:
          try:
              for doc in hr_docs:
                  # Ensure metadata exists
                  if not hasattr(doc, 'metadata') or doc.metadata is None:
                      doc.metadata = {}

                  # Convert UUIDs to strings in metadata
                  if hasattr(doc, 'metadata') and doc.metadata:
                      clean_metadata = {}
                      for k, v in doc.metadata.items():
                          if isinstance(v, (uuid.UUID, ObjectId)):
                              clean_metadata[k] = str(v)
                          elif isinstance(v, dict):
                              # Handle nested dictionaries
                              clean_metadata[k] = {}
                              for nk, nv in v.items():
                                  if isinstance(nv, (uuid.UUID, ObjectId)):
                                      clean_metadata[k][nk] = str(nv)
                                  else:
                                      clean_metadata[k][nk] = nv
                          else:
                              clean_metadata[k] = v
                      doc.metadata = clean_metadata
              knowledge_store.add_documents(hr_docs)
              print(f"✅ Added {len(hr_docs)} documents from HR data")
          except Exception as e:
              print(f"❌ Failed to add data to knowledge store: {e}")            


  def _build_embeddings(device: str):
    return HuggingFaceEmbeddings(
      model_name="sentence-transformers/all-MiniLM-L6-v2",
      model_kwargs={"device": device},
      encode_kwargs={"device": device},
    )
    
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
        pre_delete_collection=True
      )
    except Exception as e:
      print(f"❌ Knowledge store setup failed for {knowledge_collection_name}: {e}")

  setup_pgvector_store()
  _load_hr_knowledge()
  return knowledge_store
