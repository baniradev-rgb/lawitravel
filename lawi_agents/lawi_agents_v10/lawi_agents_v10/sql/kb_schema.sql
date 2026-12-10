-- ==============================================================================
-- LawiTravel PostgreSQL Knowledge Base & Operations Schema  (v2)
-- Production schema for Railway PostgreSQL. Idempotent: safe to run on every deploy
-- (scripts/init_db.py, migrator role). Fresh databases get the CREATE TABLE statements;
-- existing databases are upgraded by the ALTER TABLE statements further down.
--
-- v2 changes
--   * Every knowledge-base table has a TEXT id ('DEST-01', 'VISA-03', ...) taken from the workbook,
--     with a generated default so legacy inserts that omit the id still work.
--   * Every knowledge-base table has the same provenance columns: source_url, source_type,
--     source_check, last_verified, status, reviewer, last_updated.
--   * status decides what the bot may quote (LAWI_KB_STATUSES, default 'verified').
--     New rows default to 'needs_review', so nothing becomes quotable by accident.
--   * last_verified no longer defaults to today: a missing date means "never verified".
--   * Commercial data (commissions, partner flags, contacts) is NOT loaded: it stays in the
--     workbook's private tabs. The legacy columns partner / commission_note / booking_link /
--     contact on hotels_and_lodges and booking_link on experiences are kept only so old
--     code and rows keep working; scripts/seed_kb_xlsx.py leaves them empty.
--   * Workbook column names differ from some column names here (operator -> supplier, etc.);
--     scripts/seed_kb_xlsx.py holds the alias map and checks it against this file.
-- ==============================================================================

-- 1. Destinations Table
CREATE TABLE IF NOT EXISTS destinations (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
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
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 2. Hotels & Lodges Table
CREATE TABLE IF NOT EXISTS hotels_and_lodges (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    name VARCHAR(255) NOT NULL,
    country VARCHAR(100) NOT NULL,
    area VARCHAR(150),
    segment VARCHAR(30),
    type VARCHAR(100),
    type_detail VARCHAR(100),
    budget_tier VARCHAR(50),
    style VARCHAR(100),
    price_from_usd_pp NUMERIC(10, 2),
    price_basis VARCHAR(150),
    price_note TEXT,
    best_for TEXT,
    partner VARCHAR(10),
    commission_note TEXT,
    booking_link TEXT,
    contact TEXT,
    source_url TEXT,
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 3. Experiences Table
CREATE TABLE IF NOT EXISTS experiences (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    name VARCHAR(255) NOT NULL,
    country VARCHAR(100) NOT NULL,
    area VARCHAR(150),
    category VARCHAR(100),
    duration VARCHAR(100),
    difficulty VARCHAR(50),
    price_from_usd_pp NUMERIC(10, 2),
    price_note TEXT,
    operator VARCHAR(255),
    operator_license_verified VARCHAR(10),
    operator_license_status VARCHAR(30),
    license_body VARCHAR(150),
    license_number VARCHAR(100),
    license_checked_on DATE,
    best_season VARCHAR(150),
    includes TEXT,
    excludes TEXT,
    booking_link TEXT,
    source_url TEXT,
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 4. Visa & Entry Table
CREATE TABLE IF NOT EXISTS visa_and_entry (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    country VARCHAR(100) NOT NULL,
    topic VARCHAR(255) NOT NULL,
    official_url TEXT,
    applies_to TEXT,
    notes TEXT,
    source_url TEXT,
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 5. Seasonal Tips Table
CREATE TABLE IF NOT EXISTS seasonal_tips (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    country VARCHAR(100) NOT NULL,
    month VARCHAR(100) NOT NULL,
    weather TEXT,
    wildlife_highlight TEXT,
    crowd_level VARCHAR(50),
    price_level VARCHAR(50),
    insider_tips TEXT,
    source_url TEXT,
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 6. FAQ Table
CREATE TABLE IF NOT EXISTS faq (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    question TEXT NOT NULL,
    approved_answer TEXT NOT NULL,
    category VARCHAR(100),
    source_url TEXT,
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 7. Airport Transfers Table
CREATE TABLE IF NOT EXISTS airport_transfers (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    country VARCHAR(100) NOT NULL,
    city VARCHAR(100),
    airport_code VARCHAR(10),
    airport_name VARCHAR(255),
    destination_area VARCHAR(150),
    transfer_type VARCHAR(100),
    vehicle_type VARCHAR(100),
    price_one_way_usd NUMERIC(10, 2),
    price_note TEXT,
    supplier VARCHAR(255),
    cancellation_policy TEXT,
    notes TEXT,
    source_url TEXT,
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 8. Airlines Table
CREATE TABLE IF NOT EXISTS airlines (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    airline_name VARCHAR(255) NOT NULL,
    country_base VARCHAR(100),
    iata_code VARCHAR(10),
    carrier_type VARCHAR(100),
    key_routes TEXT,
    primary_hubs TEXT,
    luggage_limit_kg NUMERIC(5, 1),
    luggage_policy TEXT,
    booking_desk TEXT,
    source_url TEXT,
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 9. Car Rentals Table
CREATE TABLE IF NOT EXISTS car_rentals (
    id VARCHAR(50) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    provider_name VARCHAR(255) NOT NULL,
    country VARCHAR(100) NOT NULL,
    city_hubs TEXT,
    fleet_category VARCHAR(100),
    vehicle_model VARCHAR(255),
    daily_rate_usd NUMERIC(10, 2),
    price_note TEXT,
    deposit_usd NUMERIC(10, 2),
    driver_type VARCHAR(100),
    insurance_terms TEXT,
    source_url TEXT,
    source_type VARCHAR(50),
    source_check TEXT,
    last_verified DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired')),
    reviewer VARCHAR(100),
    last_updated DATE
);

-- 10. Leads Register Table (CRM). Never loaded from a file.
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
    consent VARCHAR(10) DEFAULT 'N',
    consent_timestamp TIMESTAMP WITH TIME ZONE,
    status VARCHAR(50) DEFAULT 'Pending',
    assigned_to VARCHAR(100),
    notes TEXT
);

-- 11. Handoffs Log Table (Designer Dashboard Queue). Never loaded from a file.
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

-- ------------------------------------------------------------------------------
-- Upgrade path for databases created with schema v1 (no-ops on fresh databases).
-- One column per statement: scripts/seed_kb_xlsx.py reads this file to know the columns.
-- ------------------------------------------------------------------------------

-- 1) text ids on the tables that had SERIAL ids
ALTER TABLE visa_and_entry ALTER COLUMN id DROP DEFAULT;
ALTER TABLE visa_and_entry ALTER COLUMN id TYPE VARCHAR(50) USING id::text;
ALTER TABLE visa_and_entry ALTER COLUMN id SET DEFAULT gen_random_uuid()::text;
ALTER TABLE seasonal_tips ALTER COLUMN id DROP DEFAULT;
ALTER TABLE seasonal_tips ALTER COLUMN id TYPE VARCHAR(50) USING id::text;
ALTER TABLE seasonal_tips ALTER COLUMN id SET DEFAULT gen_random_uuid()::text;
ALTER TABLE faq ALTER COLUMN id DROP DEFAULT;
ALTER TABLE faq ALTER COLUMN id TYPE VARCHAR(50) USING id::text;
ALTER TABLE faq ALTER COLUMN id SET DEFAULT gen_random_uuid()::text;
ALTER TABLE airport_transfers ALTER COLUMN id DROP DEFAULT;
ALTER TABLE airport_transfers ALTER COLUMN id TYPE VARCHAR(50) USING id::text;
ALTER TABLE airport_transfers ALTER COLUMN id SET DEFAULT gen_random_uuid()::text;
ALTER TABLE airlines ALTER COLUMN id DROP DEFAULT;
ALTER TABLE airlines ALTER COLUMN id TYPE VARCHAR(50) USING id::text;
ALTER TABLE airlines ALTER COLUMN id SET DEFAULT gen_random_uuid()::text;
ALTER TABLE car_rentals ALTER COLUMN id DROP DEFAULT;
ALTER TABLE car_rentals ALTER COLUMN id TYPE VARCHAR(50) USING id::text;
ALTER TABLE car_rentals ALTER COLUMN id SET DEFAULT gen_random_uuid()::text;

-- 2) last_verified / partner / license flag must not default to a trusting value
ALTER TABLE destinations ALTER COLUMN last_verified DROP DEFAULT;
ALTER TABLE hotels_and_lodges ALTER COLUMN last_verified DROP DEFAULT;
ALTER TABLE experiences ALTER COLUMN last_verified DROP DEFAULT;
ALTER TABLE visa_and_entry ALTER COLUMN last_verified DROP DEFAULT;
ALTER TABLE faq ALTER COLUMN last_verified DROP DEFAULT;
ALTER TABLE airport_transfers ALTER COLUMN last_verified DROP DEFAULT;
ALTER TABLE airlines ALTER COLUMN last_verified DROP DEFAULT;
ALTER TABLE car_rentals ALTER COLUMN last_verified DROP DEFAULT;
ALTER TABLE hotels_and_lodges ALTER COLUMN partner DROP DEFAULT;
ALTER TABLE experiences ALTER COLUMN operator_license_verified DROP DEFAULT;

-- 3) new columns
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS type VARCHAR(100);
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS best_months TEXT;
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS avoid_months TEXT;
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS getting_there TEXT;
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS typical_trip_length VARCHAR(100);
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS highlights TEXT;
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS notes TEXT;
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE destinations ADD COLUMN IF NOT EXISTS last_updated DATE;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS area VARCHAR(150);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS segment VARCHAR(30);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS type VARCHAR(100);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS type_detail VARCHAR(100);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS budget_tier VARCHAR(50);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS style VARCHAR(100);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS price_from_usd_pp NUMERIC(10, 2);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS price_basis VARCHAR(150);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS price_note TEXT;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS best_for TEXT;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS partner VARCHAR(10);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS commission_note TEXT;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS booking_link TEXT;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS contact TEXT;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE hotels_and_lodges ADD COLUMN IF NOT EXISTS last_updated DATE;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS area VARCHAR(150);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS category VARCHAR(100);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS duration VARCHAR(100);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS difficulty VARCHAR(50);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS price_from_usd_pp NUMERIC(10, 2);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS price_note TEXT;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS operator VARCHAR(255);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS operator_license_verified VARCHAR(10);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS operator_license_status VARCHAR(30);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS license_body VARCHAR(150);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS license_number VARCHAR(100);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS license_checked_on DATE;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS best_season VARCHAR(150);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS includes TEXT;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS excludes TEXT;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS booking_link TEXT;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE experiences ADD COLUMN IF NOT EXISTS last_updated DATE;
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS official_url TEXT;
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS applies_to TEXT;
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS notes TEXT;
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE visa_and_entry ADD COLUMN IF NOT EXISTS last_updated DATE;
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS weather TEXT;
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS wildlife_highlight TEXT;
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS crowd_level VARCHAR(50);
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS price_level VARCHAR(50);
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS insider_tips TEXT;
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE seasonal_tips ADD COLUMN IF NOT EXISTS last_updated DATE;
ALTER TABLE faq ADD COLUMN IF NOT EXISTS category VARCHAR(100);
ALTER TABLE faq ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE faq ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE faq ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE faq ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE faq ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE faq ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE faq ADD COLUMN IF NOT EXISTS last_updated DATE;
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS city VARCHAR(100);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS airport_code VARCHAR(10);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS airport_name VARCHAR(255);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS destination_area VARCHAR(150);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS transfer_type VARCHAR(100);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS vehicle_type VARCHAR(100);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS price_one_way_usd NUMERIC(10, 2);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS price_note TEXT;
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS supplier VARCHAR(255);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS cancellation_policy TEXT;
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS notes TEXT;
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE airport_transfers ADD COLUMN IF NOT EXISTS last_updated DATE;
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS country_base VARCHAR(100);
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS iata_code VARCHAR(10);
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS carrier_type VARCHAR(100);
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS key_routes TEXT;
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS primary_hubs TEXT;
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS luggage_limit_kg NUMERIC(5, 1);
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS luggage_policy TEXT;
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS booking_desk TEXT;
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE airlines ADD COLUMN IF NOT EXISTS last_updated DATE;
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS city_hubs TEXT;
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS fleet_category VARCHAR(100);
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS vehicle_model VARCHAR(255);
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS daily_rate_usd NUMERIC(10, 2);
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS price_note TEXT;
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS deposit_usd NUMERIC(10, 2);
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS driver_type VARCHAR(100);
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS insurance_terms TEXT;
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS source_type VARCHAR(50);
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS source_check TEXT;
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'needs_review' CHECK (status IN ('verified', 'needs_review', 'needs_approval', 'retired'));
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS reviewer VARCHAR(100);
ALTER TABLE car_rentals ADD COLUMN IF NOT EXISTS last_updated DATE;

-- 4) a wider price_basis / best_season than v1
ALTER TABLE hotels_and_lodges ALTER COLUMN price_basis TYPE VARCHAR(150);
ALTER TABLE experiences ALTER COLUMN best_season TYPE VARCHAR(150);

-- Indexes for fast querying
CREATE INDEX IF NOT EXISTS idx_destinations_country ON destinations(country);
CREATE INDEX IF NOT EXISTS idx_hotels_country_area ON hotels_and_lodges(country, area);
CREATE INDEX IF NOT EXISTS idx_hotels_segment ON hotels_and_lodges(segment);
CREATE INDEX IF NOT EXISTS idx_experiences_country ON experiences(country);
CREATE INDEX IF NOT EXISTS idx_visa_country ON visa_and_entry(country);
CREATE INDEX IF NOT EXISTS idx_seasonal_country ON seasonal_tips(country);
CREATE INDEX IF NOT EXISTS idx_transfers_country ON airport_transfers(country);
CREATE INDEX IF NOT EXISTS idx_leads_whatsapp ON leads_register(whatsapp);
CREATE INDEX IF NOT EXISTS idx_handoffs_status ON handoffs_log(status);
