"""
ChromaDB Client Wrapper
Provides a unified interface for managing users, PDF chunks, and chat history using ChromaDB.
"""

import os
import json
import datetime
from typing import List, Dict, Any, Optional
import chromadb
from chromadb.config import Settings

class ChromaDBClient:
    """
    A unified client for managing users, PDF chunks, and chat history using ChromaDB.
    """
    
    def __init__(self, persist_directory: str = "./chroma_data"):
        """
        Initialize ChromaDB client with persistent storage.
        
        Args:
            persist_directory: Directory where ChromaDB will store data
        """
        self.persist_directory = persist_directory
        os.makedirs(persist_directory, exist_ok=True)
        
        # Initialize ChromaDB client with persistent storage
        self.client = chromadb.PersistentClient(
            path=persist_directory,
            settings=Settings(
                anonymized_telemetry=False,
                allow_reset=True
            )
        )
        
        # Create/get collections
        self.pdf_chunks_collection = self.client.get_or_create_collection(
            name="pdf_chunks",
            metadata={"hnsw:space": "cosine"}
        )
        
        # Users and chat history will be stored as JSON files since ChromaDB is optimized for embeddings
        self.users_file = os.path.join(persist_directory, "users.json")
        self.chat_history_file = os.path.join(persist_directory, "chat_history.json")
        
        # Initialize JSON files if they don't exist
        if not os.path.exists(self.users_file):
            self._save_json(self.users_file, {})
        if not os.path.exists(self.chat_history_file):
            self._save_json(self.chat_history_file, [])
    
    # --- Helper Methods ---
    
    def _save_json(self, filepath: str, data: Any):
        """Save data to JSON file."""
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, default=str)
    
    def _load_json(self, filepath: str) -> Any:
        """Load data from JSON file."""
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    
    def _generate_id(self) -> str:
        """Generate a unique ID."""
        import uuid
        return str(uuid.uuid4())
    
    # --- User Management ---
    
    async def create_user(self, email: str, hashed_password: str) -> str:
        """
        Create a new user.
        
        Args:
            email: User email
            hashed_password: Hashed password
            
        Returns:
            user_id: Unique user identifier
        """
        users = self._load_json(self.users_file)
        
        if email in users:
            raise ValueError(f"User with email '{email}' already exists")
        
        user_id = self._generate_id()
        users[email] = {
            "user_id": user_id,
            "email": email,
            "hashed_password": hashed_password,
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat()
        }
        
        self._save_json(self.users_file, users)
        return user_id
    
    async def find_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        """
        Find a user by email.
        
        Args:
            email: User email
            
        Returns:
            User data or None if not found
        """
        users = self._load_json(self.users_file)
        return users.get(email)
    
    # --- PDF Chunks Management ---
    
    async def insert_pdf_chunks(self, documents: List[Dict[str, Any]]) -> int:
        """
        Insert multiple PDF chunks into ChromaDB.
        
        Args:
            documents: List of document dictionaries containing:
                - filename: PDF filename
                - category: Document category
                - chunk_id: Chunk identifier
                - text: Chunk text
                - embedding: Vector embedding
                - upload_date: Upload timestamp
                
        Returns:
            Number of chunks inserted
        """
        if not documents:
            return 0
        
        ids = []
        embeddings = []
        metadatas = []
        documents_text = []
        
        for doc in documents:
            # Create unique ID for each chunk
            chunk_id = f"{doc['filename']}_{doc['chunk_id']}"
            ids.append(chunk_id)
            embeddings.append(doc['embedding'])
            documents_text.append(doc['text'])
            
            # Store metadata (everything except embedding and text)
            metadata = {
                "filename": doc['filename'],
                "category": doc['category'],
                "chunk_id": doc['chunk_id'],
                "upload_date": doc['upload_date'].isoformat() if isinstance(doc['upload_date'], datetime.datetime) else doc['upload_date']
            }
            metadatas.append(metadata)
        
        # Add to collection
        self.pdf_chunks_collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=documents_text,
            metadatas=metadatas
        )
        
        return len(documents)
    
    async def check_document_exists(self, filename: str) -> bool:
        """
        Check if a document with the given filename already exists.
        
        Args:
            filename: PDF filename
            
        Returns:
            True if exists, False otherwise
        """
        results = self.pdf_chunks_collection.get(
            where={"filename": filename},
            limit=1
        )
        return len(results['ids']) > 0
    
    async def vector_search(self, query_embedding: List[float], limit: int = 5) -> List[Dict[str, Any]]:
        """
        Perform vector similarity search.
        
        Args:
            query_embedding: Query vector embedding
            limit: Number of results to return
            
        Returns:
            List of similar documents with scores
        """
        results = self.pdf_chunks_collection.query(
            query_embeddings=[query_embedding],
            n_results=limit
        )
        
        # Format results to match expected output format
        documents = []
        if results['ids'] and len(results['ids'][0]) > 0:
            for i in range(len(results['ids'][0])):
                doc = {
                    "text": results['documents'][0][i],
                    "filename": results['metadatas'][0][i]['filename'],
                    "score": 1 - results['distances'][0][i]  # Convert distance to similarity score
                }
                documents.append(doc)
        
        return documents
    
    async def list_all_documents(self) -> List[Dict[str, Any]]:
        """
        List all unique documents with their metadata.
        
        Returns:
            List of document information
        """
        # Get all items
        all_items = self.pdf_chunks_collection.get()
        
        if not all_items['ids']:
            return []
        
        # Group by filename
        docs_dict = {}
        for i, metadata in enumerate(all_items['metadatas']):
            filename = metadata['filename']
            if filename not in docs_dict:
                docs_dict[filename] = {
                    "filename": filename,
                    "category": metadata['category'],
                    "upload_date": metadata['upload_date'],
                    "chunk_count": 0
                }
            docs_dict[filename]['chunk_count'] += 1
        
        # Convert to list and sort by upload date
        docs_list = list(docs_dict.values())
        docs_list.sort(key=lambda x: x['upload_date'], reverse=True)
        
        return docs_list
    
    async def delete_document(self, filename: str) -> int:
        """
        Delete all chunks associated with a filename.
        
        Args:
            filename: PDF filename
            
        Returns:
            Number of chunks deleted
        """
        # Get all chunks with this filename
        results = self.pdf_chunks_collection.get(
            where={"filename": filename}
        )
        
        if not results['ids']:
            return 0
        
        # Delete all chunks
        self.pdf_chunks_collection.delete(
            ids=results['ids']
        )
        
        return len(results['ids'])
    
    # --- Chat History Management ---
    
    async def insert_chat_message(self, user_id: str, query: str, response: str, 
                                   sources: List[str], timestamp: datetime.datetime):
        """
        Insert a chat message into history.
        
        Args:
            user_id: User identifier
            query: User query
            response: AI response
            sources: List of source documents
            timestamp: Message timestamp
        """
        chat_history = self._load_json(self.chat_history_file)
        
        message = {
            "message_id": self._generate_id(),
            "user_id": user_id,
            "query": query,
            "response": response,
            "sources": sources,
            "timestamp": timestamp.isoformat() if isinstance(timestamp, datetime.datetime) else timestamp
        }
        
        chat_history.append(message)
        self._save_json(self.chat_history_file, chat_history)
    
    async def get_chat_history(self, user_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Get chat history for a specific user.
        
        Args:
            user_id: User identifier
            limit: Maximum number of messages to return
            
        Returns:
            List of chat messages
        """
        chat_history = self._load_json(self.chat_history_file)
        
        # Filter by user_id
        user_messages = [msg for msg in chat_history if msg['user_id'] == user_id]
        
        # Sort by timestamp
        user_messages.sort(key=lambda x: x['timestamp'])
        
        # Return last 'limit' messages
        return user_messages[-limit:]
    
    # --- Admin Methods ---
    
    async def reset_database(self):
        """Reset all data (use with caution!)"""
        self.client.reset()
        self._save_json(self.users_file, {})
        self._save_json(self.chat_history_file, [])
        
        # Recreate collections
        self.pdf_chunks_collection = self.client.get_or_create_collection(
            name="pdf_chunks",
            metadata={"hnsw:space": "cosine"}
        )
    
    async def get_collection_count(self) -> Dict[str, int]:
        """Get count of items in each collection."""
        pdf_count = self.pdf_chunks_collection.count()
        users_count = len(self._load_json(self.users_file))
        chat_count = len(self._load_json(self.chat_history_file))
        
        return {
            "pdf_chunks": pdf_count,
            "users": users_count,
            "chat_messages": chat_count
        }


# Singleton instance
_chroma_client = None

def get_chroma_client(persist_directory: str = "./chroma_data") -> ChromaDBClient:
    """
    Get or create ChromaDB client singleton.
    
    Args:
        persist_directory: Directory for persistent storage
        
    Returns:
        ChromaDBClient instance
    """
    global _chroma_client
    if _chroma_client is None:
        _chroma_client = ChromaDBClient(persist_directory)
    return _chroma_client

