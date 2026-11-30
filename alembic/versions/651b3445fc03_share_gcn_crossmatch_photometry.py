"""Share GCN crossmatch candidates' photometry with the filter's group.

A crossmatch candidate is visible to its filter's group, so that group must be
able to read the light curve. Only points whose streams all fall inside the
filter's stream scope are shared: the points the crossmatch fetches from the
broker under that scope.
"""

from alembic import op

revision = "651b3445fc03"
down_revision = "a7b4df218650"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        WITH stream_programs AS (
            -- (survey, programid) keyed the same way as programid_to_stream_ids
            SELECT
                s.id,
                split_part(s.altdata ->> 'collection', '_', 1) AS survey,
                CASE WHEN jsonb_typeof(s.altdata -> 'selector') = 'array' THEN (
                    SELECT max(x::int)
                    FROM jsonb_array_elements_text(s.altdata -> 'selector') x
                ) END AS programid,
                CASE WHEN jsonb_typeof(s.altdata -> 'selector') = 'array' THEN ARRAY(
                    SELECT x::int
                    FROM jsonb_array_elements_text(s.altdata -> 'selector') x
                ) END AS selector
            FROM streams s
        ),
        crossmatch_filters AS (
            SELECT f.id, f.group_id, f.stream_id
            FROM filters f
            WHERE f.altdata -> 'gcn_crossmatch' ->> 'enabled' = 'true'
        ),
        allowed_streams AS MATERIALIZED (
            SELECT cf.id AS filter_id, sp.id AS stream_id
            FROM crossmatch_filters cf
            JOIN stream_programs fsp ON fsp.id = cf.stream_id
            JOIN stream_programs sp
                ON sp.survey = fsp.survey AND sp.programid = ANY (fsp.selector)
        ),
        candidate_objs AS (
            SELECT DISTINCT c.obj_id, cf.id AS filter_id, cf.group_id
            FROM candidates c
            JOIN crossmatch_filters cf ON cf.id = c.filter_id
            WHERE c.passed_at > now() - interval '7 days'
            OR EXISTS (
                SELECT 1 FROM sources s
                WHERE s.obj_id = c.obj_id AND s.group_id = cf.group_id AND s.active
            )
        )
        INSERT INTO group_photometry (group_id, photometr_id, created_at, modified)
        SELECT DISTINCT co.group_id, p.id, now(), now()
        FROM candidate_objs co
        CROSS JOIN LATERAL (
            SELECT p.id
            FROM photometry p
            WHERE p.obj_id = co.obj_id
            AND EXISTS (
                SELECT 1 FROM stream_photometry spm WHERE spm.photometr_id = p.id
            )
            AND NOT EXISTS (
                SELECT 1
                FROM stream_photometry spm
                WHERE spm.photometr_id = p.id
                AND NOT EXISTS (
                    SELECT 1
                    FROM allowed_streams a
                    WHERE a.filter_id = co.filter_id AND a.stream_id = spm.stream_id
                )
            )
            -- keeps the planner on the photometry indexes instead of a full scan
            OFFSET 0
        ) p
        ON CONFLICT (group_id, photometr_id) DO NOTHING
        """
    )


def downgrade():
    # Shares added here cannot be told apart from ones made since.
    pass
