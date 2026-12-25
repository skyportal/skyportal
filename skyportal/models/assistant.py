__all__ = [
    "AssistantMessage",
    "AssistantQuery",
    "AssistantQuerySubscription",
    "AssistantUsage",
    "MCPAPIReadAudit",
    "ReasoningDependency",
    "ReasoningStep",
]

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    AccessibleIfUserMatches,
    Base,
    restricted,
)

from .group import accessible_by_group_members


class AssistantMessage(Base):
    """One message in a user's conversation with the assistant."""

    create = read = update = delete = AccessibleIfUserMatches("user")

    user_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User the conversation belongs to.",
    )

    user = relationship(
        "User",
        back_populates="assistant_messages",
        foreign_keys=[user_id],
        doc="The User the conversation belongs to.",
    )

    channel = sa.Column(
        sa.String,
        nullable=True,
        index=True,
        doc="Conversation the message belongs to, NULL for the default one.",
    )

    text = sa.Column(sa.String, nullable=False, doc="Message body.")

    system = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="false",
        doc="Whether the assistant wrote the message rather than the user.",
    )

    context_type = sa.Column(
        sa.String,
        nullable=True,
        doc="Kind of resource the user was looking at when they asked, if any.",
    )

    context_id = sa.Column(sa.String, nullable=True, doc="ID of that resource, if any.")

    notify = sa.Column(
        JSONB,
        nullable=True,
        doc="Who to notify with the answer, as {'users': [ids], 'groups': [ids]}. "
        "Used by scheduled/triggered runs; a person chatting reads it in the panel.",
    )

    tool_calls = sa.Column(
        JSONB,
        nullable=True,
        doc="The tools the assistant ran to reach this answer, in order, as "
        "[{name, arguments, ok, summary}]. Shown so the reader can see what "
        "the answer rests on rather than taking the prose for it.",
    )

    run_status = sa.Column(sa.String, nullable=True, doc="Status of a task message.")

    proposal = sa.Column(
        JSONB,
        nullable=True,
        doc="A filter pipeline the assistant arrived at, with whatever preview "
        "it ran, so the page can offer it for saving. Read out of tool_calls.",
    )

    model = sa.Column(
        sa.String,
        nullable=True,
        doc="Model that wrote an answer, or the fallback model selected for a question.",
    )


class MCPAPIReadAudit(Base):
    """An API read attempted through the generic MCP tool."""

    __openapi_exclude__ = True

    create = read = update = delete = restricted

    # Keep attribution after the account or its temporary token is deleted.
    user_id = sa.Column(sa.Integer, nullable=False, index=True)
    operation = sa.Column(sa.String, nullable=False)
    parameters = sa.Column(JSONB, nullable=False)
    outcome = sa.Column(sa.String, nullable=False)
    http_status = sa.Column(sa.Integer, nullable=True)
    duration_ms = sa.Column(sa.Integer, nullable=True)


class ReasoningStep(Base):
    """One hash-chained agent tool call with propagated access rules."""

    __tablename__ = "reasoning_steps"
    __openapi_exclude__ = True

    create = read = update = delete = restricted

    trace_id = sa.Column(sa.String, nullable=False, index=True)
    seq_no = sa.Column(sa.Integer, nullable=False)
    prev_hash = sa.Column(sa.String(64), nullable=False)
    record_hash = sa.Column(sa.String(64), nullable=False, index=True)
    # Plain integer so attribution survives deletion of ephemeral service tokens.
    user_id = sa.Column(sa.Integer, nullable=False, index=True)
    tool_name = sa.Column(sa.String, nullable=False, index=True)
    is_write = sa.Column(sa.Boolean, nullable=False, server_default="false")
    ok = sa.Column(sa.Boolean, nullable=False, server_default="true")
    arguments_hash = sa.Column(sa.String(64), nullable=False)
    input_policy = sa.Column(JSONB, nullable=False)
    effective_policy = sa.Column(JSONB, nullable=False)
    artifact_type = sa.Column(sa.String, nullable=True, index=True)
    artifact_id = sa.Column(sa.String, nullable=True, index=True)
    status = sa.Column(sa.String, nullable=False, server_default="valid", index=True)
    stale_reason = sa.Column(sa.String, nullable=True)
    stale_at = sa.Column(sa.DateTime, nullable=True)

    dependencies = relationship(
        "ReasoningDependency",
        back_populates="step",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        sa.UniqueConstraint(
            "trace_id", "seq_no", name="reasoning_steps_trace_seq_uniq"
        ),
    )


class ReasoningDependency(Base):
    """Link from a recorded step to an upstream SkyPortal data record."""

    __tablename__ = "reasoning_dependencies"
    __openapi_exclude__ = True

    create = read = update = delete = restricted

    step_id = sa.Column(
        sa.ForeignKey("reasoning_steps.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step = relationship("ReasoningStep", back_populates="dependencies")
    trace_id = sa.Column(sa.String, nullable=False, index=True)
    source_type = sa.Column(sa.String, nullable=False, index=True)
    source_id = sa.Column(sa.String, nullable=False, index=True)
    source_version = sa.Column(sa.String, nullable=True)

    __table_args__ = (
        sa.Index("ix_reasoning_dependencies_source", "source_type", "source_id"),
    )


class AssistantUsage(Base):
    """Tokens and estimated cost of one call to a priced model."""

    create = read = update = delete = restricted

    model = sa.Column(sa.String, nullable=False, doc="Model that answered.")
    prompt_tokens = sa.Column(sa.Integer, nullable=False, doc="Tokens sent.")
    completion_tokens = sa.Column(
        sa.Integer, nullable=False, doc="Tokens the model generated."
    )
    cost = sa.Column(sa.Float, nullable=False, doc="Estimated cost in USD.")


class AssistantQuery(Base):
    """A shared, group-scoped assistant task others can discover and subscribe to.

    A completed analysis whose service name contains ``analysis_service_match``
    triggers a skybot run of ``prompt`` on the source; the answer is delivered to
    the subscribers who are members of ``group``, plus any always-on
    ``notify_groups``. Interval and manual runs use the same assistant worker.
    """

    __tablename__ = "assistantqueries"

    read = accessible_by_group_members
    create = accessible_by_group_members
    update = delete = AccessibleIfUserMatches("owner")

    owner_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="User who created the query.",
    )
    owner = relationship(
        "User", foreign_keys=[owner_id], doc="User who created the query."
    )

    group_id = sa.Column(
        sa.ForeignKey("groups.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="Group the query is tied to; its members can see and subscribe.",
    )
    group = relationship("Group", doc="Group the query is tied to.")

    name = sa.Column(sa.String, nullable=False, doc="Short name shown in the list.")
    description = sa.Column(sa.String, nullable=True, doc="What the query does.")
    prompt = sa.Column(
        sa.String, nullable=False, doc="Instruction run by the assistant."
    )
    context_type = sa.Column(
        sa.String,
        nullable=False,
        server_default="source",
        doc="Resource the query runs on: source or gcn_event.",
    )

    analysis_service_match = sa.Column(
        sa.String,
        nullable=True,
        index=True,
        doc="Substring of an analysis service name; a completed matching analysis "
        "triggers the query. NULL for a query that is not analysis-triggered.",
    )

    source_id = sa.Column(
        sa.String, nullable=True, doc="Source for interval and manual runs."
    )
    interval_minutes = sa.Column(sa.Integer, nullable=True)
    next_run_at = sa.Column(sa.DateTime, nullable=True, index=True)
    last_run_at = sa.Column(sa.DateTime, nullable=True)
    last_run_count = sa.Column(sa.Integer, nullable=True)

    notify_groups = sa.Column(
        JSONB,
        nullable=True,
        doc="Group ids always notified with the answer, besides the subscribers.",
    )

    active = sa.Column(
        sa.Boolean, nullable=False, server_default="true", doc="Whether the query runs."
    )
    dry_run = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="false",
        doc="Run but notify no one (validation mode).",
    )

    subscriptions = relationship(
        "AssistantQuerySubscription",
        back_populates="query",
        cascade="all, delete-orphan",
        passive_deletes=True,
        doc="Per-user notification subscriptions.",
    )


class AssistantQuerySubscription(Base):
    """A user's opt-in to be notified by an AssistantQuery."""

    # You can only subscribe (with yourself) to a query you can read, i.e. one in
    # a group you belong to.
    create = AccessibleIfRelatedRowsAreAccessible(
        query="read"
    ) & AccessibleIfUserMatches("user")
    read = update = delete = AccessibleIfUserMatches("user")

    query_id = sa.Column(
        sa.ForeignKey("assistantqueries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="The query subscribed to.",
    )
    query = relationship(
        "AssistantQuery", back_populates="subscriptions", doc="The query subscribed to."
    )

    user_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="The subscribing user.",
    )
    user = relationship("User", foreign_keys=[user_id], doc="The subscribing user.")

    __table_args__ = (
        sa.UniqueConstraint(
            "query_id", "user_id", name="assistant_query_subscription_uniq"
        ),
    )
