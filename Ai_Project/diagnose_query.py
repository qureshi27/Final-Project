"""
Diagnose Query Endpoint Issues
Runs through each step of the query pipeline to identify failures
"""
import os
import asyncio
from dotenv import load_dotenv
from chroma_client import get_chroma_client
from openai import OpenAI, AsyncOpenAI

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
CHROMA_DATA_DIR = os.getenv("CHROMA_DATA_DIR", "./chroma_data")

print("=" * 70)
print("QUERY ENDPOINT DIAGNOSTIC")
print("=" * 70)
print()

async def diagnose():
    # Step 1: Check database
    print("Step 1: Database Check")
    print("-" * 70)
    try:
        chroma_db = get_chroma_client(persist_directory=CHROMA_DATA_DIR)
        count = chroma_db.pdf_chunks_collection.count()
        print(f"Database has {count} chunks")
        
        if count == 0:
            print("ERROR: Database is empty!")
            print("Solution: Run 'python bulk_embeddings.py'")
            return
            
        # Check dimensions
        sample = chroma_db.pdf_chunks_collection.get(limit=1, include=['embeddings'])
        if sample and sample['embeddings']:
            db_dim = len(sample['embeddings'][0])
            print(f"Database embedding dimension: {db_dim}")
            
            expected_dim = 1536 if EMBEDDING_MODEL == "text-embedding-3-small" else 3072
            if db_dim != expected_dim:
                print(f"ERROR: Dimension mismatch!")
                print(f"  Database: {db_dim}D")
                print(f"  Current model: {expected_dim}D ({EMBEDDING_MODEL})")
                print()
                print("Solutions:")
                print("  Option 1: Change .env to match database:")
                print(f"    EMBEDDING_MODEL={'text-embedding-3-large' if db_dim == 3072 else 'text-embedding-3-small'}")
                print()
                print("  Option 2: Reset database and re-embed:")
                print("    python reset_chromadb.py")
                print("    python bulk_embeddings.py")
                return
            else:
                print(f"✓ Dimensions match ({expected_dim}D)")
    except Exception as e:
        print(f"ERROR: {e}")
        return
    
    # Step 2: Test embedding generation
    print()
    print("Step 2: Generate Query Embedding")
    print("-" * 70)
    test_query = "What is abstractive text summarization?"
    print(f"Query: {test_query}")
    
    try:
        client = OpenAI(
            api_key=OPENROUTER_API_KEY,
            base_url="https://openrouter.ai/api/v1"
        )
        
        response = client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=test_query
        )
        query_emb = response.data[0].embedding
        print(f"✓ Generated {len(query_emb)}D embedding")
    except Exception as e:
        print(f"ERROR: {e}")
        print("Check your OPENROUTER_API_KEY in .env")
        return
    
    # Step 3: Test vector search
    print()
    print("Step 3: Vector Search")
    print("-" * 70)
    try:
        results = await chroma_db.vector_search(query_emb, limit=5)
        print(f"Found {len(results)} results")
        
        if len(results) == 0:
            print("ERROR: Vector search returned 0 results!")
            print()
            print("This means:")
            print("  - Embeddings were generated successfully")
            print("  - But they don't match the database embeddings")
            print()
            print("Most likely cause: Dimension mismatch")
            print("Run: python reset_chromadb.py")
            print("Then: python bulk_embeddings.py")
            return
        
        print()
        print("Top 3 results:")
        for i, r in enumerate(results[:3], 1):
            print(f"  {i}. {r['filename']}: {r['text'][:60]}...")
        
        context = "\n\n".join([r['text'] for r in results])
        sources = list(set([r['filename'] for r in results]))
        
    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
        return
    
    # Step 4: Test LLM
    print()
    print("Step 4: Generate LLM Response")
    print("-" * 70)
    try:
        async_client = AsyncOpenAI(
            api_key=OPENROUTER_API_KEY,
            base_url="https://openrouter.ai/api/v1"
        )
        
        completion = await async_client.chat.completions.create(
            model="deepseek/deepseek-chat-v3.1",
            messages=[
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {test_query}\n\nAnswer:"}
            ],
            max_tokens=200,
            temperature=0.3,
        )
        
        answer = completion.choices[0].message.content.strip()
        print(f"✓ Response: {answer[:100]}...")
        
    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
        return
    
    # All tests passed!
    print()
    print("=" * 70)
    print("✓ ALL TESTS PASSED!")
    print("=" * 70)
    print()
    print(f"Query: {test_query}")
    print(f"Sources: {sources}")
    print(f"Answer: {answer[:150]}...")
    print()
    print("Your /query endpoint should work!")
    print("If it still doesn't, check server logs for errors.")

if __name__ == "__main__":
    asyncio.run(diagnose())

