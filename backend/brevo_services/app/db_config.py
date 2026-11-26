from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, declarative_base
from urllib.parse import quote_plus

from .config import settings

import os

DATABASE_URL = os.getenv("DATABASE_URL")
if DATABASE_URL:
    if DATABASE_URL.startswith("postgresql://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://")
else:
    DATABASE_URL = (
        f"postgresql+psycopg2://{quote_plus(settings.BREVO_DB_USER)}:{quote_plus(settings.BREVO_DB_PASSWORD)}"
        f"@{settings.BREVO_DB_HOST}:{settings.BREVO_DB_PORT}/{settings.BREVO_DB_NAME}"
    )

connect_args = {"sslmode": "require"} if settings.BREVO_DB_SSL.lower() == "true" else {}

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args=connect_args,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()
Base.metadata.schema = "brevo"


def ensure_schema():
    with engine.connect() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS brevo"))
        conn.commit()
        
        # Execute each alteration individually and ignore errors if the tables do not exist yet
        for stmt in [
            "ALTER TYPE brevo.brevo_automation_step_type ADD VALUE IF NOT EXISTS 'percentage_split';",
            "ALTER TYPE brevo.brevo_automation_step_type ADD VALUE IF NOT EXISTS 'wait_until_event';",
            "ALTER TYPE brevo.brevo_automation_step_type ADD VALUE IF NOT EXISTS 'remove_tag';",
            "ALTER TYPE brevo.brevo_automation_step_type ADD VALUE IF NOT EXISTS 'start_automation';",
            "ALTER TYPE brevo.brevo_automation_step_type ADD VALUE IF NOT EXISTS 'end_automation';",
            "ALTER TABLE brevo.contact_lists ADD COLUMN IF NOT EXISTS inquiry_types JSON DEFAULT '[]'::json;",
            "ALTER TABLE brevo.templates ADD COLUMN IF NOT EXISTS description VARCHAR;",
            "ALTER TABLE brevo.campaigns ALTER COLUMN list_id DROP NOT NULL;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS segment_id VARCHAR;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS sender VARCHAR;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS preview_text VARCHAR;",

            # ── Native platform foundations (plan §2) — all additive/nullable ──

            # Contact: identity link + promoted attributes + consent fields
            "ALTER TABLE brevo.contacts ADD COLUMN IF NOT EXISTS we_travel_contact_id VARCHAR;",
            "CREATE INDEX IF NOT EXISTS ix_brevo_contacts_we_travel_contact_id ON brevo.contacts (we_travel_contact_id);",
            "ALTER TABLE brevo.contacts ADD COLUMN IF NOT EXISTS country VARCHAR;",
            "ALTER TABLE brevo.contacts ADD COLUMN IF NOT EXISTS language VARCHAR;",
            "ALTER TABLE brevo.contacts ADD COLUMN IF NOT EXISTS tags JSON DEFAULT '[]'::json;",
            "ALTER TABLE brevo.contacts ADD COLUMN IF NOT EXISTS marketing_opt_in BOOLEAN DEFAULT false NOT NULL;",
            "ALTER TABLE brevo.contacts ADD COLUMN IF NOT EXISTS consent_at TIMESTAMPTZ;",
            "ALTER TABLE brevo.contacts ADD COLUMN IF NOT EXISTS consent_source VARCHAR;",
            "ALTER TABLE brevo.contacts ADD COLUMN IF NOT EXISTS unsubscribe_source VARCHAR;",

            # ContactList: soft archive
            "ALTER TABLE brevo.contact_lists ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;",

            # Campaign: real sender/reply-to + extended lifecycle states
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS sender_name VARCHAR;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS sender_email VARCHAR;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS reply_to_email VARCHAR;",
            "ALTER TYPE brevo.brevo_campaign_status ADD VALUE IF NOT EXISTS 'scheduled';",
            "ALTER TYPE brevo.brevo_campaign_status ADD VALUE IF NOT EXISTS 'paused';",
            "ALTER TYPE brevo.brevo_campaign_status ADD VALUE IF NOT EXISTS 'cancelled';",

            # Automation: new trigger types beyond contact_added_to_list/contact_created/manual
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'contact_updated';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'newsletter_subscribed';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'inquiry_created';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'passport_registered';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'booking_created';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'booking_completed';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'campaign_opened';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'campaign_clicked';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'contact_status_changed';",
            "ALTER TYPE brevo.brevo_automation_trigger_type ADD VALUE IF NOT EXISTS 'form_submitted';",

            # AutomationMessage ("automation step"): typed steps, not just send-email.
            # New enum type must be created before the column that uses it.
            (
                "CREATE TYPE brevo.brevo_automation_step_type AS ENUM ("
                "'send_email','wait','condition','add_to_list','remove_from_list',"
                "'update_contact','add_tag','create_crm_task','create_deal','update_deal','change_status'"
                ");"
            ),
            "ALTER TABLE brevo.automation_messages ALTER COLUMN subject DROP NOT NULL;",
            "ALTER TABLE brevo.automation_messages ALTER COLUMN content DROP NOT NULL;",
            "ALTER TABLE brevo.automation_messages ADD COLUMN IF NOT EXISTS step_type brevo.brevo_automation_step_type DEFAULT 'send_email' NOT NULL;",
            "ALTER TABLE brevo.automation_messages ADD COLUMN IF NOT EXISTS config JSON DEFAULT '{}'::json;",
            "ALTER TABLE brevo.automation_messages ADD COLUMN IF NOT EXISTS next_step_id VARCHAR REFERENCES brevo.automation_messages(id);",
            "ALTER TABLE brevo.automation_messages ADD COLUMN IF NOT EXISTS branch_true_step_id VARCHAR REFERENCES brevo.automation_messages(id);",
            "ALTER TABLE brevo.automation_messages ADD COLUMN IF NOT EXISTS branch_false_step_id VARCHAR REFERENCES brevo.automation_messages(id);",

            # AutomationLog: link to the AutomationRun it belongs to (table created by
            # create_all(), which runs after ensure_schema() — so no DB-level FK here,
            # same soft-reference convention already used elsewhere in this codebase).
            "ALTER TABLE brevo.automation_logs ADD COLUMN IF NOT EXISTS run_id VARCHAR;",
            "CREATE INDEX IF NOT EXISTS ix_brevo_automation_logs_run_id ON brevo.automation_logs (run_id);",

            # Form: submission trigger + success/embed config
            "ALTER TABLE brevo.forms ADD COLUMN IF NOT EXISTS trigger_automation_id VARCHAR REFERENCES brevo.automations(id);",
            "ALTER TABLE brevo.forms ADD COLUMN IF NOT EXISTS success_message TEXT;",
            "ALTER TABLE brevo.forms ADD COLUMN IF NOT EXISTS embed_config JSON;",

            # Template: soft archive (Step 7)
            "ALTER TABLE brevo.templates ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;",

            # Production hardening (Step 19) — composite index for campaign
            # recipient-queue/analytics queries grouped by state.
            "CREATE INDEX IF NOT EXISTS ix_brevo_campaign_recipients_campaign_state ON brevo.campaign_recipients (campaign_id, state);",

            # Client feedback 26/11 — contact field dictionary. Standard fields
            # are seeded by contact_fields.ensure_contact_fields() after create_all.
            "ALTER TYPE brevo.brevo_contact_attribute_type ADD VALUE IF NOT EXISTS 'multi';",
            "ALTER TABLE brevo.contact_attributes ADD COLUMN IF NOT EXISTS label VARCHAR;",
            "ALTER TABLE brevo.contact_attributes ADD COLUMN IF NOT EXISTS field_group VARCHAR;",
            "ALTER TABLE brevo.contact_attributes ADD COLUMN IF NOT EXISTS options JSON DEFAULT '[]'::json;",
            "ALTER TABLE brevo.contact_attributes ADD COLUMN IF NOT EXISTS is_system BOOLEAN DEFAULT false NOT NULL;",
            "ALTER TABLE brevo.contact_attributes ADD COLUMN IF NOT EXISTS sort_order INTEGER DEFAULT 0;",
            "ALTER TABLE brevo.contact_attributes ADD COLUMN IF NOT EXISTS maps_to_column VARCHAR;",

            # cf261126 marketing — honest campaign status (sent/failed counts,
            # PARTIAL, last error, stuck detection) and the template editor's
            # sender / reply-to / preview fields.
            "ALTER TYPE brevo.brevo_campaign_status ADD VALUE IF NOT EXISTS 'partial';",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS failed_count INTEGER DEFAULT 0;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS total_recipients INTEGER;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS last_error TEXT;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS send_started_at TIMESTAMPTZ;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS last_progress_at TIMESTAMPTZ;",
            "ALTER TABLE brevo.templates ADD COLUMN IF NOT EXISTS sender_name VARCHAR;",
            "ALTER TABLE brevo.templates ADD COLUMN IF NOT EXISTS sender_email VARCHAR;",
            "ALTER TABLE brevo.templates ADD COLUMN IF NOT EXISTS reply_to_email VARCHAR;",
            "ALTER TABLE brevo.templates ADD COLUMN IF NOT EXISTS preview_text VARCHAR;",
        ]:
            try:
                conn.execute(text(stmt))
                conn.commit()
            except Exception:
                conn.rollback()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
