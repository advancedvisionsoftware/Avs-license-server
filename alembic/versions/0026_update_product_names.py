"""update product names and support email to AVS AI Shield branding

Revision ID: 0026d8e9f0a1
Revises: 0025c7d8e9f0
Create Date: 2026-09-11 02:30:00

Updates the product name from "AVS Shield Optimizer" to "AVS AI Shield : Security & PC Intelligence"
and the support email from "support@avsshield.com" to "help@avsshield.com"
in the products table to match the new branding.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "0026d8e9f0a1"
down_revision = "0025c7d8e9f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE products SET name = 'AVS AI Shield : Security & PC Intelligence', "
        "display_name = 'AVS AI Shield : Security & PC Intelligence', "
        "support_email = 'help@avsshield.com' "
        "WHERE internal_code = 'optimizer'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE products SET name = 'AVS Shield Optimizer', "
        "display_name = 'AVS Shield Optimizer', "
        "support_email = 'support@avsshield.com' "
        "WHERE internal_code = 'optimizer'"
    )
