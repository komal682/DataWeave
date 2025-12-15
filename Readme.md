# DataWeave

DataWeave is a **federated query execution system** that enables unified querying over heterogeneous structured databases, with optional LLM-based prompt augmentation. The system is designed from a **database and systems perspective**, focusing on correctness, performance, and robustness under data sparsity.

---

## 🧩 Problem Statement

**Problem**: Enable reliable, database-grounded querying across multiple heterogeneous structured data sources while handling data sparsity and entity mismatches.

---

## 💡 Solution Overview

DataWeave acts as an **intelligent federation layer** between the user and multiple structured data sources:

* Queries are decomposed into structured and unstructured components
* Structured parts are executed using SQL over FDW-backed materialized views
* An adaptive fallback mechanism resolves failures due to sparsity or mismatches
* LLM augmentation is applied *only* when required, using database-grounded evidence

This design ensures that structured answers remain **deterministic, explainable, and database-driven**.

---

## 🏗️ Architecture Overview

The following diagram shows the end-to-end flow of DataWeave, from query ingestion to federated execution and optional LLM-based augmentation:

![DataWeave Architecture](architecture_overview.png)

---

## 🧠 Key Technical Components

* **Federation Layer**: PostgreSQL Foreign Data Wrappers over Amazon and Goodreads datasets
* **Materialized Views**: Pre-joined, indexed views for efficient cross-source querying
* **Adaptive Fallback Engine**:

  * Handles data sparsity and entity mismatches
  * Learns optimal fallback order per query pattern
* **Database-Style Cache**:

  * Hash index for exact query reuse
  * B+-tree indices for entity-based lookups
* **Entity Resolution**:

  * Normalization-based joins
  * pg_trgm fuzzy matching
  * Jaccard + sequence similarity for reconciliation

---

## ▶️ How to Run

````bash
# Ensure PostgreSQL is running and FDW tables are configured
# Set required environment variables (e.g., DB credentials, Gemini API key)
python run_flask_app.py
````

---

## 🎓 Academic Context

This project was developed as part of an academic course at **IIIT-Delhi** and demonstrates practical system design concepts in:

* Database federation
* Query execution engines
* Adaptive systems
* LLM-assisted data systems

---

## 👩‍💻 Authors

* **Komal Parmar** (IIIT-Delhi)
* **Siddharth Variya** (IIIT-Delhi)
