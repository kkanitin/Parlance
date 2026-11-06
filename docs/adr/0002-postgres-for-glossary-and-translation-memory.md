# ADR 0002 — One Postgres (with pgvector) for glossary and translation memory

**Status:** accepted · 2026-11-06

## Context
The glossary is relational: exact lookups keyed by language pair, locale and
domain. The translation memory needs similarity search over embeddings, plus
the same keys as filters.

## Decision
Use a single PostgreSQL 16 database with the pgvector extension
(`pgvector/pgvector:pg16`). Both tables live there; schema changes go through
Alembic.

## Why
- One system to run, back up and secure. A dedicated vector DB would add an
  operational dependency for what is, at this scale, thousands of rows.
- Filters and vector search can run in one SQL query (`WHERE pair/domain …
  ORDER BY embedding <=> :q`), with no consistency issues between two stores.
- Regulated clients usually already run and audit Postgres, which makes it
  easier to deploy inside their perimeter.

## Consequences
- The embedding dimension is fixed in the schema (`vector(1024)` for BGE-M3).
  Changing embedder means a migration.
- At very large TM sizes a dedicated ANN service may win. HNSW in pgvector is
  enough until then.
