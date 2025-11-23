import os
import io
import time
from typing import List
from openai import OpenAI
from chroma_client import get_chroma_client
from PyPDF2 import PdfReader
from dotenv import load_dotenv
from tqdm import tqdm
import datetime

# --- 1. SETUP ---
print("🚀 Starting bulk embedding process...")
load_dotenv()

# Configuration
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-large")
CHROMA_DATA_DIR = os.getenv("CHROMA_DATA_DIR", "./chroma_data")
UPLOAD_FOLDER = "MedlinePlus_PDFs"

if not OPENROUTER_API_KEY:
    raise ValueError("OPENROUTER_API_KEY must be set in .env file.")

# Initialize OpenRouter client
openai_client = OpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url="https://openrouter.ai/api/v1"
)

# Database Connection - ChromaDB
chroma_db = get_chroma_client(persist_directory=CHROMA_DATA_DIR)

print(f"✅ Using OpenRouter for embeddings (model: {EMBEDDING_MODEL})")
print("✅ Connected to ChromaDB.")

# --- 2. HELPER FUNCTIONS ---

def extract_text_from_pdf_path(pdf_path: str) -> str:
    """Extracts text from a PDF file given its path."""
    try:
        reader = PdfReader(pdf_path)
        text = ""
        for page in reader.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
        return text
    except Exception as e:
        print(f"❌ Error reading PDF {pdf_path}: {e}")
        return ""

def split_text(text: str, chunk_size: int = 500, chunk_overlap: int = 50) -> List[str]:
    """Splits text into overlapping chunks."""
    words = text.split()
    if not words:
        return []
    chunks = []
    for i in range(0, len(words), chunk_size - chunk_overlap):
        chunk = " ".join(words[i:i + chunk_size])
        chunks.append(chunk)
    return chunks

def get_embedding(text: str) -> List[float]:
    """Generates an embedding for a text chunk using OpenRouter with retry logic."""
    max_retries = 3
    retry_delay = 5  # seconds
    
    for attempt in range(max_retries):
        try:
            response = openai_client.embeddings.create(
                model=EMBEDDING_MODEL,
                input=text
            )
            return response.data[0].embedding
                
        except Exception as e:
            error_msg = str(e)
            
            # Handle quota/rate limit errors
            if "429" in error_msg or "quota" in error_msg.lower() or "rate limit" in error_msg.lower():
                if attempt < max_retries - 1:
                    wait_time = retry_delay * (attempt + 1)
                    print(f"⚠️ Rate limit hit. Waiting {wait_time} seconds before retry...")
                    time.sleep(wait_time)
                    continue
                else:
                    print(f"❌ OpenRouter API quota exceeded after {max_retries} attempts.")
                    return []
            
            # Handle other errors
            print(f"❌ Error generating embedding: {e}")
            if attempt < max_retries - 1:
                time.sleep(retry_delay)
                continue
            return []
    
    return []

# --- 3. MAIN PROCESSING LOGIC ---

async def process_folder(folder_path: str):
    """Processes all PDF files in a given folder."""
    pdf_files = [f for f in os.listdir(folder_path) if f.endswith(".pdf")]
    if not pdf_files:
        print(f"No PDF files found in '{folder_path}'.")
        return

    print(f"Found {len(pdf_files)} PDF files to process.")

    for filename in tqdm(pdf_files, desc="Processing PDFs"):
        # Check for duplicates in ChromaDB
        if await chroma_db.check_document_exists(filename):
            print(f"⏭️ Skipping '{filename}', already in database.")
            continue

        print(f"\n📄 Processing new file: {filename}")
        file_path = os.path.join(folder_path, filename)
        
        text = extract_text_from_pdf_path(file_path)
        if not text:
            continue

        chunks = split_text(text)
        print(f"   Splitting into {len(chunks)} chunks.")
        
        documents_to_insert = []
        for i, chunk in enumerate(tqdm(chunks, desc=f"   Embedding '{filename}'", leave=False)):
            embedding = get_embedding(chunk)
            if not embedding:
                print(f"   ⚠️ Could not generate embedding for chunk {i} of '{filename}'. Skipping.")
                continue
            
            doc = {
                "filename": filename,
                "category": "bulk_upload",
                "chunk_id": i,
                "text": chunk,
                "embedding": embedding,
                "upload_date": datetime.datetime.now(datetime.timezone.utc)
            }
            documents_to_insert.append(doc)
            
            # Add delay every 5 chunks to avoid rate limiting
            if (i + 1) % 5 == 0:
                time.sleep(1)  # 1 second pause every 5 embeddings
        
        if documents_to_insert:
            await chroma_db.insert_pdf_chunks(documents_to_insert)
            print(f"✅ Successfully inserted {len(documents_to_insert)} chunks for '{filename}'.")

if __name__ == "__main__":
    import asyncio
    
    if not os.path.exists(UPLOAD_FOLDER):
        print(f"❌ Error: Folder '{UPLOAD_FOLDER}' not found.")
    else:
        asyncio.run(process_folder(UPLOAD_FOLDER))
    print("\n🎉 Bulk processing complete.")