import os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from openai import OpenAI
from dotenv import load_dotenv
import sqlite3
import datetime
import uuid

# --- DATABASE SETUP ---
def init_db():
    """Creates the audit log table if it doesn't exist."""
    conn = sqlite3.connect("audit_logs.db")
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            session_id TEXT,
            user_role TEXT,
            message TEXT,
            router_decision TEXT,
            status TEXT
        )
    """)
    conn.commit()
    conn.close()

def log_event(session_id, user_role, message, router_decision, status):
    """Writes a single event to the database."""
    conn = sqlite3.connect("audit_logs.db")
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO logs (timestamp, session_id, user_role, message, router_decision, status)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        datetime.datetime.now().isoformat(),
        session_id,
        user_role,
        message,
        router_decision,
        status
    ))
    conn.commit()
    conn.close()
    print(f" [AUDIT] Logged event for session {session_id}")




# Run this once when the server starts
init_db()
# 1. Setup
load_dotenv() # Load API key from .env file
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
app = FastAPI()

# Input model (defines what the user must send)
class UserRequest(BaseModel):
    message: str
    user_role: str = "guest" # Default to guest

# --- THE AGENTS (Mocked for now) ---
def doc_reader_agent(query):
    return f" [DocReader] I am scanning the documents for: '{query}'"

def data_agent(query):
    return f" [DataAgent] I am querying the SQL database for: '{query}'"

def response_agent(query):
    return f" [ResponseAgent] Hello! I am just a friendly chat bot. You said: '{query}'"

# --- THE ROUTER (The Brain) ---
def determine_agent(message: str):
    """
    Asks the LLM to classify the intent.
    """
    print(f"Analyzing intent for: {message}")
    
    system_prompt = """
    You are an AI Router. Route the user request to one of these tools:
    1. DocReaderAgent - for questions about files, PDFs, or specific documents.
    2. DataAgent - for questions about numbers, statistics, table data, or revenue.
    3. ResponseAgent - for casual conversation, greetings, or unclear requests.
    
    Return ONLY the exact name of the agent. No extra text.
    """
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini", # Fast & cheap
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message}
            ],
            temperature=0
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"Router Error: {e}")
        return "ResponseAgent" # Fallback

# --- THE GATEWAY API ---
@app.post("/chat")
async def chat_endpoint(request: UserRequest):
    # Generate a unique ID for this specific request
    session_id = str(uuid.uuid4())[:8] 

    # 1. ROUTE
    chosen_agent = determine_agent(request.message)
    print(f" --> Router selected: {chosen_agent}")

    # 2. SECURITY CHECK
    if chosen_agent == "DataAgent" and request.user_role != "admin":
        # LOG THE CRIME!
        log_event(session_id, request.user_role, request.message, chosen_agent, "BLOCKED_AUTH_FAIL")
        
        print(f" [ALERT] Unauthorized access attempt by {request.user_role}")
        raise HTTPException(status_code=403, detail="Access Denied: You need 'admin' role.")

    # 3. EXECUTE
    if chosen_agent == "DocReaderAgent":
        result = doc_reader_agent(request.message)
    elif chosen_agent == "DataAgent":
        result = data_agent(request.message)
    elif chosen_agent == "MathAgent":
        result = math_agent(request.message)
    else:
        result = response_agent(request.message)

    # LOG THE SUCCESS
    log_event(session_id, request.user_role, request.message, chosen_agent, "SUCCESS")

    return {
        "session_id": session_id, # Return ID so user can reference it
        "router_decision": chosen_agent,
        "final_response": result
    }

@app.get("/audit-logs")
def view_logs():
    """Admin endpoint to view all audit trails."""
    conn = sqlite3.connect("audit_logs.db")
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM logs ORDER BY timestamp DESC LIMIT 10")
    columns = [description[0] for description in cursor.description] # Get column names
    rows = cursor.fetchall()
    conn.close()
    
    # Format as JSON
    results = []
    for row in rows:
        results.append(dict(zip(columns, row)))
    return results