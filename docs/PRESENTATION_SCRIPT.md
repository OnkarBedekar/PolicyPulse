## The big picture

You give the app a regulation (URL or PDF). The app gets the text, pulls out the rules, scores 12 industries, finds the top 5 most impacted, and builds action plans for those 5. You can also ask questions in plain English and get answers from the regulation.

## 1. When you paste a URL

**What happens:**  
We first check if we already have a finished analysis for that exact URL. If yes, we send you straight to those results. No new scraping, no new analysis.

If not, we scrape the page with **Firecrawl**. Firecrawl gives us the page as clean text (markdown) and a list of links. We don’t stop there: we follow up to **10 more links** on the same website (sublinks) and scrape those too. If any of those links point to PDFs (URL ends in .pdf or has /pdf in the path), we take up to **5 of those PDFs** and send them to **Reducto** to be parsed. So one URL can become: main page + up to 10 subpages + up to 5 PDFs. All of that is combined into one big text and stored as one document.

**Why it matters:**  
You get more than just the first page. Annexes, guidance PDFs, and related pages on the same site are pulled in automatically.

---

## 2. When you upload a PDF

**What happens:**  
The file is sent to **Reducto**. Reducto reads the PDF—text, tables, layout, and even scanned pages (OCR). It returns “chunks” of content. We join the text from all chunks into one document. We also pull out any **tables** separately; those show up on the results page under “Key tables from this regulation.” If the PDF is very large (around 6MB+), Reducto may give us a URL to fetch chunks from instead of sending everything in one response; we handle that too.

**Why it matters:**  
You get full text plus tables in a usable form. Tables are shown in a dedicated section so they’re easy to read.

---

## 3. Where everything is stored

**What happens:**  
All of the above—the combined text, the tables, the document title, whether it came from URL or PDF—is saved in **MongoDB Atlas** in the `documents` collection. Each document gets a unique ID. That ID is what the results page and “Ask a question” use to know which regulation you’re talking about.

**Why it matters:**  
One place holds the raw input. Later steps (analysis, RAG) all read from this.

---

## 4. The analysis pipeline (runs in the background)

After the document is stored, a **background job** runs. It does three things in order.

**Step 1 – Extract requirements**  
We send the full document text to an **LLM** (via Open Router or LM Studio). We ask it to pull out: requirements, deadlines, penalties, who must comply, what actions are needed. The LLM answers in **JSON** (structured data). We save that in MongoDB in `extracted_requirements`. This is **one LLM call**.

**Step 2 – Score 12 industries**  
We have a fixed list of 12 industries (e.g. Financial Services, Healthcare, Retail). For each industry we send a summary of the requirements plus the industry name to the LLM and ask: how much does this regulation **apply** to this industry (0–100), and how **heavy** is the compliance work (0–100). We then compute **impact** = applicability × burden ÷ 100. We do this **12 times** (once per industry) and save the scores in MongoDB in `industry_impact_scores`.

**Step 3 – Action plans for the top 5**  
We sort the 12 industries by impact and take the **top 5**. For each of those 5 we call the LLM again and ask for an **action plan**: short summary, who does what (by role), timeline (e.g. 0–30 days, 30–90 days), **budget** (we now pass the industry’s impact score so the budget can scale—high impact → higher budget range), and a checklist. We save each plan in MongoDB in `industry_action_plans`. That’s **5 more LLM calls**.

When all three steps are done, we mark the document as “complete.” The results page then shows: top 5 industries, their impact scores, and the action plans (with “View report” for each industry).

**Why it matters:**  
You don’t have to read the whole regulation. The app tells you which industries are most affected and what each should do, with concrete steps and budgets.

---

## 6. Ask a question (RAG) – what’s actually happening

When you type a question and click Ask, we don’t send the whole regulation to the LLM. We use **RAG**: we **retrieve** a few relevant pieces, then **augment** the LLM’s answer with those pieces. Here’s the exact flow.

**6.1 Chunks and embeddings (first time only for this document)**  
The regulation text is split into small **chunks** (about 400 characters each, with a bit of overlap). Each chunk is sent to **Voyage AI**, which returns an **embedding**—a list of 1024 numbers that represent the meaning of that chunk. Similar meaning → similar numbers. We store each chunk and its embedding in MongoDB in the `regulation_chunks` collection. We only do this once per document; if you ask another question later, we reuse the same stored chunks and embeddings.

**6.2 Embed your question**  
Your question is also sent to Voyage AI. It returns an embedding for the question (using “query” mode, which is tuned for search).

**6.3 Vector search**  
We ask **MongoDB** to find chunks whose embeddings are **closest** to the question’s embedding. “Closest” is measured by **cosine similarity** (a standard way to compare vectors). MongoDB returns the **top 10** chunks. This is **vector search**—search by meaning, not by keywords.

**6.4 Rerank**  
We don’t send all 10 chunks to the LLM. We send the question and those 10 chunks to **Voyage’s reranker** (rerank-2.5). The reranker reorders them by “how well does this chunk answer the question?” We then take the **top 5** from that reordering. So the 5 chunks we use are better than just the top 5 from vector search alone.

**6.5 Answer with the LLM**  
We send your question plus those **5 chunks** (as context) to the LLM (Open Router or LM Studio). The LLM is told to answer only using that context. The answer is **streamed**—it appears word by word as it’s generated. Under the answer we show the **sources** (the 5 chunks we used). Because the LLM is limited to those chunks, it doesn’t invent things that aren’t in the regulation (no hallucination).

**Summary of RAG:**  
Embeddings → store chunks once → embed question → vector search (top 10) → rerank (best 5) → LLM with those 5 chunks → streaming answer + sources.

---

## 7. Compare (two regulations)

From the nav you can open **Compare**. You pick two regulations from a dropdown (they’re the ones you’ve already analyzed). The page loads both and shows their **top 5 industries** side by side. You can also type a question and click “Ask both”—then we run the same RAG flow (embed question, vector search, rerank, LLM) **separately** for each of the two documents and show the two answers side by side. So you can see how each regulation answers the same question.

---

## 8. Duplicate URL and stored embeddings

If you submit the **same URL** again, we look up whether we already have a **completed** analysis for that URL. If we do, we don’t scrape or analyze again; we just redirect you to that existing result. So you’re not stuck waiting and we don’t waste API calls.

Embeddings are stored in MongoDB per document. So for “Ask a question,” we create chunks and embeddings **once** per document. Every later question on that document reuses them. We only embed the new question each time.

---

## 9. Who does what (sponsors in one place)

- **Firecrawl** – Gets the page when you paste a URL (main page + up to 10 sublinks). Gives us clean text and links.  
- **Reducto** – Reads PDFs (uploaded file or linked from a URL). Gives us text + tables. Tables appear under “Key tables.”  
- **Open Router / LM Studio** – All LLM calls: extract requirements, score 12 industries, generate 5 action plans, and the final RAG answer. Same API for all.  
- **MongoDB Atlas** – Stores documents, requirements, scores, action plans, and regulation chunks (with embeddings). Also runs **vector search** for RAG.  
- **Voyage AI** – **Embeddings** for regulation chunks and for your question; and **rerank** (top 10 → best 5) before we send context to the LLM.
