INSERT INTO identity.tenants (id, public_id, name)
VALUES ('11111111-1111-4111-8111-111111111111', 'ten_promotion_demo', 'Promotion Evidence Demo')
ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name;

INSERT INTO identity.users (id, tenant_id, public_id, email, display_name, persona)
VALUES
  ('22222222-2222-4222-8222-222222222222', '11111111-1111-4111-8111-111111111111', 'usr_demo_employee', 'employee@example.test', 'Avery Employee', 'employee'),
  ('33333333-3333-4333-8333-333333333333', '11111111-1111-4111-8111-111111111111', 'usr_demo_reviewer', 'reviewer@example.test', 'Riley Reviewer', 'reviewer')
ON CONFLICT (id) DO UPDATE SET display_name = EXCLUDED.display_name, status = 'ACTIVE';

INSERT INTO identity.user_scopes (tenant_id, user_id, scope)
SELECT '11111111-1111-4111-8111-111111111111', user_id, scope
FROM (
  VALUES
    ('22222222-2222-4222-8222-222222222222'::uuid, 'packets:read'),
    ('22222222-2222-4222-8222-222222222222'::uuid, 'packets:write'),
    ('22222222-2222-4222-8222-222222222222'::uuid, 'artifacts:read'),
    ('22222222-2222-4222-8222-222222222222'::uuid, 'artifacts:write'),
    ('22222222-2222-4222-8222-222222222222'::uuid, 'reviews:read'),
    ('33333333-3333-4333-8333-333333333333'::uuid, 'packets:read'),
    ('33333333-3333-4333-8333-333333333333'::uuid, 'artifacts:read'),
    ('33333333-3333-4333-8333-333333333333'::uuid, 'reviews:read'),
    ('33333333-3333-4333-8333-333333333333'::uuid, 'reviews:decide')
) AS seed(user_id, scope)
ON CONFLICT DO NOTHING;

INSERT INTO catalog.rubric_versions (id, tenant_id, public_id, name, version, status, definition)
VALUES (
  '44444444-4444-4444-8444-444444444444',
  '11111111-1111-4111-8111-111111111111',
  'rub_promotion_standard_v1',
  'Standard promotion rubric',
  1,
  'ACTIVE',
  '{"criteria":["impact","leadership","execution","growth"]}'::jsonb
)
ON CONFLICT (id) DO UPDATE SET status = 'ACTIVE';

INSERT INTO catalog.rubric_criteria (
  id, public_id, tenant_id, rubric_version_id, criterion_key, title,
  description, keywords, minimum_approved_evidence, sort_order
)
VALUES
  (
    '66666666-6666-4666-8666-666666666661', 'crit_impact_v1',
    '11111111-1111-4111-8111-111111111111', '44444444-4444-4444-8444-444444444444',
    'impact', 'Measurable impact',
    'Demonstrates measurable outcomes for customers, systems, or the business.',
    ARRAY['impact','improved','reduced','increased','outcome','customer','reliability'], 1, 1
  ),
  (
    '66666666-6666-4666-8666-666666666662', 'crit_leadership_v1',
    '11111111-1111-4111-8111-111111111111', '44444444-4444-4444-8444-444444444444',
    'leadership', 'Leadership and influence',
    'Shows leadership, mentoring, alignment, and influence beyond individual execution.',
    ARRAY['lead','led','leadership','mentor','mentored','influence','aligned','ownership'], 1, 2
  ),
  (
    '66666666-6666-4666-8666-666666666663', 'crit_execution_v1',
    '11111111-1111-4111-8111-111111111111', '44444444-4444-4444-8444-444444444444',
    'execution', 'Execution at scope',
    'Delivers complex work reliably across the scope expected at the target level.',
    ARRAY['delivered','launched','project','program','execution','reliability','operating'], 1, 3
  ),
  (
    '66666666-6666-4666-8666-666666666664', 'crit_growth_v1',
    '11111111-1111-4111-8111-111111111111', '44444444-4444-4444-8444-444444444444',
    'growth', 'Growth and learning',
    'Demonstrates learning, feedback response, capability growth, and knowledge transfer.',
    ARRAY['learned','learning','feedback','growth','developed','mentored','transferred'], 1, 4
  )
ON CONFLICT (id) DO UPDATE SET
  title=EXCLUDED.title,
  description=EXCLUDED.description,
  keywords=EXCLUDED.keywords,
  minimum_approved_evidence=EXCLUDED.minimum_approved_evidence,
  sort_order=EXCLUDED.sort_order;

INSERT INTO catalog.template_versions (id, tenant_id, public_id, name, version, status, capabilities)
VALUES (
  '55555555-5555-4555-8555-555555555555',
  '11111111-1111-4111-8111-111111111111',
  'tpl_promotion_standard_v1',
  'Standard promotion packet',
  1,
  'ACTIVE',
  '{"web_editor":true,"word_addin":true}'::jsonb
)
ON CONFLICT (id) DO UPDATE SET status = 'ACTIVE';

-- Deterministic, synthetic, citation-backed packet used by the UI and clean-clone
-- integration tests. Every statement is idempotent and contains no customer data.
INSERT INTO packet.packets (
  id, public_id, tenant_id, title, target_role, target_level,
  rubric_version_id, template_version_id, status, created_by, version
)
VALUES (
  'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
  'pkt_-NP4oOJKe4qmd2dmyfhWYA',
  '11111111-1111-4111-8111-111111111111',
  'Synthetic Staff Engineer packet',
  'Staff Engineer',
  'L6',
  '44444444-4444-4444-8444-444444444444',
  '55555555-5555-4555-8555-555555555555',
  'EVIDENCE_REVIEW',
  '22222222-2222-4222-8222-222222222222',
  5
)
ON CONFLICT DO NOTHING;

INSERT INTO ingestion.artifacts (
  id, public_id, tenant_id, packet_id, logical_name, declared_type,
  status, created_by, version
)
VALUES (
  '822b7fb7-5600-46e8-ac95-8286280acd4e',
  'art_KrFs5PgPQ2iAJZJAB_nsaQ',
  '11111111-1111-4111-8111-111111111111',
  'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
  'synthetic-measured-impact.txt',
  'TEXT',
  'ACTIVE',
  '22222222-2222-4222-8222-222222222222',
  1
)
ON CONFLICT DO NOTHING;

INSERT INTO ingestion.artifact_versions (
  id, public_id, tenant_id, packet_id, artifact_id, version_number,
  object_key, filename, media_type, size_bytes, sha256, processing_status,
  scan_result, classification, classification_confidence,
  extracted_text_sha256, chunk_count, processing_started_at,
  processing_completed_at
)
VALUES (
  'f5a4c2b8-9ccc-444c-a4b5-5bfc4b339362',
  'av_V-WcVyHSEoPDOKu7xnPMaQ',
  '11111111-1111-4111-8111-111111111111',
  'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
  '822b7fb7-5600-46e8-ac95-8286280acd4e',
  1,
  'synthetic/demo/packet/evidence/v1/source',
  'synthetic-measured-impact.txt',
  'text/plain',
  84,
  decode('3c4c55db2b9635ad613878b25e1311dbcf1d7861532983c7566d3e8c24f104ed', 'hex'),
  'READY',
  'POLICY_SCAN_CLEAN',
  'CUSTOMER_EVIDENCE',
  0.8300,
  decode('2b24be838f52257842cb635f4976c12671a695a436c90eebe9e8af84291b5f01', 'hex'),
  1,
  clock_timestamp(),
  clock_timestamp()
)
ON CONFLICT DO NOTHING;

INSERT INTO ingestion.evidence_chunks (
  id, public_id, tenant_id, packet_id, artifact_version_id, ordinal,
  content, content_sha256, source_locator, embedding_model,
  qdrant_point_id, indexed_at
)
VALUES (
  'e7ac2f26-d4d0-4407-9530-399c64c5b101',
  'chk_e06422c14be7404c887fc14f916245a0',
  '11111111-1111-4111-8111-111111111111',
  'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
  'f5a4c2b8-9ccc-444c-a4b5-5bfc4b339362',
  0,
  'Reduced service latency by 42 percent and documented the measured customer outcome.',
  decode('2b24be838f52257842cb635f4976c12671a695a436c90eebe9e8af84291b5f01', 'hex'),
  '{"kind":"text","line_start":1,"line_end":1}'::jsonb,
  'local-hash-v1',
  'e9ef3f1f-eaf0-5433-ac9f-0f6e2e0aa92b',
  clock_timestamp()
)
ON CONFLICT DO NOTHING;

INSERT INTO ingestion.criterion_evidence_mappings (
  id, public_id, tenant_id, packet_id, criterion_id, chunk_id,
  score, stance, rationale, status, analysis_generation,
  reviewed_by, reviewed_at
)
VALUES (
  '22112cee-1acd-5be5-9efd-6e5a99a3394e',
  'map_22112cee1acd5be59efd6e5a99a3394e',
  '11111111-1111-4111-8111-111111111111',
  'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
  '66666666-6666-4666-8666-666666666661',
  'e7ac2f26-d4d0-4407-9530-399c64c5b101',
  0.69286,
  'SUPPORTING',
  'Matched rubric terms: customer, outcome, reduced',
  'APPROVED',
  1,
  '33333333-3333-4333-8333-333333333333',
  clock_timestamp()
)
ON CONFLICT DO NOTHING;

INSERT INTO packet.claims (
  id, public_id, tenant_id, packet_id, criterion_id, source_mapping_id,
  content, status, version
)
VALUES (
  '6beb7272-c7f7-51e7-8b80-0d4762c4d7f1',
  'clm_6beb7272c7f751e78b800d4762c4d7f1',
  '11111111-1111-4111-8111-111111111111',
  'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
  '66666666-6666-4666-8666-666666666661',
  '22112cee-1acd-5be5-9efd-6e5a99a3394e',
  'Measurable impact: Reduced service latency by 42 percent and documented the measured customer outcome.',
  'APPROVED',
  2
)
ON CONFLICT DO NOTHING;

INSERT INTO packet.claim_citations (
  id, claim_id, tenant_id, packet_id, chunk_id, quote,
  source_locator, quote_sha256
)
VALUES (
  'f81534e6-7e6e-5f35-948c-7186709b8a93',
  '6beb7272-c7f7-51e7-8b80-0d4762c4d7f1',
  '11111111-1111-4111-8111-111111111111',
  'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
  'e7ac2f26-d4d0-4407-9530-399c64c5b101',
  'Reduced service latency by 42 percent and documented the measured customer outcome.',
  '{"kind":"text","line_start":1,"line_end":1}'::jsonb,
  decode('2b24be838f52257842cb635f4976c12671a695a436c90eebe9e8af84291b5f01', 'hex')
)
ON CONFLICT DO NOTHING;

INSERT INTO review.review_items (
  id, public_id, tenant_id, packet_id, item_type, mapping_id,
  claim_id, status, version
)
VALUES
  (
    '495f3e83-490f-5764-85ee-31129de699a1',
    'rev_495f3e83490f576485ee31129de699a1',
    '11111111-1111-4111-8111-111111111111',
    'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
    'EVIDENCE_MAPPING',
    '22112cee-1acd-5be5-9efd-6e5a99a3394e',
    NULL,
    'APPROVED',
    2
  ),
  (
    '9d2e2caf-7d7c-5597-ac51-25fc930d59c3',
    'rev_9d2e2caf7d7c5597ac5125fc930d59c3',
    '11111111-1111-4111-8111-111111111111',
    'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
    'CLAIM',
    NULL,
    '6beb7272-c7f7-51e7-8b80-0d4762c4d7f1',
    'APPROVED',
    2
  )
ON CONFLICT DO NOTHING;

INSERT INTO review.decisions (
  id, public_id, tenant_id, packet_id, review_item_id, actor_id,
  decision, item_version
)
VALUES
  (
    'a5ab5583-77cd-4f9f-8b1f-44c631d60cb3',
    'dec_kmTwhx9o7Mck4viH5BAZlA',
    '11111111-1111-4111-8111-111111111111',
    'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
    '495f3e83-490f-5764-85ee-31129de699a1',
    '33333333-3333-4333-8333-333333333333',
    'APPROVE',
    1
  ),
  (
    'e23fb577-8b5e-4ea6-8f65-ca0f1ea21536',
    'dec_t69yDYiS3jO-VjPryAQu1g',
    '11111111-1111-4111-8111-111111111111',
    'ca4c21c4-ffe8-4ac6-8a1b-7c8f78436e01',
    '9d2e2caf-7d7c-5597-ac51-25fc930d59c3',
    '33333333-3333-4333-8333-333333333333',
    'APPROVE',
    1
  )
ON CONFLICT DO NOTHING;
