          USER INPUT                              
              │
     ┌────────┴───────┐
     │                │
  URL (Firecrawl)   PDF (Reducto)
     │                │
     │                │
  Raw Text Content + Tables
  (URL: Firecrawl + up to 5 linked PDFs via Reducto)
              │
              │ Store in MongoDB
              │
   ┌──────────────────────┐
   │   Document Stored    │
   └──────────┬───────────┘
              │
              │ Background Analysis Pipeline
              │
   ┌──────────┴───────────┐
   │                      │
   │  STEP 1: Extract     │ ──── Open Router / LM Studio
   │  Requirements        │
   │                      │
   └──────────┬───────────┘
              │
   ┌──────────────────────┐
   │  STEP 2: Score       │ ──── Open Router / LM Studio
   │  12 Industries       │
   │  (Applicability +    │
   │   Burden = Impact)   │
   └──────────┬───────────┘
              │
              │ Sort by impact_score
              │ Take top 5
   ┌──────────────────────┐
   │  STEP 3: Generate    │ ──── Open Router / LM Studio
   │  Action Plans for    │      (5 LLM calls)
   │  Top 5 Industries    │      Now includes impact scores
   │  (Timeline, Budget,  │      for industry-specific budgets
   │   Checklist, etc.)   │
   └──────────┬───────────┘
              │
              │ Store results in MongoDB
   ┌───────────────────────────────────────────────┐
   │              RESULTS PAGE                     │
   │                                               │
   │  • Top 5 Industries (ranked by impact)        │
   │  • Impact Scores (Applicability × Burden)     │
   │  • Action Plans (per industry)                │
   │  • Key Tables (from PDFs)                     │
   │  • Data Sources (website + PDFs)              │
   │                                               │
   │     "Ask a Question" (RAG)                    │
   └──────────────────┬────────────────────────────┘
                      |
                      | User asks question
                      |
        ┌─────────────────────────────┐
        │  RAG PIPELINE (First Time)  │
        │                             │
        │  1. Split text into chunks  │
        │     (400 chars, 20 overlap) │
        │                             │
        │  2. Embed chunks            │ ──── Voyage AI (embeddings)
        │     (voyage-4-large)        │      
        │                             │
        │  3. Store in MongoDB        │ ──── MongoDB Atlas (vector storage)
        │     regulation_chunks       │      
        │     collection              │
        └─────────────┬───────────────┘
                      |
                      | Chunks stored (reused for future questions)
                      |
        ┌─────────────────────────────┐
        │  ANSWER QUESTION            │
        │                             │
        │  1. Embed question          │ ──── Voyage AI
        │     (input_type="query")    │      (query embedding)
        │                             │
        │  2. Vector Search           │ ──── MongoDB Atlas
        │     (find top 10 chunks)    │      (vector search)
        │                             │
        │  3. Rerank top 10           │ ──── Voyage AI
        │     (get best 5)            │      (rerank-2.5)
        │                             │
        │  4. Send to LLM with        │ ──── Open Router / LM Studio
        │     question + 5 chunks     │      (streaming answer)
        │                             │
        └─────────────┬───────────────┘
                      │
                STREAMING ANSWER + Sources (5 chunks)