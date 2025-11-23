export interface QueryRequest {
  user_id: string
  query: string
}

export interface QueryResponse {
  response: string
  references: string[]
  confidence: number
}

export interface Document {
  name: string
  size: number
  uploaded_at: string
  category: string
}

export interface ChatHistoryMessage {
  message_id?: string
  query: string
  response: string
  timestamp: string
  sources?: string[]
}

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || 'http://localhost:8000'

export class APIService {
  private static async fetchWithTimeout(
    url: string, 
    options: RequestInit, 
    timeoutMs: number = 30000
  ): Promise<Response> {
    const controller = new AbortController()
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs)
    
    try {
      const response = await fetch(url, {
        ...options,
        signal: controller.signal,
      })
      clearTimeout(timeoutId)
      return response
    } catch (error) {
      clearTimeout(timeoutId)
      throw error
    }
  }

  static async sendQuery(userId: string, query: string): Promise<QueryResponse> {
    try {
      const requestBody: QueryRequest = {
        user_id: userId,
        query: query
      }

      const response = await this.fetchWithTimeout(`${API_BASE_URL}/query`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'accept': 'application/json',
        },
        body: JSON.stringify(requestBody),
      })

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }

      const data = await response.json()
      
      // Transform the response to match our expected format
      return {
        response: data.response || data.answer || 'No response received',
        references: data.references || data.sources || [],
        confidence: data.confidence || 0.8
      }
    } catch (error) {
      console.error('Error sending query:', error)
      
      // Fallback error response
      throw new Error('Failed to get response from the server. Please check if the API is running.')
    }
  }

  static async getDocuments(): Promise<Document[]> {
    try {
      const response = await this.fetchWithTimeout(`${API_BASE_URL}/documents`, {
        method: 'GET',
        headers: {
          'accept': 'application/json',
        },
      })

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }

      return await response.json()
    } catch (error) {
      console.error('Error fetching documents:', error)
      // Return empty array as fallback
      return []
    }
  }

  static async uploadDocument(file: File, category: string): Promise<{ success: boolean; message: string }> {
    try {
      const formData = new FormData()
      formData.append('file', file)

      // Send category as query parameter and file as form data (matching backend expectations)
      const response = await this.fetchWithTimeout(`${API_BASE_URL}/upload_file?category=${encodeURIComponent(category)}`, {
        method: 'POST',
        headers: {
          'accept': 'application/json',
        },
        body: formData,
      })

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ detail: 'Upload failed' }))
        throw new Error(errorData.detail || `HTTP error! status: ${response.status}`)
      }

      const data = await response.json()
      return { success: true, message: data.message || 'Document uploaded successfully!' }
    } catch (error: any) {
      console.error('Error uploading document:', error)
      return { success: false, message: error.message || 'Failed to upload document. Please try again.' }
    }
  }

  static async deleteDocument(documentName: string): Promise<{ success: boolean; message: string }> {
    try {
      const response = await this.fetchWithTimeout(`${API_BASE_URL}/documents/${encodeURIComponent(documentName)}`, {
        method: 'DELETE',
        headers: {
          'accept': 'application/json',
        },
      })

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }

      const data = await response.json()
      return { success: true, message: data.message || 'Document deleted successfully!' }
    } catch (error) {
      console.error('Error deleting document:', error)
      return { success: false, message: 'Failed to delete document. Please try again.' }
    }
  }

  static async getChatHistory(userId: string): Promise<ChatHistoryMessage[]> {
    try {
      const response = await this.fetchWithTimeout(`${API_BASE_URL}/chat_history/${userId}`, {
        method: 'GET',
        headers: {
          'accept': 'application/json',
        },
      })

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }

      const data = await response.json()
      return data
    } catch (error) {
      console.error('Error fetching chat history:', error)
      return []
    }
  }

  static async getAllChatHistory(): Promise<ChatHistoryMessage[]> {
    try {
      // Get all users' chat history for admin dashboard
      const response = await this.fetchWithTimeout(`${API_BASE_URL}/chat_history/all/admin`, {
        method: 'GET',
        headers: {
          'accept': 'application/json',
        },
      })

      if (!response.ok) {
        console.log('No chat history found')
        return []
      }

      const data = await response.json()
      return data
    } catch (error) {
      console.error('Error fetching all chat history:', error)
      return []
    }
  }

  static async getAllUsers(): Promise<any[]> {
    try {
      const response = await this.fetchWithTimeout(`${API_BASE_URL}/users`, {
        method: 'GET',
        headers: {
          'accept': 'application/json',
        },
      })

      if (!response.ok) {
        console.log('No users found')
        return []
      }

      const data = await response.json()
      return data
    } catch (error) {
      console.error('Error fetching users:', error)
      return []
    }
  }

  static async deleteUser(userId: string): Promise<{ success: boolean; message: string }> {
    try {
      const response = await this.fetchWithTimeout(`${API_BASE_URL}/users/${encodeURIComponent(userId)}`, {
        method: 'DELETE',
        headers: {
          'accept': 'application/json',
        },
      })

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }

      const data = await response.json()
      return { success: true, message: data.message || 'User deleted successfully!' }
    } catch (error) {
      console.error('Error deleting user:', error)
      return { success: false, message: 'Failed to delete user. Please try again.' }
    }
  }

  static async deleteQuery(queryId: string): Promise<{ success: boolean; message: string }> {
    try {
      const response = await this.fetchWithTimeout(`${API_BASE_URL}/chat_history/${encodeURIComponent(queryId)}`, {
        method: 'DELETE',
        headers: {
          'accept': 'application/json',
        },
      })

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }

      const data = await response.json()
      return { success: true, message: data.message || 'Query deleted successfully!' }
    } catch (error) {
      console.error('Error deleting query:', error)
      return { success: false, message: 'Failed to delete query. Please try again.' }
    }
  }
}
