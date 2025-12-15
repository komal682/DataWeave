"""
Configuration and Schema Setup

This module contains:
- Environment variable loading
- Gemini API configuration
- Database schema definitions
- JSON schema for query decomposition
- Custom JSON encoder for Decimal types
"""

import os
import json
from decimal import Decimal
from dotenv import load_dotenv
import streamlit as st
import google.generativeai as genai

# Load API Key and DB URL from .env file
load_dotenv()
API_KEY = os.getenv("GEMINI_API_KEY")
FDW_DB_URL = os.getenv("FDW_DB_URL")  # This is the new FDW endpoint URL
MODEL_NAME = "gemini-2.5-flash"

# Configure Gemini Client
try:
    if API_KEY:
        genai.configure(api_key=API_KEY)
    else:
        pass
except Exception as e:
    # Only show error if streamlit is available
    try:
        st.error(f"Error configuring Gemini: {e}")
    except:
        pass

# Schema reflecting the local Amazon tables and the foreign Goodreads tables (via FDW)
FEDERATED_SCHEMA = """
-- LOCAL AMAZON TABLES (from 'amazon_dataset')
1. book_details (
    title character varying(500) PRIMARY KEY,
    description text,
    authors text,
    image text,
    previewlink text,
    publisher character varying(255),
    publisheddate text,
    infolink text,
    categories character varying(255),
    ratingscount numeric(10,2)
)
2. reviews (
    id character varying(100) NOT NULL,
    title character varying(500) FOREIGN KEY REFERENCES book_details(title),
    price numeric(10,2),
    user_id character varying(100) NOT NULL,
    profilename character varying(255),
    review_helpfulness character varying(10),
    review_score numeric(3,2) NOT NULL,
    review_time bigint,
    review_summary text,
    review_text text,
    PRIMARY KEY (id, user_id)
)

-- FOREIGN GOODREADS TABLES (from 'goodreads_db')
3. book (
    book_id integer PRIMARY KEY,
    title character varying(512) NOT NULL,
    average_rating numeric(4,2),
    ratings_count integer,
    text_reviews_count integer,
    isbn character varying(10) UNIQUE,
    num_pages integer
)
4. author (
    author_id integer PRIMARY KEY,
    author_name character varying(255) NOT NULL,
    gender character varying(50),
    birthplace character varying(255),
    page_url character varying(512),
    avg_rating numeric(4,2),
    rating_count integer,
    review_count integer
)
5. book_author (
    book_id integer NOT NULL FOREIGN KEY REFERENCES book(book_id),
    author_id integer NOT NULL FOREIGN KEY REFERENCES author(author_id),
    PRIMARY KEY (book_id, author_id)
)
6. genre (
    genre_id integer PRIMARY KEY,
    genre_name character varying(100) NOT NULL UNIQUE
)
7. book_genre (
    book_id integer NOT NULL FOREIGN KEY REFERENCES book(book_id),
    genre_id integer NOT NULL FOREIGN KEY REFERENCES genre(genre_id),
    PRIMARY KEY (book_id, genre_id)
)
8. publisher (
    publisher_id integer PRIMARY KEY,
    publisher_name character varying(255) NOT NULL UNIQUE
)
9. publication (
    publication_id integer PRIMARY KEY,
    book_id integer FOREIGN KEY REFERENCES book(book_id),
    publisher_id integer FOREIGN KEY REFERENCES publisher(publisher_id),
    publication_date date,
    language_code character varying(10)
)
"""

# Mandatory JSON output schema for the decomposition result
# TASK 3 INNOVATION: Enhanced schema with entity resolution hints
DECOMPOSITION_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "classification": {"type": "string", "enum": ["PURELY_STRUCTURED", "PURELY_UNSTRUCTURED", "FEDERATED"]},
        "sql_query": {"type": "string", "description": "The generated SQL query, or null if PURELY_UNSTRUCTURED.", "nullable": True},
        "llm_query": {"type": "string", "description": "The remaining natural language query for the LLM, or null if PURELY_STRUCTURED.", "nullable": True},
        "key_entity": {"type": "string", "description": "The primary entity (e.g., 'J.K. Rowling', 'The Shining', 'Penguin Books') used to target the SQL query. Extract the main entity the query is about.", "nullable": True},
        "entity_type": {"type": "string", "enum": ["AUTHOR", "BOOK", "GENRE", "PUBLISHER", "NONE"], "description": "The type of the primary entity. Use NONE if no specific entity is identified.", "nullable": True},
        "data_interest": {"type": "array", "items": {"type": "string"}, "description": "List of data points of interest from the query (e.g., ['rating', 'price', 'birthplace', 'publication_date']). What specific data fields is the user asking about?", "nullable": True}
    },
    "required": ["classification", "sql_query", "llm_query"]
}


# Custom JSON encoder to handle Decimal objects from PostgreSQL
class DecimalEncoder(json.JSONEncoder):
    """Custom JSON encoder to handle Decimal objects (from PostgreSQL numeric types)."""
    
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)  # Convert Decimal to float
        return json.JSONEncoder.default(self, obj)

