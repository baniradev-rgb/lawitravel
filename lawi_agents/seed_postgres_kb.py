import os
import sys
import pandas as pd
import openpyxl
import psycopg2
from psycopg2.extras import execute_values
from sqlalchemy import create_engine, text

# ------------------------------------------------------------------------------
# PostgreSQL Schema DDL
# ------------------------------------------------------------------------------
CREATE_TABLES_SQL = """
-- 1. Destinations Table
CREATE TABLE IF NOT EXISTS destinations (
    id VARCHAR(50) PRIMARY KEY,
    country VARCHAR(100) NOT NULL,
    name VARCHAR(255) NOT NULL,
    type VARCHAR(100),
    best_months TEXT,
    avoid_months TEXT,
    getting_there TEXT,
    typical_trip_length VARCHAR(100),
    highlights TEXT,
    notes TEXT,
    source_url TEXT,
    last_verified DATE
);

-- 2. Hotels & Lodges Table
CREATE TABLE IF NOT EXISTS hotels_and_lodges (
    id VARCHAR(50) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    country VARCHAR(100) NOT NULL,
    area VARCHAR(150),
    type VARCHAR(100),
    budget_tier VARCHAR(50),
    style VARCHAR(100),
    price_from_usd_pp NUMERIC(10, 2),
    price_basis VARCHAR(100),
    best_for TEXT,
    partner VARCHAR(10),
    commission_note TEXT,
    booking_link TEXT,
    contact TEXT,
    source_url TEXT,
    last_verified DATE
);

-- 3. Experiences Table
CREATE TABLE IF NOT EXISTS experiences (
    id VARCHAR(50) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    country VARCHAR(100) NOT NULL,
    area VARCHAR(150),
    category VARCHAR(100),
    duration VARCHAR(100),
    difficulty VARCHAR(50),
    price_from_usd_pp NUMERIC(10, 2),
    operator VARCHAR(255),
    operator_license_verified VARCHAR(10),
    best_season VARCHAR(100),
    includes TEXT,
    excludes TEXT,
    booking_link TEXT,
    source_url TEXT,
    last_verified DATE
);

-- 4. Visa & Entry Table
CREATE TABLE IF NOT EXISTS visa_and_entry (
    id SERIAL PRIMARY KEY,
    country VARCHAR(100) NOT NULL,
    topic VARCHAR(255) NOT NULL,
    official_url TEXT,
    applies_to TEXT,
    notes TEXT,
    last_verified DATE
);

-- 5. Seasonal Tips Table
CREATE TABLE IF NOT EXISTS seasonal_tips (
    id SERIAL PRIMARY KEY,
    country VARCHAR(100) NOT NULL,
    month VARCHAR(100) NOT NULL,
    weather TEXT,
    wildlife_highlight TEXT,
    crowd_level VARCHAR(50),
    price_level VARCHAR(50),
    insider_tips TEXT
);

-- 6. FAQ Table
CREATE TABLE IF NOT EXISTS faq (
    id SERIAL PRIMARY KEY,
    question TEXT NOT NULL,
    approved_answer TEXT NOT NULL,
    category VARCHAR(100),
    source_url TEXT,
    last_verified DATE
);

-- 7. Leads Register Table
CREATE TABLE IF NOT EXISTS leads_register (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    name VARCHAR(255),
    whatsapp VARCHAR(50),
    email VARCHAR(255),
    travel_dates VARCHAR(100),
    group_size VARCHAR(50),
    budget VARCHAR(100),
    interests TEXT,
    origin_country VARCHAR(100),
    consent VARCHAR(10),
    consent_timestamp TIMESTAMP WITH TIME ZONE,
    status VARCHAR(50) DEFAULT 'Pending',
    assigned_to VARCHAR(100),
    notes TEXT
);

-- 8. Handoffs Log Table
CREATE TABLE IF NOT EXISTS handoffs_log (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    whatsapp VARCHAR(50) NOT NULL,
    reason VARCHAR(100),
    summary TEXT,
    status VARCHAR(50) DEFAULT 'Pending',
    owner VARCHAR(100),
    resolved_at TIMESTAMP WITH TIME ZONE
);

-- 9. Airport Transfers Table
CREATE TABLE IF NOT EXISTS airport_transfers (
    id SERIAL PRIMARY KEY,
    country VARCHAR(100) NOT NULL,
    airport_code VARCHAR(10),
    airport_name VARCHAR(255),
    destination_area VARCHAR(150),
    transfer_type VARCHAR(100),
    vehicle_type VARCHAR(100),
    price_one_way_usd NUMERIC(10, 2),
    supplier VARCHAR(255),
    notes TEXT,
    source_url TEXT,
    last_verified DATE
);

-- 10. Airlines Table
CREATE TABLE IF NOT EXISTS airlines (
    id SERIAL PRIMARY KEY,
    airline_name VARCHAR(255) NOT NULL,
    iata_code VARCHAR(10),
    carrier_type VARCHAR(100),
    primary_hubs TEXT,
    luggage_limit_kg NUMERIC(5, 1),
    luggage_policy TEXT,
    booking_desk TEXT,
    source_url TEXT,
    last_verified DATE
);

-- 11. Car Rentals Table
CREATE TABLE IF NOT EXISTS car_rentals (
    id SERIAL PRIMARY KEY,
    provider_name VARCHAR(255) NOT NULL,
    country VARCHAR(100) NOT NULL,
    fleet_category VARCHAR(100),
    vehicle_model VARCHAR(255),
    daily_rate_usd NUMERIC(10, 2),
    driver_type VARCHAR(100),
    insurance_terms TEXT,
    source_url TEXT,
    last_verified DATE
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_destinations_country ON destinations(country);
CREATE INDEX IF NOT EXISTS idx_hotels_country_area ON hotels_and_lodges(country, area);
CREATE INDEX IF NOT EXISTS idx_experiences_country ON experiences(country);
CREATE INDEX IF NOT EXISTS idx_leads_whatsapp ON leads_register(whatsapp);
CREATE INDEX IF NOT EXISTS idx_handoffs_status ON handoffs_log(status);
"""

def get_database_url():
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("ERROR: DATABASE_URL environment variable is missing!")
        print("Example: export DATABASE_URL='postgresql://postgres:password@monorail.proxy.rlwy.net:5432/railway'")
        sys.exit(1)
    
    # Fix legacy postgres:// URL format if provided by Railway
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    return db_url

def seed_knowledge_base(excel_file_path="lawi_travel_knowledge_base.xlsx"):
    db_url = get_database_url()
    print(f"Connecting to PostgreSQL database...")
    engine = create_engine(db_url)
    
    # 1. Create Tables
    with engine.begin() as conn:
        print("Creating PostgreSQL database schema and tables...")
        conn.execute(text(CREATE_TABLES_SQL))
    
    # 2. Map Excel Sheets to Database Tables
    sheet_table_map = {
        "Destinations": ("destinations", "id"),
        "Hotels & Lodges": ("hotels_and_lodges", "id"),
        "Experiences": ("experiences", "id"),
        "Visa & Entry": ("visa_and_entry", None),
        "Seasonal Tips": ("seasonal_tips", None),
        "FAQ": ("faq", None),
        "Leads Register": ("leads_register", None),
        "Handoffs Log": ("handoffs_log", None),
        "Airport Transfers": ("airport_transfers", None),
        "Airlines": ("airlines", None),
        "Car Rentals": ("car_rentals", None),
    }

    if not os.path.exists(excel_file_path):
        print(f"Error: Excel file '{excel_file_path}' not found.")
        sys.exit(1)

    xls = pd.ExcelFile(excel_file_path)
    print(f"Loaded Excel workbook with sheets: {xls.sheet_names}")

    for sheet_name in xls.sheet_names:
        if sheet_name not in sheet_table_map:
            print(f"Skipping unrecognized sheet: '{sheet_name}'")
            continue

        table_name, primary_key = sheet_table_map[sheet_name]
        df = pd.read_excel(xls, sheet_name=sheet_name)
        
        if df.empty:
            print(f"Sheet '{sheet_name}' is empty. Skipping.")
            continue

        # Clean column names to match SQL convention
        df.columns = [col.strip().lower().replace(" ", "_").replace("-", "_") for col in df.columns]

        # Truncate existing table before seeding fresh data
        with engine.begin() as conn:
            conn.execute(text(f"TRUNCATE TABLE {table_name} CASCADE;"))

        # Write data using Pandas to SQL engine
        df.to_sql(
            table_name,
            engine,
            if_exists="replace",
            index=False,
            method="multi",
            chunksize=500
        )
        print(f"Successfully seeded {len(df)} rows into '{table_name}' table.")

    print("\nDatabase seeding completed successfully!")

if __name__ == "__main__":
    filepath = sys.argv[1] if len(sys.argv) > 1 else "lawi_travel_knowledge_base.xlsx"
    seed_knowledge_base(filepath)
