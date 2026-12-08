-- ==============================================================================
-- LawiTravel PostgreSQL Knowledge Base & Operations Schema
-- Production Schema for Railway PostgreSQL Database
-- ==============================================================================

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
    last_verified DATE DEFAULT CURRENT_DATE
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
    partner VARCHAR(10) DEFAULT 'N',
    commission_note TEXT,
    booking_link TEXT,
    contact TEXT,
    source_url TEXT,
    last_verified DATE DEFAULT CURRENT_DATE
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
    operator_license_verified VARCHAR(10) DEFAULT 'N',
    best_season VARCHAR(100),
    includes TEXT,
    excludes TEXT,
    booking_link TEXT,
    source_url TEXT,
    last_verified DATE DEFAULT CURRENT_DATE
);

-- 4. Visa & Entry Table
CREATE TABLE IF NOT EXISTS visa_and_entry (
    id SERIAL PRIMARY KEY,
    country VARCHAR(100) NOT NULL,
    topic VARCHAR(255) NOT NULL,
    official_url TEXT,
    applies_to TEXT,
    notes TEXT,
    last_verified DATE DEFAULT CURRENT_DATE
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
    last_verified DATE DEFAULT CURRENT_DATE
);

-- 7. Leads Register Table (CRM)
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

-- 8. Handoffs Log Table (Designer Dashboard Queue)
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
    last_verified DATE DEFAULT CURRENT_DATE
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
    last_verified DATE DEFAULT CURRENT_DATE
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
    last_verified DATE DEFAULT CURRENT_DATE
);

-- Create Indexes for fast querying
CREATE INDEX IF NOT EXISTS idx_destinations_country ON destinations(country);
CREATE INDEX IF NOT EXISTS idx_hotels_country_area ON hotels_and_lodges(country, area);
CREATE INDEX IF NOT EXISTS idx_experiences_country ON experiences(country);
CREATE INDEX IF NOT EXISTS idx_leads_whatsapp ON leads_register(whatsapp);
CREATE INDEX IF NOT EXISTS idx_handoffs_status ON handoffs_log(status);
