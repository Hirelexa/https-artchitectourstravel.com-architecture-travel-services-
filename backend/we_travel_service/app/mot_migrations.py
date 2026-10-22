"""Idempotent DDL that evolves the pre-existing mot_trip_configs / mot_trip_addons
/ mot_bookings tables (from the earlier MOT draft) into the standalone-entity
shape. New child tables are handled by Base.metadata.create_all.

Every statement runs in its OWN transaction so a single failure (a table that
doesn't exist yet, a type that isn't there) never rolls back the rest — a single
big transaction was silently discarding every column add and causing 500s on
/mot/admin/*.
"""
from sqlalchemy import text

MOT_DDL = [
    "DO $$ BEGIN CREATE TYPE we_travel.mottripstatus AS ENUM ('DRAFT','PUBLISHED','ARCHIVED'); EXCEPTION WHEN duplicate_object THEN NULL; END $$;",
    # mot_trip_configs → standalone MOT trip record
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS trip_id VARCHAR",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS slug VARCHAR",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS title VARCHAR",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS destination VARCHAR",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS country VARCHAR",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS summary TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS hero_image VARCHAR",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS gallery_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS currency VARCHAR DEFAULT 'EUR'",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS status we_travel.mottripstatus DEFAULT 'DRAFT'",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS booking_lead_days INTEGER DEFAULT 90",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS booking_conditions_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS cancellation_terms_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS included_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS not_included_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS transportation VARCHAR",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS payment_schedule_template_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS pre_night_price_per_person DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS season_months_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS start_weekdays_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS city_nights_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS min_days INTEGER DEFAULT 1",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS starting_price DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS min_pax INTEGER DEFAULT 1",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS max_pax INTEGER DEFAULT 20",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS deposit_per_person DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS is_mot_enabled BOOLEAN DEFAULT TRUE",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS packages_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS duration_flex_days INTEGER DEFAULT 0",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS extra_night_land_price_per_person DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS flight_service_fee DOUBLE PRECISION DEFAULT 80.0",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS flight_card_fee_percent DOUBLE PRECISION DEFAULT 2.5",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS hotels_json TEXT",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS co2_min_amount DOUBLE PRECISION DEFAULT 1.0",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS co2_max_amount DOUBLE PRECISION DEFAULT 10000.0",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT now()",
    "ALTER TABLE we_travel.mot_trip_configs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ",
    "ALTER TABLE we_travel.mot_trip_configs ALTER COLUMN trip_id DROP NOT NULL",
    "UPDATE we_travel.mot_trip_configs SET slug = id WHERE slug IS NULL",
    "UPDATE we_travel.mot_trip_configs SET title = COALESCE(title, 'Untitled MOT trip') WHERE title IS NULL",
    "UPDATE we_travel.mot_trip_configs SET status = 'DRAFT' WHERE status IS NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_we_travel_mot_trip_configs_slug ON we_travel.mot_trip_configs (slug)",
    # mot_trip_addons
    "ALTER TABLE we_travel.mot_trip_addons ADD COLUMN IF NOT EXISTS currency VARCHAR DEFAULT 'EUR'",
    "ALTER TABLE we_travel.mot_trip_addons ADD COLUMN IF NOT EXISTS is_default BOOLEAN DEFAULT FALSE",
    "ALTER TABLE we_travel.mot_trip_addons ADD COLUMN IF NOT EXISTS max_quantity INTEGER DEFAULT 10",
    "ALTER TABLE we_travel.mot_trip_addons ADD COLUMN IF NOT EXISTS sort_order INTEGER DEFAULT 0",
    "ALTER TABLE we_travel.mot_trip_addons ALTER COLUMN trip_id DROP NOT NULL",
    # mot_bookings
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS reference VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS config_id VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS quote_id VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS customer_name VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS customer_email VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS customer_phone VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS land_price DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS hotels_price DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS flights_price DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS addons_price DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS pre_night_price DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS deposit_amount DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS discount_code VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS promotion_password VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS discount_amount DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS grand_total DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS paid_amount DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS currency VARCHAR DEFAULT 'EUR'",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS flight_needed BOOLEAN DEFAULT FALSE",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS flight_mode VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS flight_notes TEXT",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS flight_fees_amount DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS duration_adjust_nights INTEGER DEFAULT 0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS duration_adjust_amount DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS co2_offset_amount DOUBLE PRECISION DEFAULT 0.0",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS selected_package_json TEXT",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS payment_status VARCHAR DEFAULT 'pending'",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS approval_status VARCHAR DEFAULT 'pending'",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS admin_note TEXT",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS payment_plan VARCHAR DEFAULT 'deposit'",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS auto_charge_enabled BOOLEAN DEFAULT FALSE",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS auto_charge_consent_at TIMESTAMPTZ",
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS stripe_customer_id VARCHAR",
    "ALTER TABLE we_travel.mot_bookings ALTER COLUMN trip_id DROP NOT NULL",
    "DO $$ BEGIN ALTER TABLE we_travel.mot_bookings ADD CONSTRAINT mot_bookings_config_fk FOREIGN KEY (config_id) REFERENCES we_travel.mot_trip_configs(id) ON DELETE SET NULL; EXCEPTION WHEN duplicate_object THEN NULL; END $$;",
    # mot_trip_translations
    "CREATE TABLE IF NOT EXISTS we_travel.mot_trip_translations ("
    "  id VARCHAR PRIMARY KEY, "
    "  config_id VARCHAR NOT NULL REFERENCES we_travel.mot_trip_configs(id) ON DELETE CASCADE, "
    "  language VARCHAR(10) NOT NULL, "
    "  content_json TEXT, "
    "  source_hash VARCHAR(64), "
    "  status VARCHAR(16) NOT NULL DEFAULT 'pending', "
    "  error TEXT, "
    "  created_at TIMESTAMPTZ DEFAULT now(), "
    "  updated_at TIMESTAMPTZ"
    ")",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_mot_trip_translation_config_lang ON we_travel.mot_trip_translations (config_id, language)",
    # flight_offers — persist the real Aramix AvailableSeats so seat checks stop
    # falling back to a hardcoded default (it previously lived only inside
    # segments_json, never as a queryable/lockable column).
    "ALTER TABLE we_travel.flight_offers ADD COLUMN IF NOT EXISTS available_seats INTEGER",
    # Stable identity of the real flight+fare, independent of the per-search offer row
    # (every search mints new flight_offers rows) — needed to correctly aggregate and
    # lock seat capacity across concurrent bookings for the same physical flight.
    "ALTER TABLE we_travel.flight_offers ADD COLUMN IF NOT EXISTS flight_identity_key VARCHAR",
    "CREATE INDEX IF NOT EXISTS ix_flight_offers_identity_key ON we_travel.flight_offers (flight_identity_key)",
    # Global Payments Open Banking — which gateway stripe_payment_intent_id belongs to.
    "ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS payment_provider VARCHAR",
    "CREATE INDEX IF NOT EXISTS ix_mot_bookings_payment_ref ON we_travel.mot_bookings (stripe_payment_intent_id)",
]


def run_mot_migrations(engine) -> None:
    for stmt in MOT_DDL:
        try:
            with engine.begin() as conn:
                conn.execute(text(stmt))
        except Exception as exc:  # noqa: BLE001
            print(f"[Warning] MOT migration step skipped: {exc}")
    # ALTER TYPE ... ADD VALUE must run outside a transaction on older PostgreSQL.
    try:
        with engine.connect() as conn:
            conn.execution_options(isolation_level="AUTOCOMMIT").execute(
                text("ALTER TYPE we_travel.addonpricingtype ADD VALUE IF NOT EXISTS 'PER_NIGHT'")
            )
    except Exception as exc:  # noqa: BLE001
        print(f"[Warning] MOT enum value add skipped: {exc}")
