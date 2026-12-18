"""Add domain-specific warehouse and mixed-residential columns to project_data."""
from alembic import op
import sqlalchemy as sa

revision = "003_domain_fields"
down_revision = "002_components"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {c["name"] for c in inspector.get_columns("project_data")}
    for name, kind in (
        ("storage_rack_height", sa.Float()),
        ("warehouse_goods_type", sa.String(32)),
        ("commercial_area_ratio", sa.Float()),
    ):
        if name not in existing:
            op.add_column("project_data", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup; destructive downgrade disabled")
