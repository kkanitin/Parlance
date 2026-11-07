"""Building public bilingual test sets from source documents.

``manifest`` describes the documents (URL, licence, split), ``download``
fetches them into git-ignored ``data/raw/``, ``extraction`` turns a PDF into
clean lines, ``alignment`` pairs clauses across the two language versions,
``build`` writes the test set and translation memory, and ``review`` handles
the native-speaker review round trip.
"""
