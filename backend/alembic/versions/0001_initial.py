"""Initial market, user and alert schema and least-privilege roles."""

from alembic import op
from sqlalchemy import text

from screener.db.models import metadata

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    metadata.create_all(op.get_bind(), checkfirst=False)
    op.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA public TO screener_app, screener_ro, screener_etl")
    op.execute("GRANT SELECT ON metrics_snapshot,financials_annual TO screener_ro")
    op.execute(
        "GRANT SELECT ON securities,index_membership,prices_daily,index_prices_daily,financials_annual,financials_quarterly,dividends,metrics_snapshot,etl_runs,dq_issues TO screener_app"
    )
    op.execute(
        "GRANT SELECT,INSERT,UPDATE,DELETE ON users,sessions,personal_tokens,conversations,saved_screens,screen_runs,alerts,alert_events,alert_delivery_leases,notifications,idempotency_keys,llm_calls,audit_log TO screener_app"
    )
    op.execute(
        "GRANT SELECT,INSERT,UPDATE,DELETE ON securities,index_membership,prices_daily,index_prices_daily,financials_annual,financials_quarterly,dividends,metrics_snapshot,etl_runs,dq_issues TO screener_etl"
    )


def downgrade() -> None:
    metadata.drop_all(op.get_bind(), checkfirst=False)
