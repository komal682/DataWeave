"""
Materialized View Management

Provides helper utilities to create and refresh materialized views that
pre-aggregate Goodreads and Amazon data for faster federated queries.
"""

from typing import List, Tuple
import logging
import psycopg2

logger = logging.getLogger(__name__)


GOODREADS_VIEW = """
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_goodreads_book_details AS
SELECT
    b.book_id,
    b.title,
    lower(trim(regexp_replace(b.title, '\\s*\\(.*\\)$', ''))) AS normalized_title,
    b.average_rating,
    b.ratings_count,
    b.text_reviews_count,
    b.num_pages,
    a.author_id,
    a.author_name,
    a.avg_rating AS author_avg_rating
FROM book b
JOIN book_author ba ON b.book_id = ba.book_id
JOIN author a ON ba.author_id = a.author_id;
"""

AMAZON_VIEW = """
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_amazon_book_details AS
SELECT
    bd.title,
    lower(trim(regexp_replace(bd.title, '\\s*\\(.*\\)$', ''))) AS normalized_title,
    bd.authors,
    bd.publisher,
    bd.publisheddate,
    bd.categories,
    AVG(r.price) AS avg_price,
    AVG(r.review_score) AS avg_review_score,
    COUNT(r.id) AS review_count
FROM book_details bd
LEFT JOIN reviews r ON lower(trim(bd.title)) = lower(trim(r.title))
GROUP BY bd.title, normalized_title, bd.authors, bd.publisher, bd.publisheddate, bd.categories;
"""

FEDERATED_VIEW = """
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_federated_book_metrics AS
SELECT
    gr.book_id,
    gr.title AS goodreads_title,
    gr.author_id,
    gr.author_name,
    gr.average_rating AS goodreads_avg_rating,
    gr.ratings_count AS goodreads_ratings_count,
    gr.text_reviews_count,
    gr.num_pages,
    am.avg_price AS amazon_avg_price,
    am.avg_review_score AS amazon_avg_review_score,
    am.review_count AS amazon_review_count,
    am.publisher,
    am.publisheddate,
    am.categories,
    gr.normalized_title
FROM mv_goodreads_book_details gr
LEFT JOIN mv_amazon_book_details am
    ON gr.normalized_title = am.normalized_title;
"""

INDEX_STATEMENTS: List[Tuple[str, str]] = [
    ("idx_mv_gr_norm_title", "CREATE INDEX IF NOT EXISTS idx_mv_gr_norm_title ON mv_goodreads_book_details(normalized_title);"),
    ("idx_mv_gr_author", "CREATE INDEX IF NOT EXISTS idx_mv_gr_author ON mv_goodreads_book_details(LOWER(author_name));"),
    ("idx_mv_am_norm_title", "CREATE INDEX IF NOT EXISTS idx_mv_am_norm_title ON mv_amazon_book_details(normalized_title);"),
    ("idx_mv_am_author", "CREATE INDEX IF NOT EXISTS idx_mv_am_author ON mv_amazon_book_details(LOWER(authors));"),
    ("idx_mv_fed_norm_title", "CREATE INDEX IF NOT EXISTS idx_mv_fed_norm_title ON mv_federated_book_metrics(normalized_title);"),
    ("idx_mv_fed_author", "CREATE INDEX IF NOT EXISTS idx_mv_fed_author ON mv_federated_book_metrics(LOWER(author_name));")
]


def ensure_materialized_views(conn_url: str):
    """
    Ensure that all materialized views and supporting indexes exist.
    """
    if not conn_url:
        logger.warning("Cannot create materialized views without a database connection URL.")
        return

    conn = None
    try:
        conn = psycopg2.connect(conn_url)
        cur = conn.cursor()

        cur.execute(GOODREADS_VIEW)
        cur.execute(AMAZON_VIEW)
        cur.execute(FEDERATED_VIEW)

        for _, idx_sql in INDEX_STATEMENTS:
            cur.execute(idx_sql)

        conn.commit()
        cur.close()
        logger.info("Materialized views ensured successfully.")
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Failed to ensure materialized views: {e}")
    finally:
        if conn:
            conn.close()


def refresh_materialized_views(conn_url: str, concurrently: bool = False):
    """
    Refresh materialized views to keep aggregated data up to date.
    """
    if not conn_url:
        logger.warning("Cannot refresh materialized views without a database connection URL.")
        return

    conn = None
    try:
        conn = psycopg2.connect(conn_url)
        cur = conn.cursor()

        refresh_keyword = "CONCURRENTLY " if concurrently else ""

        cur.execute(f"REFRESH MATERIALIZED VIEW {refresh_keyword}mv_goodreads_book_details;")
        cur.execute(f"REFRESH MATERIALIZED VIEW {refresh_keyword}mv_amazon_book_details;")
        cur.execute(f"REFRESH MATERIALIZED VIEW {refresh_keyword}mv_federated_book_metrics;")

        conn.commit()
        cur.close()
        logger.info("Materialized views refreshed successfully.")
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Failed to refresh materialized views: {e}")
    finally:
        if conn:
            conn.close()

