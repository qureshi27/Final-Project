"""
Reset ChromaDB Collection

This script deletes the existing pdf_chunks collection and recreates it.
Use this when switching embedding models with different dimensions.

WARNING: This will delete all your embedded documents!
"""

import os
from dotenv import load_dotenv
from chroma_client import get_chroma_client
import shutil

load_dotenv()

CHROMA_DATA_DIR = os.getenv("CHROMA_DATA_DIR", "./chroma_data")

print("╔══════════════════════════════════════════════════════════════╗")
print("║              RESET ChromaDB Collection                        ║")
print("╚══════════════════════════════════════════════════════════════╝")
print()
print("⚠️  WARNING: This will DELETE all embedded documents!")
print()

confirm = input("Are you sure you want to continue? (yes/no): ").strip().lower()
if confirm not in ['yes', 'y']:
    print("❌ Operation cancelled.")
    exit(0)

print()
print("🔄 Resetting ChromaDB...")

try:
    # Get client and reset
    chroma_db = get_chroma_client(persist_directory=CHROMA_DATA_DIR)
    
    # Get current count before reset
    count = chroma_db.pdf_chunks_collection.count()
    print(f"📊 Found {count} chunks in database")
    
    # Reset the database
    print("🗑️  Deleting collection...")
    chroma_db.client.delete_collection("pdf_chunks")
    
    # Recreate collection
    print("✅ Creating new collection...")
    chroma_db.pdf_chunks_collection = chroma_db.client.get_or_create_collection(
        name="pdf_chunks",
        metadata={"hnsw:space": "cosine"}
    )
    
    # Clear cache
    cache_file = os.path.join(CHROMA_DATA_DIR, "embedding_cache.json")
    if os.path.exists(cache_file):
        os.remove(cache_file)
        print("✅ Cleared embedding cache")
    
    print()
    print("╔══════════════════════════════════════════════════════════════╗")
    print("║                   RESET COMPLETE!                             ║")
    print("╚══════════════════════════════════════════════════════════════╝")
    print()
    print("✅ ChromaDB collection reset successfully")
    print("✅ Database is now empty and ready for new embeddings")
    print()
    print("📋 Next Steps:")
    print("   1. Make sure EMBEDDING_MODEL in .env is set correctly")
    print("   2. Run: python bulk_embeddings.py")
    print("   3. Or use the /upload_file API endpoint")
    print()
    
except Exception as e:
    print(f"\n❌ Error during reset: {e}")
    import traceback
    traceback.print_exc()

# if __name__ == "__main__":
#     import uvicorn
#     uvicorn.run(
#         "main:app",
#         host="127.0.0.1",
#         port=8000,
#         reload=True
#     )