# main.py

# --- 1. IMPORTS AND SETUP ---
import os
import io
import shutil
import datetime
import hashlib
import json
import time
from typing import List, Tuple, Optional
from collections import defaultdict

# FastAPI and related imports
from fastapi import FastAPI, Request, status, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from bson import ObjectId

# Database - ChromaDB
from chroma_client import get_chroma_client

# Security
from passlib.context import CryptContext

# AI and NLP
from openai import AsyncOpenAI, OpenAI
from PyPDF2 import PdfReader

# Environment variables
from dotenv import load_dotenv
load_dotenv()
print("✅ .env file loaded.")

# --- 2. CONFIGURATION ---

# API Keys & other configs
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
CHROMA_DATA_DIR = os.getenv("CHROMA_DATA_DIR", "./chroma_data")
OPENROUTER_MODEL_NAME = "deepseek/deepseek-chat-v3.1"
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-large")  # OpenRouter embedding model
UPLOAD_FOLDER = "MedlinePlus_PDFs"
EMBEDDING_CACHE_FILE = os.path.join(CHROMA_DATA_DIR, "embedding_cache.json")

# Rate limiting settings
MAX_QUERIES_PER_USER_PER_HOUR = int(os.getenv("MAX_QUERIES_PER_HOUR", "100"))
MAX_EMBEDDINGS_PER_MINUTE = int(os.getenv("MAX_EMBEDDINGS_PER_MINUTE", "20"))

if not OPENROUTER_API_KEY:
    print("⚠️ WARNING: OPENROUTER_API_KEY must be set in your .env file.")
    raise ValueError("OPENROUTER_API_KEY is required")

# OpenRouter Configuration
async_openai_client = AsyncOpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url="https://openrouter.ai/api/v1"
)

# Sync OpenAI client for embeddings
sync_openai_client = OpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url="https://openrouter.ai/api/v1"
)

# Rate limiting storage
user_query_timestamps = defaultdict(list)
embedding_request_timestamps = []

print(f"✅ Using OpenRouter for embeddings")
print(f"✅ Embedding model: {EMBEDDING_MODEL}")
print(f"✅ LLM model: {OPENROUTER_MODEL_NAME}")

# FastAPI App Initialization
app = FastAPI(
    title="AI Disease Diagnosis Assistant API",
    description="A RAG backend using Vector Search for disease diagnosis.",
    version="1.1.0",
)
origins = [
  "https://your-frontend.vercel.app",
  "http://localhost:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Security
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Database Connection - ChromaDB
chroma_db = get_chroma_client(persist_directory=CHROMA_DATA_DIR)

# Local File Storage
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


# --- 3. PYDANTIC MODELS ---

class UserSignup(BaseModel):
    email: str = Field(..., example="user@example.com")
    password: str = Field(..., example="securepassword")

class UserSignin(BaseModel):
    email: str = Field(..., example="user@example.com")
    password: str = Field(..., example="securepassword")
    
class User(BaseModel):
    user_id: str
    email: str

class QueryRequest(BaseModel):
    user_id: str = Field(..., example="60c72b2f9b1d8e1f88e1a1b1")
    query: str = Field(..., example="What are the symptoms of allergy?")

# New response model to include sources
class QueryResponse(BaseModel):
    response: str
    sources: List[str]
    status: str
    
class Document(BaseModel):
    filename: str
    size: int
    upload_date: datetime.datetime
    category: str
    chunk_count: int

class ChatMessage(BaseModel):
    query: str
    response: str
    timestamp: datetime.datetime


# --- 4. HELPER FUNCTIONS ---

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_cache_key(text: str) -> str:
    """Generate a cache key for a text string."""
    return hashlib.md5(text.encode('utf-8')).hexdigest()

def load_embedding_cache() -> dict:
    """Load embedding cache from file."""
    if os.path.exists(EMBEDDING_CACHE_FILE):
        try:
            with open(EMBEDDING_CACHE_FILE, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"⚠️ Error loading embedding cache: {e}")
    return {}

def save_embedding_cache(cache: dict):
    """Save embedding cache to file."""
    try:
        os.makedirs(os.path.dirname(EMBEDDING_CACHE_FILE), exist_ok=True)
        with open(EMBEDDING_CACHE_FILE, 'w') as f:
            json.dump(cache, f)
    except Exception as e:
        print(f"⚠️ Error saving embedding cache: {e}")

def check_rate_limit_user(user_id: str) -> bool:
    """Check if user has exceeded their hourly query limit."""
    current_time = time.time()
    hour_ago = current_time - 3600 
    
    # Remove old timestamps
    user_query_timestamps[user_id] = [
        ts for ts in user_query_timestamps[user_id] if ts > hour_ago
    ]
    
    # Check limit
    if len(user_query_timestamps[user_id]) >= MAX_QUERIES_PER_USER_PER_HOUR:
        return False
    
    # Add current timestamp
    user_query_timestamps[user_id].append(current_time)
    return True

def check_rate_limit_embeddings() -> bool:
    """Check if we've exceeded the embedding API rate limit."""
    global embedding_request_timestamps
    current_time = time.time()
    minute_ago = current_time - 60
    
    # Remove old timestamps
    embedding_request_timestamps = [
        ts for ts in embedding_request_timestamps if ts > minute_ago
    ]
    
    # Check limit
    if len(embedding_request_timestamps) >= MAX_EMBEDDINGS_PER_MINUTE:
        return False
    
    # Add current timestamp
    embedding_request_timestamps.append(current_time)
    return True

def extract_text_from_pdf_stream(pdf_stream: io.BytesIO) -> str:
    reader = PdfReader(pdf_stream)
    text = ""
    for page in reader.pages:
        page_text = page.extract_text()
        if page_text:
            text += page_text + "\n"
    return text

def split_text(text: str, chunk_size: int = 500, chunk_overlap: int = 50) -> List[str]:
    words = text.split()
    if not words: return []
    chunks = []
    for i in range(0, len(words), chunk_size - chunk_overlap):
        chunk = " ".join(words[i:i + chunk_size])
        chunks.append(chunk)
    return chunks

def get_embedding(text: str, use_cache: bool = True) -> List[float]:
    """
    Generate embedding using OpenRouter with caching and rate limiting.
    
    Args:
        text: Text to embed
        use_cache: Whether to use cached embeddings
    
    Returns:
        List of floats representing the embedding
    """
    # Check cache first
    if use_cache:
        cache_key = get_cache_key(text)
        cache = load_embedding_cache()
        
        if cache_key in cache:
            print(f"✅ Using cached embedding (saved 1 API call)")
            return cache[cache_key]
    
    # Check rate limit
    if not check_rate_limit_embeddings():
        wait_time = 60 - (time.time() - min(embedding_request_timestamps))
        raise HTTPException(
            status_code=429, 
            detail=f"Rate limit exceeded. Please wait {int(wait_time)} seconds. This protects your API quota."
        )
    
    if not OPENROUTER_API_KEY:
        raise HTTPException(status_code=503, detail="OpenRouter API key is not configured.")
    
    try:
        print(f"🔄 Calling OpenRouter API for embedding (model: {EMBEDDING_MODEL})...")
        
        response = sync_openai_client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=text
        )
        embedding = response.data[0].embedding
        
        print(f"✅ Embedding generated successfully (dimension: {len(embedding)})")
        
        # Cache embeddings
        if use_cache:
            cache_key = get_cache_key(text)
            cache = load_embedding_cache()
            cache[cache_key] = embedding
            
            # Limit cache size to 1000 entries
            if len(cache) > 1000:
                # Remove oldest entries (simple FIFO)
                keys_to_remove = list(cache.keys())[:100]
                for key in keys_to_remove:
                    del cache[key]
            
            save_embedding_cache(cache)
            print(f"💾 Cached embedding for future use")
        
        return embedding
        
    except HTTPException:
        raise
    except Exception as e:
        error_msg = str(e)
        
        # Handle quota errors
        if "429" in error_msg or "quota" in error_msg.lower() or "rate limit" in error_msg.lower():
            print(f"⚠️ OpenRouter API quota/rate limit exceeded!")
            raise HTTPException(
                status_code=429, 
                detail=f"OpenRouter API quota exceeded. Please wait or upgrade your plan."
            )
        
        # Handle model not found errors
        if "404" in error_msg or "not found" in error_msg.lower():
            print(f"⚠️ Model not found error: {EMBEDDING_MODEL}")
            raise HTTPException(
                status_code=500,
                detail=f"Embedding model '{EMBEDDING_MODEL}' not available. Check your EMBEDDING_MODEL in .env"
            )
        
        print(f"❌ Error generating embedding: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Failed to generate embedding: {e}")


# --- 5. STARTUP EVENT ---

@app.on_event("startup")
async def startup_event():
    print("🚀 FastAPI app starting up...")
    try:
        # Test ChromaDB connection
        counts = await chroma_db.get_collection_count()
        print("✅ ChromaDB connection successful.")
        print(f"📊 Database stats: {counts['pdf_chunks']} PDF chunks, {counts['users']} users, {counts['chat_messages']} chat messages")
        print(f"📁 Data stored in: {CHROMA_DATA_DIR}")
    except Exception as e:
        print(f"❌ ChromaDB initialization failed: {e}")
        print("   Please ensure ChromaDB dependencies are installed.")


# --- 6. CORE RAG LOGIC ---

async def get_rag_answer(query: str) -> Tuple[str, List[str]]:
    """Performs RAG, returning the answer and a list of source filenames."""
    try:
        print(f"🔍 Processing query: {query}")
        
        # Step 1: Generate query embedding
        print("📊 Generating query embedding...")
        query_embedding = get_embedding(query, use_cache=True)
        print(f"✅ Query embedding ready (dimension: {len(query_embedding)})")
        
        # Step 2: Perform vector search using ChromaDB
        print("🔎 Performing vector search...")
        results = await chroma_db.vector_search(query_embedding, limit=5)
        print(f"✅ Vector search completed. Found {len(results)} results")

        if not results:
            print("⚠️ No results found in vector search")
            return "Based on the provided medical documents, I could not find any specific information related to your query. Please rephrase your question or consult a healthcare professional for advice.", []

        retrieved_context = "\n\n---\n\n".join([doc['text'] for doc in results])
        sources = sorted(list(set([doc['filename'] for doc in results])))
        
        print(f"📚 Retrieved context from {len(results)} chunks. Sources: {sources}")

        # Step 3: Generate AI response
        print("🤖 Generating AI response...")
        system_prompt = (
            "You are a helpful medical assistant. Answer the user's question based only on the provided medical context. "
            "If the information is not in the context, clearly state that you cannot find the answer in the provided documents. "
            "Do not use any external knowledge. Always conclude by advising the user to consult a healthcare professional."
        )
        user_prompt = f"Medical Context:\n{retrieved_context}\n\nQuestion: {query}\n\nAnswer:"
        
        completion = await async_openai_client.chat.completions.create(
            model=OPENROUTER_MODEL_NAME,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            max_tokens=500,
            temperature=0.3,
        )
        
        answer = completion.choices[0].message.content.strip()
        print("✅ AI response generated successfully")
        return answer, sources

    except Exception as e:
        import traceback
        print(f"❌ An unexpected error occurred in RAG pipeline: {e}")
        print(f"📋 Full traceback:\n{traceback.format_exc()}")
        return "An internal error occurred while processing your request. Please try again later.", []


# --- 7. API ENDPOINTS ---

@app.get("/", include_in_schema=False)
async def root():
    return {"message": "Welcome to the AI Disease Diagnosis RAG Backend!"}

# --- User Management Endpoints ---

@app.post("/signup", status_code=status.HTTP_201_CREATED, tags=["User"])
async def signup(user: UserSignup):
    existing_user = await chroma_db.find_user_by_email(user.email)
    if existing_user:
        raise HTTPException(status_code=400, detail="User with this email already exists")
    
    hashed_password = hash_password(user.password)
    user_id = await chroma_db.create_user(user.email, hashed_password)
    return {"message": "User registered successfully", "user_id": user_id}

@app.post("/signin", tags=["User"])
async def signin(user: UserSignin):
    user_in_db = await chroma_db.find_user_by_email(user.email)
    if user_in_db and verify_password(user.password, user_in_db["hashed_password"]):
        user_id = user_in_db["user_id"]
        return {"message": "Signed in successfully", "user_id": user_id}
    
    raise HTTPException(status_code=401, detail="Invalid credentials")

# --- RAG & Chat History Endpoints ---

@app.post("/query", response_model=QueryResponse, tags=["RAG"])
async def query_backend(request: QueryRequest):
    """Processes a user query, retrieves sources, and generates an AI-powered response."""
    if not request.query or not request.user_id:
        raise HTTPException(status_code=400, detail="Query and User ID cannot be empty.")
    
    # Check user rate limit
    if not check_rate_limit_user(request.user_id):
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Maximum {MAX_QUERIES_PER_USER_PER_HOUR} queries per hour allowed. Please try again later."
        )

    answer, sources = await get_rag_answer(request.query)

    await chroma_db.insert_chat_message(
        user_id=request.user_id,
        query=request.query,
        response=answer,
        sources=sources,
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    
    return QueryResponse(response=answer, sources=sources, status="success")

@app.get("/chat_history/all/admin", response_model=List[ChatMessage], tags=["RAG"])
async def get_all_chat_history():
    """Retrieves all chat history from all users for admin dashboard."""
    try:
        # Get all chat history from the JSON file (it's a flat list of messages)
        chat_history_data = chroma_db._load_json(chroma_db.chat_history_file)
        
        # Sort by timestamp (newest first)
        chat_history_data.sort(key=lambda x: x["timestamp"], reverse=True)
        
        # Convert to ChatMessage format (limit to most recent 100)
        chat_messages = []
        for msg in chat_history_data[:100]:
            chat_messages.append(ChatMessage(
                query=msg["query"],
                response=msg["response"],
                timestamp=datetime.datetime.fromisoformat(msg["timestamp"]) if isinstance(msg["timestamp"], str) else msg["timestamp"]
            ))
        
        return chat_messages
    except FileNotFoundError:
        print("Chat history file not found, returning empty list")
        return []
    except Exception as e:
        print(f"Error fetching all chat history: {e}")
        import traceback
        traceback.print_exc()
        return []

@app.get("/chat_history/{user_id}", response_model=List[ChatMessage], tags=["RAG"])
async def get_chat_history(user_id: str):
    """Retrieves the chat history for a specific user."""
    messages = await chroma_db.get_chat_history(user_id, limit=100)
    
    # Convert to ChatMessage format
    chat_messages = []
    for msg in messages:
        chat_messages.append(ChatMessage(
            query=msg["query"],
            response=msg["response"],
            timestamp=datetime.datetime.fromisoformat(msg["timestamp"]) if isinstance(msg["timestamp"], str) else msg["timestamp"]
        ))
    
    return chat_messages

# --- Admin & Document Management Endpoints ---

@app.post("/upload_file", status_code=status.HTTP_201_CREATED, tags=["Admin"])
async def upload_file(category: str = "general", file: UploadFile = File(...)):
    """Handles PDF upload, processing, embedding, and storage, with a duplicate check."""
    if file.content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="Invalid file type. Only PDFs are allowed.")

    if await chroma_db.check_document_exists(file.filename):
        raise HTTPException(status_code=409, detail=f"Conflict: A document named '{file.filename}' already exists.")

    file_location = os.path.join(UPLOAD_FOLDER, file.filename)
    
    try:
        with open(file_location, "wb+") as file_object:
            shutil.copyfileobj(file.file, file_object)
        
        with open(file_location, "rb") as saved_file:
            pdf_stream = io.BytesIO(saved_file.read())
        
        text = extract_text_from_pdf_stream(pdf_stream)
        if not text.strip():
            raise HTTPException(status_code=400, detail="Could not extract text from the PDF.")

        chunks = split_text(text)
        print(f"📄 Processing {len(chunks)} chunks from {file.filename}")
        documents_to_insert = []
        
        for i, chunk in enumerate(chunks):
            # Don't use cache for document embeddings
            embedding = get_embedding(chunk, use_cache=False)
            doc = {
                "filename": file.filename, "category": category, "chunk_id": i,
                "text": chunk, "embedding": embedding,
                "upload_date": datetime.datetime.now(datetime.timezone.utc)
            }
            documents_to_insert.append(doc)
            
            # Small delay to avoid rate limiting during bulk upload
            if i % 5 == 0 and i > 0:
                print(f"   Processed {i}/{len(chunks)} chunks...")
                time.sleep(0.5)  # Brief pause every 5 chunks
        
        if documents_to_insert:
            await chroma_db.insert_pdf_chunks(documents_to_insert)
        
        return {
            "message": "File processed successfully!",
            "filename": file.filename,
            "total_chunks_inserted": len(documents_to_insert)
        }
    
    except Exception as e:
        if os.path.exists(file_location):
            os.remove(file_location)
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"An unexpected error occurred: {e}")

@app.get("/documents", response_model=List[Document], tags=["Admin"])
async def list_documents():
    """Lists all unique documents uploaded to the system."""
    documents = await chroma_db.list_all_documents()
    
    docs_info = []
    for doc in documents:
        filename = doc["filename"]
        file_path = os.path.join(UPLOAD_FOLDER, filename)
        size = os.path.getsize(file_path) if os.path.exists(file_path) else 0
        
        # Parse upload_date if it's a string
        upload_date = doc["upload_date"]
        if isinstance(upload_date, str):
            upload_date = datetime.datetime.fromisoformat(upload_date)
        
        docs_info.append(Document(
            filename=filename,
            size=size,
            upload_date=upload_date,
            category=doc["category"],
            chunk_count=doc["chunk_count"]
        ))
    
    return docs_info

@app.delete("/documents/{filename}", tags=["Admin"])
async def delete_document(filename: str):
    """Deletes a document's local file and all its associated chunks from ChromaDB."""
    deleted_count = await chroma_db.delete_document(filename)
    if deleted_count == 0:
        raise HTTPException(status_code=404, detail="No document entries found in the database for this filename.")

    file_path = os.path.join(UPLOAD_FOLDER, filename)
    if os.path.exists(file_path):
        os.remove(file_path)
    
    return {
        "message": f"Successfully deleted '{filename}' and its {deleted_count} associated chunks.",
        "status": "success"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        port=8000,
        reload=True
    )