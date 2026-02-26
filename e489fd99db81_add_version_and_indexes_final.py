"""add_version_and_indexes_final

Revision ID: e489fd99db81
Revises: c09823d036c1
Create Date: 2026-02-24 21:50:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = 'e489fd99db81'
down_revision = 'c09823d036c1'
branch_labels = None
depends_on = None

def upgrade():
    # Добавляем колонку version
    op.add_column('orders', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))

    # Индексы
    op.create_index('ix_orders_client_id', 'orders', ['client_id'])
    op.create_index('ix_orders_assigned_master_id_status', 'orders', ['assigned_master_id', 'status'])
    op.create_index('ix_orders_status_updated_at', 'orders', ['status', 'updated_at'])

    # Индексы для связанных таблиц
    op.create_index('ix_order_events_order_id', 'order_events', ['order_id'])
    op.create_index('ix_order_messages_order_id', 'order_messages', ['order_id'])

def downgrade():
    op.drop_index('ix_order_messages_order_id')
    op.drop_index('ix_order_events_order_id')
    op.drop_index('ix_orders_status_updated_at')
    op.drop_index('ix_orders_assigned_master_id_status')
    op.drop_index('ix_orders_client_id')
    op.drop_column('orders', 'version')
