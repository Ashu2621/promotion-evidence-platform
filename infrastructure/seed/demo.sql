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
