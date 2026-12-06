"""
Lawi Travel - PostgreSQL Database Query Helpers (lawi_agents/db_helpers.py)

Production SQL query helper functions replacing Excel/mock lookups with fast, 
parameterized PostgreSQL queries on Railway. Supports connection pooling, 
SQL injection defense, and graceful fallback to local memory stores.
"""

import os
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime
import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool
from sqlalchemy import create_engine, text

logger = logging.getLogger("lawi_backend.db")

# ------------------------------------------------------------------------------
# 1. Environment Configuration & Connection Pool
# ------------------------------------------------------------------------------
DATABASE_URL = os.getenv("DATABASE_URL")
_connection_pool: Optional[ThreadedConnectionPool] = None

def fix_db_url(url: str) -> str:
    """Converts Railway's legacy postgres:// scheme to postgresql://."""
    if url and url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql://", 1)
    return url

def get_pool() -> Optional[ThreadedConnectionPool]:
    """Initializes or returns thread-safe connection pool for PostgreSQL."""
    global _connection_pool
    if not DATABASE_URL:
        return None
    if _connection_pool is None or _connection_pool.closed:
        try:
            url = fix_db_url(DATABASE_URL)
            _connection_pool = ThreadedConnectionPool(minconn=1, maxconn=20, dsn=url)
            logger.info("Successfully initialized PostgreSQL connection pool.")
        except Exception as e:
            logger.error(f"Failed to initialize PostgreSQL connection pool: {str(e)}")
            return None
    return _connection_pool

def execute_query(query: str, params: tuple = (), fetchone: bool = False, fetchall: bool = True) -> Any:
    """Executes parameterized SQL query with automatic pool connection checkout & release."""
    pool = get_pool()
    if not pool:
        logger.warning("PostgreSQL DATABASE_URL not set. Query skipped.")
        return None if fetchone else []

    conn = None
    try:
        conn = pool.getconn()
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            if fetchone:
                res = cur.fetchone()
                return dict(res) if res else None
            elif fetchall:
                res = cur.fetchall()
                return [dict(r) for r in res] if res else []
            conn.commit()
            return True
    except Exception as e:
        logger.error(f"Database query execution error: {str(e)} | Query: {query}")
        if conn:
            conn.rollback()
        return None if fetchone else []
    finally:
        if conn and pool:
            pool.putconn(conn)

def execute_write(query: str, params: tuple = ()) -> bool:
    """Executes write/insert/update query and commits transaction."""
    pool = get_pool()
    if not pool:
        return False
    conn = None
    try:
        conn = pool.getconn()
        with conn.cursor() as cur:
            cur.execute(query, params)
            conn.commit()
            return True
    except Exception as e:
        logger.error(f"Database write execution error: {str(e)} | Query: {query}")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn and pool:
            pool.putconn(conn)

# ------------------------------------------------------------------------------
# 2. Knowledge Base SQL Lookup Helpers
# ------------------------------------------------------------------------------

def db_get_destinations(country: Optional[str] = None, search_query: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    """Fetches verified destination profiles from PostgreSQL `destinations` table."""
    sql = "SELECT id, country, name, type, best_months, avoid_months, getting_there, typical_trip_length, highlights, notes, source_url, last_verified FROM destinations WHERE 1=1"
    params = []

    if country:
        sql += " AND LOWER(country) = LOWER(%s)"
        params.append(country.strip())
    if search_query:
        sql += " AND (LOWER(name) LIKE LOWER(%s) OR LOWER(highlights) LIKE LOWER(%s) OR LOWER(notes) LIKE LOWER(%s))"
        pattern = f"%{search_query.strip()}%"
        params.extend([pattern, pattern, pattern])

    sql += " ORDER BY country, name LIMIT %s"
    params.append(limit)
    return execute_query(sql, tuple(params), fetchall=True) or []

def db_search_hotels(
    country: Optional[str] = None, 
    area: Optional[str] = None, 
    budget_tier: Optional[str] = None, 
    max_price: Optional[float] = None,
    partner_only: bool = False,
    limit: int = 20
) -> List[Dict[str, Any]]:
    """Queries `hotels_and_lodges` by location, price cap, and budget tier."""
    sql = "SELECT id, name, country, area, type, budget_tier, style, price_from_usd_pp, price_basis, best_for, partner, commission_note, booking_link, contact, source_url, last_verified FROM hotels_and_lodges WHERE 1=1"
    params = []

    if country:
        sql += " AND LOWER(country) = LOWER(%s)"
        params.append(country.strip())
    if area:
        sql += " AND LOWER(area) LIKE LOWER(%s)"
        params.append(f"%{area.strip()}%")
    if budget_tier:
        sql += " AND LOWER(budget_tier) = LOWER(%s)"
        params.append(budget_tier.strip())
    if max_price is not None:
        sql += " AND price_from_usd_pp <= %s"
        params.append(max_price)
    if partner_only:
        sql += " AND LOWER(partner) = 'y'"

    sql += " ORDER BY price_from_usd_pp ASC LIMIT %s"
    params.append(limit)
    return execute_query(sql, tuple(params), fetchall=True) or []

def db_search_experiences(
    country: Optional[str] = None, 
    area: Optional[str] = None, 
    category: Optional[str] = None,
    max_price: Optional[float] = None,
    limit: int = 20
) -> List[Dict[str, Any]]:
    """Queries `experiences` table for safari activities, tours, and excursions."""
    sql = "SELECT id, name, country, area, category, duration, difficulty, price_from_usd_pp, operator, operator_license_verified, best_season, includes, excludes, booking_link, source_url, last_verified FROM experiences WHERE 1=1"
    params = []

    if country:
        sql += " AND LOWER(country) = LOWER(%s)"
        params.append(country.strip())
    if area:
        sql += " AND LOWER(area) LIKE LOWER(%s)"
        params.append(f"%{area.strip()}%")
    if category:
        sql += " AND LOWER(category) LIKE LOWER(%s)"
        params.append(f"%{category.strip()}%")
    if max_price is not None:
        sql += " AND price_from_usd_pp <= %s"
        params.append(max_price)

    sql += " ORDER BY price_from_usd_pp ASC LIMIT %s"
    params.append(limit)
    return execute_query(sql, tuple(params), fetchall=True) or []

def db_get_visa_info(country: Optional[str] = None, topic: Optional[str] = None) -> List[Dict[str, Any]]:
    """Queries `visa_and_entry` table for visa rules and eTA government links."""
    sql = "SELECT country, topic, official_url, applies_to, notes, last_verified FROM visa_and_entry WHERE 1=1"
    params = []

    if country:
        sql += " AND LOWER(country) = LOWER(%s)"
        params.append(country.strip())
    if topic:
        sql += " AND LOWER(topic) LIKE LOWER(%s)"
        params.append(f"%{topic.strip()}%")

    sql += " ORDER BY country, topic"
    return execute_query(sql, tuple(params), fetchall=True) or []

def db_get_seasonal_tips(country: Optional[str] = None, month: Optional[str] = None) -> List[Dict[str, Any]]:
    """Queries `seasonal_tips` table for Great Migration and climate timing."""
    sql = "SELECT country, month, weather, wildlife_highlight, crowd_level, price_level, insider_tips FROM seasonal_tips WHERE 1=1"
    params = []

    if country:
        sql += " AND LOWER(country) = LOWER(%s)"
        params.append(country.strip())
    if month:
        sql += " AND LOWER(month) LIKE LOWER(%s)"
        params.append(f"%{month.strip()}%")

    return execute_query(sql, tuple(params), fetchall=True) or []

def db_search_faq(query: Optional[str] = None, category: Optional[str] = None, limit: int = 10) -> List[Dict[str, Any]]:
    """Queries `faq` table for approved customer service responses."""
    sql = "SELECT question, approved_answer, category, source_url, last_verified FROM faq WHERE 1=1"
    params = []

    if category:
        sql += " AND LOWER(category) = LOWER(%s)"
        params.append(category.strip())
    if query:
        sql += " AND (LOWER(question) LIKE LOWER(%s) OR LOWER(approved_answer) LIKE LOWER(%s))"
        pattern = f"%{query.strip()}%"
        params.extend([pattern, pattern])

    sql += " LIMIT %s"
    params.append(limit)
    return execute_query(sql, tuple(params), fetchall=True) or []

def db_get_airport_transfers(country: Optional[str] = None, airport_code: Optional[str] = None) -> List[Dict[str, Any]]:
    """Queries `airport_transfers` table for corporate & executive airport pickups."""
    sql = "SELECT country, airport_code, airport_name, destination_area, transfer_type, vehicle_type, price_one_way_usd, supplier, notes, source_url, last_verified FROM airport_transfers WHERE 1=1"
    params = []

    if country:
        sql += " AND LOWER(country) = LOWER(%s)"
        params.append(country.strip())
    if airport_code:
        sql += " AND LOWER(airport_code) = LOWER(%s)"
        params.append(airport_code.strip())

    sql += " ORDER BY country, airport_code"
    return execute_query(sql, tuple(params), fetchall=True) or []

def db_get_airlines(carrier_type: Optional[str] = None, country_or_hub: Optional[str] = None) -> List[Dict[str, Any]]:
    """Queries `airlines` table for commercial and bush safari airlines."""
    sql = "SELECT airline_name, iata_code, carrier_type, primary_hubs, luggage_limit_kg, luggage_policy, booking_desk, source_url, last_verified FROM airlines WHERE 1=1"
    params = []

    if carrier_type:
        sql += " AND LOWER(carrier_type) LIKE LOWER(%s)"
        params.append(f"%{carrier_type.strip()}%")
    if country_or_hub:
        sql += " AND LOWER(primary_hubs) LIKE LOWER(%s)"
        params.append(f"%{country_or_hub.strip()}%")

    return execute_query(sql, tuple(params), fetchall=True) or []

def db_get_car_rentals(country: Optional[str] = None, fleet_category: Optional[str] = None) -> List[Dict[str, Any]]:
    """Queries `car_rentals` table for corporate fleets and 4x4 safari rentals."""
    sql = "SELECT provider_name, country, fleet_category, vehicle_model, daily_rate_usd, driver_type, insurance_terms, source_url, last_verified FROM car_rentals WHERE 1=1"
    params = []

    if country:
        sql += " AND LOWER(country) = LOWER(%s)"
        params.append(country.strip())
    if fleet_category:
        sql += " AND LOWER(fleet_category) LIKE LOWER(%s)"
        params.append(f"%{fleet_category.strip()}%")

    sql += " ORDER BY daily_rate_usd ASC"
    return execute_query(sql, tuple(params), fetchall=True) or []

# ------------------------------------------------------------------------------
# 3. CRM Leads & Handoff Management Helpers
# ------------------------------------------------------------------------------

def db_save_lead(
    name: str,
    whatsapp: str,
    email: Optional[str] = None,
    travel_dates: Optional[str] = None,
    group_size: Optional[str] = None,
    budget: Optional[str] = None,
    interests: Optional[str] = None,
    origin_country: Optional[str] = None,
    consent: str = 'Y',
    assigned_to: Optional[str] = None,
    notes: Optional[str] = None
) -> bool:
    """Inserts a new consented traveler lead into PostgreSQL `leads_register`."""
    sql = """
        INSERT INTO leads_register 
        (name, whatsapp, email, travel_dates, group_size, budget, interests, origin_country, consent, consent_timestamp, status, assigned_to, notes)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), 'Pending', %s, %s)
    """
    params = (name, whatsapp, email, travel_dates, group_size, budget, interests, origin_country, consent, assigned_to, notes)
    return execute_write(sql, params)

def db_create_handoff(whatsapp: str, reason: str, summary: str, owner: Optional[str] = None) -> bool:
    """Appends a new designer review trigger to `handoffs_log`."""
    sql = """
        INSERT INTO handoffs_log (whatsapp, reason, summary, status, owner, timestamp)
        VALUES (%s, %s, %s, 'Pending', %s, NOW())
    """
    return execute_write(sql, (whatsapp, reason, summary, owner))

def db_list_handoffs(status_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    """Lists active handoffs for the Designer Dashboard."""
    sql = "SELECT id, timestamp, whatsapp, reason, summary, status, owner, resolved_at FROM handoffs_log WHERE 1=1"
    params = []
    if status_filter:
        sql += " AND LOWER(status) = LOWER(%s)"
        params.append(status_filter.strip())
    sql += " ORDER BY timestamp DESC"
    return execute_query(sql, tuple(params), fetchall=True) or []

def db_resolve_handoff(thread_id_or_whatsapp: str, designer_name: str, status: str = "resolved") -> bool:
    """Updates status of handoff record to resolved."""
    sql = """
        UPDATE handoffs_log 
        SET status = %s, owner = %s, resolved_at = NOW() 
        WHERE whatsapp = %s OR id::text = %s
    """
    return execute_write(sql, (status, designer_name, thread_id_or_whatsapp, thread_id_or_whatsapp))
