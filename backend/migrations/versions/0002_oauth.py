"""replace api keys with oauth sign-in"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM users")).scalar():
        raise RuntimeError("users exist; their API keys cannot become access codes")
    op.drop_table("users")
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("code_hash", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    settings = op.create_table(
        "security_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("access_token_seconds", sa.Integer, nullable=False),
        sa.Column("refresh_token_seconds", sa.Integer, nullable=False),
        sa.Column("auth_code_seconds", sa.Integer, nullable=False),
        sa.Column("auth_request_seconds", sa.Integer, nullable=False),
        sa.Column("login_max_failures", sa.Integer, nullable=False),
        sa.Column("login_lockout_seconds", sa.Integer, nullable=False),
    )
    op.bulk_insert(
        settings,
        [
            {
                "id": 1,
                "access_token_seconds": 3600,
                "refresh_token_seconds": 30 * 24 * 3600,
                "auth_code_seconds": 300,
                "auth_request_seconds": 600,
                "login_max_failures": 5,
                "login_lockout_seconds": 900,
            }
        ],
    )
    op.create_table(
        "login_failures",
        sa.Column("email", sa.String(254), primary_key=True),
        sa.Column("failures", sa.Integer, nullable=False),
        sa.Column("window_start", sa.DateTime, nullable=False),
    )
    op.create_table(
        "oauth_clients",
        sa.Column("client_id", sa.String(64), primary_key=True),
        sa.Column("info", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "auth_requests",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "client_id", sa.String(64), sa.ForeignKey("oauth_clients.client_id"), nullable=False
        ),
        sa.Column("params", sa.Text, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "auth_codes",
        sa.Column("code_hash", sa.String(64), primary_key=True),
        sa.Column(
            "client_id", sa.String(64), sa.ForeignKey("oauth_clients.client_id"), nullable=False
        ),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("params", sa.Text, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "oauth_tokens",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("pair_id", sa.String(32), nullable=False, index=True),
        sa.Column(
            "client_id", sa.String(64), sa.ForeignKey("oauth_clients.client_id"), nullable=False
        ),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("scopes", sa.String(500), nullable=False),
        sa.Column("resource", sa.String(500)),
        sa.Column("expires_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("This migration cannot be undone")
